"""Every place AI engines, models and caches live on this PC, and what can go.

The catalog never moves files. It lists the places the panel knows about
(built in) and folders the user adds, with sizes measured on request, and
suggests cleanups: stale partial downloads and exact duplicate model files.
Like model deletion, the panel sends only a location or suggestion id; the
command is rebuilt here from a fresh scan, previewed, and run in a terminal.

New installs and downloads default to the AI home (``INFERENCE_HOME``, by
default the folder that holds this checkout).
"""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import time

import library

HERE = Path(__file__).resolve().parent
AI_HOME = Path(os.getenv('INFERENCE_HOME') or HERE.parent).expanduser().absolute()
KINDS = {'models': 'Models & downloads', 'engine': 'Engines & apps', 'cache': 'Package caches'}
DUPLICATE_MIN = 256 * 2**20
REFLINK_FS = ('btrfs', 'xfs')
PART = '.part'
FS_IOC_FIEMAP = 0xC020660B


def location_id(path):
    return library.entry_id('location', Path(path))


def suggestion_id(kind, *paths):
    return library.entry_id('cleanup', kind, *paths)


def real(path):
    """The absolute path with links resolved; missing paths stay as they are."""
    try:
        return Path(path).resolve()
    except (OSError, RuntimeError):
        return Path(os.path.abspath(path))


def within(path, folder):
    path, folder = real(path), real(folder)
    return path == folder or folder in path.parents


def pretty(path, ctx):
    """A path as people read it: ~/dev/Strata-data rather than /home/me/dev/Strata-data."""
    home = str(ctx['user_home'])
    path = str(path)
    return '~' + path[len(home):] if path == home or path.startswith(home + '/') else path


def mtime(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


# ---- the catalog -------------------------------------------------------------

def builtin(ctx):
    """Known places that exist: (name, kind, path, note, clean argv or None)."""
    found, seen = [], set()
    home = ctx['home']

    def add(name, kind, path, note='', clean=None):
        if not path or not Path(path).is_dir() or real(path) in seen:
            return
        seen.add(real(path))
        found.append((name, kind, Path(path), note, clean))

    add('Hugging Face cache', 'models', ctx['hub'], 'Downloads made with hf or huggingface_hub')
    add('Model downloads', 'models', ctx['models'], 'Where the panel downloads new models')
    for folder in ctx.get('legacy_models', []):
        add('Model folder', 'models', folder, 'Earlier download folder, still scanned')
    add('llama.cpp cache', 'models', ctx['llama_cache'])
    add('Strata data', 'models', ctx.get('strata_data'), 'Strata models, packs and conversation spill')
    for _, name, root, _ in ctx.get('media', []):
        add(f'{name} models', 'models', root)

    source = ctx.get('strata_source')
    checkouts = []
    for parent in dict.fromkeys([real(source).parent if source else None, real(home)]):
        if parent and parent.is_dir():
            checkouts += [p for p in sorted(parent.iterdir()) if (p / 'terminal/strata.py').is_file()]
    if source:
        checkouts.insert(0, Path(source))
    for path in checkouts:
        active = bool(source) and real(path) == real(source)
        add(f'Strata · {path.name}', 'engine', path, 'Used by the panel' if active else 'Another Strata checkout')
    for _, name, root in ctx.get('services', []):
        add(name, 'engine', root)
    data = ctx['data_home']
    add('Strata engine components', 'engine', data / 'strata/components')
    add('Hermes agent', 'engine', ctx['user_home'] / '.hermes')
    for tool in sorted((data / 'uv/tools').glob('muse-*')):
        add(f'Muse CLI · {tool.name}', 'engine', tool)
    if home.is_dir():
        for path in sorted(home.iterdir()):
            if path.is_dir() and not path.name.startswith('.') and real(path) != real(ctx['panel']):
                add(path.name, 'engine', path, 'In the AI home')

    cache = ctx['cache']
    pip = Path(os.getenv('PIP_CACHE_DIR') or cache / 'pip')
    add('pip cache', 'cache', pip, 'Downloaded wheels. Purge removes them all; pip downloads again when needed.',
        ['pip', 'cache', 'purge'] if shutil.which('pip') else [sys.executable, '-m', 'pip', 'cache', 'purge'])
    add('uv cache', 'cache', Path(os.getenv('UV_CACHE_DIR') or cache / 'uv'),
        'Packages and environments. Prune removes only entries nothing uses.', ['uv', 'cache', 'prune'])
    triton = Path(os.getenv('TRITON_CACHE_DIR') or ctx['user_home'] / '.triton/cache')
    add('Triton kernel cache', 'cache', triton, 'Compiled GPU kernels. Rebuilt on next use.',
        ['rm', '-rf', '--one-file-system', '--', str(triton)])
    return found


def user_entries(ctx):
    try:
        data = json.loads(Path(ctx['locations']).read_text())
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and isinstance(e.get('path'), str)
            and e.get('kind') in KINDS] if isinstance(data, list) else []


def user_model_folders(ctx):
    return [Path(e['path']) for e in user_entries(ctx) if e['kind'] == 'models' and Path(e['path']).is_dir()]


def locations(ctx, sizes=None):
    sizes = sizes if sizes is not None else load_state(ctx).get('sizes', {})
    home = real(ctx['home'])
    rows = []
    for name, kind, path, note, clean in builtin(ctx):
        rows.append(dict(name=name, kind=kind, path=str(path), note=note, builtin=True, clean=bool(clean)))
    for e in user_entries(ctx):
        rows.append(dict(name=e.get('name') or Path(e['path']).name, kind=e['kind'], path=e['path'], note='Added by you',
                         builtin=False, clean=False, missing=not Path(e['path']).is_dir()))
    for row in rows:
        measured = sizes.get(row['path'])
        row.update(id=location_id(row['path']), in_home=within(row['path'], home),
                   size=measured[0] if measured else None, measured=measured[1] if measured else 0)
    return rows


def validate_location(ctx, path, kind, name=''):
    if kind not in KINDS:
        raise ValueError(f'Kind must be one of {", ".join(KINDS)}')
    if not isinstance(path, str) or not path.strip() or '\n' in path or '\x00' in path:
        raise ValueError('Enter a folder path')
    if not isinstance(name, str) or '\n' in name or len(name) > 60:
        raise ValueError('Names are one line of at most 60 characters')
    folder = Path(path.strip()).expanduser()
    if not folder.is_absolute():
        raise ValueError('Use an absolute path, such as ~/AI/models')
    if not folder.is_dir():
        raise ValueError(f'No folder at {folder}')
    target = real(folder)
    if target == Path('/') or within(ctx['user_home'], target):
        raise ValueError('Choose a folder inside your home, not your whole home folder')
    rows = locations(ctx, sizes={})
    for row in rows:
        if real(row['path']) == target:
            raise ValueError(f'Already listed as {row["name"]}')
    for row in rows:
        other = real(row['path'])
        if other in target.parents:
            raise ValueError(f'Inside {row["name"]}, which is already listed')
        if target in other.parents:
            raise ValueError(f'Contains {row["name"]}. Add a narrower folder.')
    return folder


def add_location(ctx, path, kind, name=''):
    folder = validate_location(ctx, path, kind, name)
    entries = user_entries(ctx) + [dict(path=str(folder), kind=kind, name=name.strip() or folder.name)]
    library.store(ctx['locations'], entries)
    return f'Added {name.strip() or folder.name} to the catalog'


def remove_location(ctx, ident):
    entries = user_entries(ctx)
    keep = [e for e in entries if location_id(e['path']) != ident]
    if len(keep) == len(entries):
        raise ValueError('Only folders you added can be removed from the catalog')
    library.store(ctx['locations'], keep)
    return 'Removed from the catalog. The folder and its files stay.'


# ---- measuring -----------------------------------------------------------------

def state_path(ctx):
    return Path(ctx['state_dir']) / 'storage.json'


def load_state(ctx):
    return library.load(state_path(ctx))


def measure(path):
    """Bytes on disk under path, one file system, each hard link once."""
    try:
        out = subprocess.run(['du', '-sx', '--block-size=1', '--', str(path)], capture_output=True,
                             text=True, timeout=900).stdout
        return int(out.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def total(rows):
    """Bytes of the rows that are not inside another measured row."""
    measured = [r for r in rows if r.get('size') is not None]
    outer = [r for r in measured if not any(o is not r and real(o['path']) in real(r['path']).parents for o in measured)]
    return sum(r['size'] for r in outer)


# ---- partial downloads ---------------------------------------------------------

def unfinished(name):
    return name.endswith(library.UNFINISHED) or name.endswith(PART)


def local_roots(ctx):
    roots = list(ctx.get('folders') or [ctx['models']])
    roots += [root for _, _, root, _ in ctx.get('media', [])]
    return [Path(r) for r in roots if r and Path(r).is_dir()]


def leftover_target(partial):
    """For a local-dir partial, the finished file it was downloading, if that exists."""
    parts = partial.parts
    for i in range(len(parts) - 3, 0, -1):
        if parts[i:i + 3] == ('.cache', 'huggingface', 'download'):
            base, download = Path(*parts[:i]), Path(*parts[:i + 3])
            sub = partial.parent.relative_to(download)
            for meta in partial.parent.glob('*.metadata'):
                try:
                    etag = meta.read_text().splitlines()[1].strip()
                except (OSError, IndexError, UnicodeDecodeError):
                    continue
                if etag and etag in partial.name:
                    target = base / sub / meta.name[:-len('.metadata')]
                    return target if target.is_file() and target.stat().st_size else None
            return None
    if partial.name.endswith(PART):
        target = partial.with_name(partial.name[:-len(PART)])
        return target if target.is_file() else None
    return None


def partial_suggestion(title, files, leftover):
    files = sorted(files)
    size = sum(library.size_of(f) for f in files)
    reason = ('Leftover from a download that finished: the complete file is already there.' if leftover
              else 'Abandoned download, untouched for ' + age(max(mtime(f) for f in files)) + '.')
    return dict(id=suggestion_id('partial', *files), kind='partial', action='delete', title=title, detail=reason,
                paths=[str(f) for f in files], size=size, leftover=leftover)


def age(when):
    days = (time.time() - when) / 86400
    return f'{int(days)} days' if days >= 2 else f'{int(days * 24)} hours'


def partials(ctx):
    now, out = time.time(), []
    for repo_dir in sorted(Path(ctx['hub']).glob('models--*')):
        files = [f for f in (repo_dir / 'blobs').glob('*') if unfinished(f.name) and f.is_file()]
        if not files or any(now - mtime(f) < library.RECENT for f in files):
            continue  # nothing here, or a download in this repository may still be running
        repo = repo_dir.name[len('models--'):].replace('--', '/', 1)
        finished = all((f.parent / f.name.rsplit('.', 1)[0]).exists() for f in files)
        out.append(partial_suggestion(f'Unfinished download · {repo}', files, finished))
    seen = set()
    for root in local_roots(ctx):
        for f in sorted(root.rglob('*')):
            if f in seen or not unfinished(f.name) or not f.is_file() or f.is_symlink():
                continue
            seen.add(f)
            if now - mtime(f) < library.RECENT:
                continue
            target = leftover_target(f)
            name = target.name if target else f.name
            out.append(partial_suggestion(f'Unfinished download · {name}', [f], bool(target)))
    return out


# ---- duplicates ----------------------------------------------------------------

def scan_roots(ctx):
    roots = [ctx['hub'], ctx['llama_cache'], ctx.get('strata_data')] + local_roots(ctx)
    out = []
    for r in roots:
        if r and Path(r).is_dir() and not any(within(r, o) for o in out):
            out = [o for o in out if not within(o, r)] + [Path(r)]
    return out


def candidates(ctx):
    """Real files of DUPLICATE_MIN or more under the model folders, one per inode."""
    found, inodes = [], set()
    for root in scan_roots(ctx):
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != '.cache']
            for name in files:
                path = Path(folder, name)
                try:
                    st = path.lstat()
                except OSError:
                    continue
                if not path.is_file() or path.is_symlink() or st.st_size < DUPLICATE_MIN or unfinished(name):
                    continue
                if (st.st_dev, st.st_ino) in inodes:
                    continue
                inodes.add((st.st_dev, st.st_ino))
                found.append((path, st))
    return found


def first_extent(path):
    """Physical offset of a file's first extent, or None. Reflinked copies share it."""
    buf = bytearray(struct.pack('=QQLLLL', 0, 2**64 - 1, 0, 0, 1, 0) + bytes(56))
    try:
        with open(path, 'rb') as f:
            fcntl.ioctl(f.fileno(), FS_IOC_FIEMAP, buf)
    except OSError:
        return None
    if not struct.unpack_from('=L', buf, 20)[0]:
        return None
    physical = struct.unpack_from('=QQQ', buf, 32)[1]
    return physical or None


def sha256(path, cache):
    """A file's SHA-256: recorded by its download, cached from an earlier scan, or read now."""
    st = path.stat()
    stamp = dict(size=st.st_size, mtime=st.st_mtime_ns, ino=st.st_ino)
    known = cache.get(str(path))
    if known and {k: known.get(k) for k in stamp} == stamp:
        return known['sha256']
    digest = library.local_hash(path)
    if not digest:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            while chunk := f.read(8 * 2**20):
                h.update(chunk)
        digest = h.hexdigest()
    cache[str(path)] = stamp | dict(sha256=digest)
    return digest


def find_duplicates(ctx, cache):
    """Groups of identical files that are stored more than once."""
    by_size = {}
    for path, st in candidates(ctx):
        by_size.setdefault(st.st_size, []).append((path, st))
    groups = []
    for size, files in by_size.items():
        if len(files) < 2:
            continue
        extents = {p: first_extent(p) for p, _ in files}
        if None not in extents.values() and len(set(extents.values())) == 1:
            continue  # already stored once
        by_hash = {}
        for path, st in files:
            try:
                by_hash.setdefault(sha256(path, cache), []).append((path, st))
            except OSError:
                continue
        for digest, same in by_hash.items():
            copies = {}
            for path, st in same:
                key = extents[path] or ('inode', st.st_ino)
                copies.setdefault(key, []).append(dict(path=str(path), ino=st.st_ino, mtime=st.st_mtime_ns))
            if len(copies) > 1:
                groups.append(dict(sha256=digest, size=size, copies=list(copies.values())))
    return groups


def file_system(path):
    try:
        return subprocess.run(['stat', '-f', '-c', '%T', '--', str(path)], capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def unchanged(copy):
    try:
        st = Path(copy['path']).lstat()
    except OSError:
        return False
    return st.st_ino == copy['ino'] and st.st_mtime_ns == copy['mtime']


def owners(ctx):
    """Real path (a file, or a folder such as a Strata pack) -> titles and running
    state of the inventory entries and saved profiles that use it."""
    data = library.inventory(ctx)
    found = {}
    for g in data['groups']:
        for row in g['entries']:
            for p in row['paths']:
                item = found.setdefault(real(p), dict(titles=set(), running=False))
                item['titles'].add(f"{g['title']} · {row['title']}")
                item['running'] |= bool(row['running'])
    for model in ctx.get('profiles', {}).values():
        if model:
            found.setdefault(real(model), dict(titles=set(), running=False))['titles'].add('a saved profile')
    return found


def users_of(users, path):
    """Everything that uses a file directly or through a folder that contains it."""
    path = real(path)
    return [users[p] for p in (path, *path.parents) if p in users]


def duplicate_suggestions(ctx, groups):
    groups = [dict(g, copies=[[c for c in cluster if unchanged(c)] for cluster in g['copies']]) for g in groups]
    groups = [dict(g, copies=[c for c in g['copies'] if c]) for g in groups]
    groups = [g for g in groups if len(g['copies']) > 1]
    if not groups:
        return []
    users = owners(ctx)
    out = []
    for g in groups:
        def used(cluster):
            return [u for c in cluster for u in users_of(users, c['path'])]
        # Keep a copy something uses, the oldest first; every other copy can go or share its storage.
        clusters = sorted(g['copies'], key=lambda cl: (not used(cl), min(c['mtime'] for c in cl), cl[0]['path']))
        keep = clusters[0][0]['path']
        shown = pretty(keep, ctx)
        for cluster in clusters[1:]:
            for copy in cluster:
                path = Path(copy['path'])
                users_here = used([copy])
                titles = sorted(set().union(*(u['titles'] for u in users_here))) if users_here else []
                running = any(u['running'] for u in users_here)
                if not titles:
                    action, detail = 'delete', f'Identical to {shown}. Nothing uses this copy.'
                elif file_system(path) in REFLINK_FS:
                    action = 'reflink'
                    detail = (f'Identical to {shown}. Used by {", ".join(titles)}, so both paths stay; '
                              'the data is stored once.')
                else:
                    action, detail = '', f'Identical to {shown}. Used by {", ".join(titles)}; this disk cannot share storage.'
                out.append(dict(id=suggestion_id('duplicate', path, g['sha256']), kind='duplicate', action=action,
                                title=f'Duplicate · {path.name}', detail=detail, paths=[str(path)], keep=keep,
                                size=g['size'] if action else 0, running=running))
    return out


# ---- overview, scan and commands --------------------------------------------------

def suggestions(ctx):
    return partials(ctx) + duplicate_suggestions(ctx, load_state(ctx).get('duplicates', []))


def overview(ctx):
    state = load_state(ctx)
    rows = locations(ctx, state.get('sizes', {}))
    found = suggestions(ctx)
    return dict(home=str(ctx['home']), kinds=[dict(id=k, label=v) for k, v in KINDS.items()], locations=rows,
                total=total(rows), suggestions=found, reclaimable=sum(s['size'] for s in found if s['action']),
                scanned=state.get('scanned', 0), disks=library.disks(ctx))


def scan(ctx):
    rows = locations(ctx, sizes={})
    paths = [r['path'] for r in rows if not r.get('missing')]
    with ThreadPoolExecutor(4) as pool:
        measured = dict(zip(paths, pool.map(measure, paths)))
    now = int(time.time())
    hash_file = Path(ctx['state_dir']) / 'hashes.json'
    cache = library.load(hash_file)
    groups = find_duplicates(ctx, cache)
    library.store(hash_file, {k: v for k, v in cache.items() if Path(k).exists()})
    library.store(state_path(ctx), dict(sizes={p: [b, now] for p, b in measured.items() if b is not None},
                                        duplicates=groups, scanned=now))
    found = suggestions(ctx)
    free = sum(s['size'] for s in found if s['action'])
    return (f'Measured {len(paths)} locations · '
            + (f'{free / 1e9:.1f} GB can be freed' if free else 'nothing to clean up'))


def allowed(ctx, path):
    roots = scan_roots(ctx)
    return any(within(Path(path).parent, r) for r in roots)


def recipe(ctx, kind, ident):
    """The command for a cache clean or a cleanup suggestion, rebuilt from the id."""
    if kind == 'clean':
        for name, _, path, _, clean in builtin(ctx):
            if location_id(path) == ident and clean:
                return clean
        raise ValueError('Nothing to clean here. Refresh the list.')
    found = next((s for s in suggestions(ctx) if s['id'] == ident), None)
    if not found:
        raise ValueError('That item has changed or is gone. Scan again.')
    if not found['action']:
        raise ValueError(found['detail'])
    if found.get('running'):
        raise ValueError('Stop the server that uses this file first.')
    for p in found['paths']:
        if not allowed(ctx, p):
            raise ValueError(f'Refusing a path outside the model folders: {p}')
    if found['kind'] == 'partial':
        if not all(unfinished(p) for p in found['paths']):
            raise ValueError('Refusing to delete a finished file')
        return ['rm', '-f', '--', *found['paths']]
    keep, dup = found['keep'], found['paths'][0]
    q = shlex.quote
    if found['action'] == 'delete':
        extra = f'{dup}.done'
        act = f'rm -f -- {q(dup)}' + (f' {q(extra)}' if Path(extra).is_file() else '')
    else:
        tmp = f'{dup}.store-once'
        act = (f'{{ cp --reflink=always --preserve=all -- {q(keep)} {q(tmp)} && mv -f -- {q(tmp)} {q(dup)}; }}'
               f' || {{ rm -f -- {q(tmp)}; echo "Could not share storage. Nothing was changed."; exit 1; }}; '
               f'echo {q("Stored once: " + Path(dup).name)}')
    return ['bash', '-c', f'if cmp -s -- {q(keep)} {q(dup)}; then {act}; '
                          f'else echo "The files differ. Nothing was changed."; exit 1; fi']
