"""The models on this PC, across backends, grouped by the model they come from.

Every entry lists the paths it owns: links and the real files behind them.
Hugging Face caches link one real blob from several places, and Strata run
configs share files (the PLE table, the vision projector), so sizes and
deletion count each real file once and never remove a path another entry
still uses. The panel sends only an entry id; the plan is rebuilt here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import time

import models as finder

GGUF_SHARD = re.compile(r'-(\d{5})-of-(\d{5})\.gguf$')
WEIGHTS = ('.safetensors', '.gguf', '.ckpt', '.pt', '.pth', '.bin', '.sft', '.pte', '.ptn')
SUFFIX = re.compile(r'[-_.](?:gguf|gsq|rco|ud|strata|executorch|mlx|awq|gptq|exl2|fp8|nvfp4|bf16|f16|mtp|'
                    r'abliterated|uncensored|heretic|i?q\d\w*|\d+bit)$', re.I)
UNFINISHED = ('.incomplete', '.downloadInProgress')
RECENT = 3600  # an unfinished download written within the hour may still be running


def entry_id(*parts):
    return hashlib.sha1('\0'.join(map(str, parts)).encode()).hexdigest()[:12]


def base_name(name):
    """Qwen4-35B-A3B-abliterated-GSQ-RCO-GGUF -> Qwen4-35B-A3B."""
    name = name.split('/')[-1]
    while True:
        shorter = SUFFIX.sub('', name)
        if shorter == name or not shorter:
            return name
        name = shorter


def size_of(path):
    try:
        if path.is_dir() and not path.is_symlink():
            return sum(f.stat().st_size for f in path.rglob('*') if f.is_file() and not f.is_symlink())
        return path.stat().st_size if path.exists() else 0
    except OSError:
        return 0


def chain(path):
    """The path, the links it goes through, and the real file at the end."""
    paths, current = [path], path
    for _ in range(8):
        if not current.is_symlink():
            break
        current = (current.parent / os.readlink(current))
        current = Path(os.path.normpath(current))
        paths.append(current)
    return paths


def entry(backend, title, group, use, paths, **extra):
    owned = []
    for path in paths:
        for p in chain(Path(path)):
            if p not in owned:
                owned.append(p)
    return dict(id=entry_id(backend, use or paths[0]), backend=backend, title=title, group=group,
                use=str(use) if use else '', paths=owned, **extra)


# ---- scanners -----------------------------------------------------------

def gguf_entries(files, backend_root, source, revision, kind, current=True):
    """GGUF quants among `files` (absolute paths), one entry per complete set."""
    listed = [dict(path=str(f.relative_to(backend_root)), size=size_of(f) or 1) for f in files]
    rows = []
    for pattern, _ in finder.gguf_quants(listed):
        match = re.search(r'-\*-of-(\d{5})\.gguf$', pattern)
        if match:
            prefix = pattern[:match.start()]
            count = int(match[1])
            members = [backend_root / f'{prefix}-{i:05}-of-{count:05}.gguf' for i in range(1, count + 1)]
        else:
            members = [backend_root / pattern]
        quant = finder.quant_name(pattern)
        incomplete = any(not chain(m)[-1].exists() for m in members)
        rows.append(entry('llama', f'{quant}', base_name(source or members[0].stem), members[0], members,
                          source=source, revision=revision, quant=quant, pattern=pattern, kind=kind,
                          incomplete=incomplete, stale=not current))
    return rows


def scan_hub(hub):
    rows = []
    for repo_dir in sorted(hub.glob('models--*')):
        repo = repo_dir.name[len('models--'):].replace('--', '/', 1)
        try:
            main = (repo_dir / 'refs/main').read_text().strip()
        except OSError:
            main = ''
        for snap in sorted((repo_dir / 'snapshots').glob('*')):
            files = [f for f in snap.rglob('*') if f.is_symlink() or f.is_file()]
            used = set()
            ggufs = [f for f in files if f.name.endswith('.gguf') and not re.search(r'mmproj|mtp|dflash', f.name, re.I)]
            for row in gguf_entries(ggufs, snap, repo, snap.name, 'hub', current=snap.name == main or not main):
                rows.append(row)
                used.update(Path(p) for p in row['paths'])
            for pte in [f for f in files if f.name == 'model.pte']:
                variant = pte.parent.relative_to(snap)
                members = [f for f in files if pte.parent in f.parents]
                rows.append(entry('muse', str(variant), base_name(repo), pte, members, source=repo,
                                  revision=snap.name, kind='hub', stale=bool(main) and snap.name != main,
                                  incomplete=not chain(pte)[-1].exists()))
                used.update(members)
            rest = [f for f in files if f not in used and not any(f in chain(u) for u in used)]
            if rest:
                rows.append(entry('files', 'Other files', base_name(repo), None, rest, source=repo,
                                  revision=snap.name, kind='hub', stale=bool(main) and snap.name != main,
                                  incomplete=any(not chain(f)[-1].exists() for f in rest)))
        partial = [f for f in (repo_dir / 'blobs').glob('*') if f.name.endswith(UNFINISHED)]
        if partial:
            newest = max(f.stat().st_mtime for f in partial)
            rows.append(entry('files', 'Unfinished download', base_name(repo), None, partial, source=repo,
                              kind='partial', active=time.time() - newest < RECENT))
    return rows


def scan_folder(root, kind='folder'):
    """GGUF files under ~/Models/<org>/<repo>/ (hf download --local-dir)."""
    rows = []
    if not root.is_dir():
        return rows
    for org in sorted(root.iterdir()):
        for repo_dir in sorted(org.iterdir()) if org.is_dir() else []:
            files = [f for f in repo_dir.rglob('*.gguf') if '.cache' not in f.parts
                     and not re.search(r'mmproj|mtp|dflash', f.name, re.I)]
            repo = f'{org.name}/{repo_dir.name}'
            for row in gguf_entries(files, repo_dir, repo, local_revision(repo_dir, files), kind):
                rows.append(row | dict(local_dir=str(repo_dir)))
    return rows


def local_revision(repo_dir, files):
    for f in files:
        meta = repo_dir / '.cache/huggingface/download' / (str(f.relative_to(repo_dir)) + '.metadata')
        try:
            return meta.read_text().splitlines()[0].strip()
        except (OSError, IndexError):
            continue
    return ''


def done_hash(path):
    """The SHA-256 Strata wrote beside a finished download (<file>.done: "sha256 <hex>")."""
    try:
        match = re.match(r'sha256\s+([0-9a-f]{64})\s*$', Path(f'{path}.done').read_text())
    except (OSError, UnicodeDecodeError):
        return ''
    return match[1] if match else ''


def local_hash(path):
    """The SHA-256 Hugging Face lists for an LFS file, as the download left it on disk."""
    path = Path(path)
    links = chain(path)
    if len(links) > 1 and re.fullmatch(r'[0-9a-f]{64}', links[1].name):
        return links[1].name  # hub cache: snapshots/<rev>/<file> -> blobs/<sha256>
    if done_hash(path):
        return done_hash(path)
    for parent in path.parents:
        meta = parent / '.cache/huggingface/download' / (str(path.relative_to(parent)) + '.metadata')
        if meta.is_file():
            lines = meta.read_text().splitlines()
            return lines[1].strip() if len(lines) > 1 else ''
    return ''


def strata_title(cfg):
    words = (cfg.get('shape_title') or '').split()
    # "Qwen Qwen4-35B-A3B": the maker's name repeats the model's.
    if len(words) == 2 and words[1].lower().startswith(words[0].lower()):
        words = words[1:]
    return ' '.join(words) or cfg.get('base_family') or cfg.get('model_name', 'Strata')


def scan_strata(source, data):
    rows = []
    for path in sorted((source / 'terminal').glob('strata-*.json')):
        if 'shared-settings' in path.name:
            continue
        try:
            cfg = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        if not isinstance(cfg, dict) or not isinstance(cfg.get('args'), list):
            continue
        members = [path]
        log = Path(cfg.get('log') or path.with_suffix('.log'))
        if log.parent == path.parent:
            members.append(log)
        found = [Path(a) for a in cfg['args'] if isinstance(a, str) and a.startswith('/')]
        found += [Path(cfg[k]) for k in ('qwen4_mtp',) if isinstance(cfg.get(k), str)]
        vision = cfg.get('vision') if isinstance(cfg.get('vision'), dict) else {}
        if isinstance(vision.get('mmproj'), str):
            found.append(Path(vision['mmproj']))
        own = cfg.get('own_gguf_files') if isinstance(cfg.get('own_gguf_files'), dict) else {}
        found += [Path(v) for v in own.values() if isinstance(v, str)]
        # The downloads the prepared trunk was made from, and their markers.
        flags = dict(zip(cfg['args'], cfg['args'][1:]))
        trunk = Path(flags.get('--native', ''))
        build = re.match(r'trunk\d*-(.+)\.gguf$', trunk.name)
        family = next((p for p in trunk.parents if p.parent.name == 'models'), None)
        if build and family and not cfg.get('custom'):
            found += list(family.glob(f'*-{build[1]}-000[0-9][0-9]-of-000[0-9][0-9].gguf'))
        for p in found:
            if p.exists() and (p.is_dir() or p.is_file()) and p not in members:
                members.append(p)
                done = p.with_name(p.name + '.done')
                if done.is_file():
                    members.append(done)
        title = cfg.get('display_name') or (build[1] if build else '') or cfg.get('model_name') or path.stem
        rows.append(entry('strata', title, strata_title(cfg),
                          path, members, source=cfg.get('custom_source', '') and 'own files' or 'Strata catalog',
                          revision='', kind='strata', managed=True, log=str(log),
                          modified=bool(finder.MODIFIED.search(str(cfg.get('model_name', ''))))))
    return rows


def scan_media(services):
    rows = []
    for key, name, root, folders in services:
        for folder in folders:
            for f in sorted((root / folder).rglob('*')) if (root / folder).is_dir() else []:
                if f.is_file() and f.name.lower().endswith(WEIGHTS):
                    rows.append(entry(key, f.name, name, None, [f], source='', revision='', kind='media',
                                      folder=folder))
    return rows


# ---- speed and use --------------------------------------------------------

def strata_speed(log):
    try:
        with open(log, 'rb') as f:
            f.seek(max(0, os.path.getsize(log) - 2**20))
            text = f.read().decode('utf-8', 'replace')
    except OSError:
        return None
    speeds = [float(m) for m in re.findall(r'generated in \d+ ms \(([\d.]+) tok/s\)', text)][-30:]
    return round(statistics.median(speeds), 1) if speeds else None


def llama_speeds(journal):
    """Decode speed per model path from llama-server's journal."""
    speeds, current = {}, None
    for line in journal.splitlines():
        loaded = re.search(r'loaded meta data with .* from (/\S+\.gguf)', line)
        if loaded:
            current = loaded[1]
        elif current and re.search(r'^\s*eval time', line):
            match = re.search(r'([\d.]+) tokens per second', line)
            if match:
                speeds.setdefault(current, []).append(float(match[1]))
    return {path: round(statistics.median(v[-30:]), 1) for path, v in speeds.items()}


# ---- state ---------------------------------------------------------------

def load(path):
    try:
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def store(path, data):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def record_source(state, repo, pattern, backend, base):
    """Remember where a download came from, at the moment it is confirmed."""
    data = load(state)
    sources = data.setdefault('sources', {})
    sources[repo] = dict(base=base or sources.get(repo, {}).get('base', ''), backend=backend,
                         pattern=pattern, at=int(time.time()))
    store(state, data)


def record_worked(state, model):
    """A model that reached Listening under the panel. Writes at most every 10 minutes."""
    if not model:
        return
    data = load(state)
    worked = data.setdefault('worked', {})
    now = int(time.time())
    seen = worked.get(model, {})
    if now - seen.get('last', 0) < 600:
        return
    worked[model] = dict(first=seen.get('first', now), last=now, starts=seen.get('starts', 0) + 1)
    store(state, data)


# ---- inventory -------------------------------------------------------------

def inventory(ctx):
    rows = (scan_strata(ctx['strata_source'], ctx['strata_data']) if ctx.get('strata_source') else [])
    for folder in ctx.get('folders') or [ctx['models']]:
        rows += scan_folder(folder)
    rows += scan_folder(ctx['llama_cache'], 'cache') + scan_hub(ctx['hub'])
    rows += scan_media(ctx.get('media', []))
    owners = {}
    for row in rows:
        for p in row['paths']:
            owners.setdefault(p, set()).add(row['id'])
    state = load(ctx['state'])
    sources, worked = state.get('sources', {}), state.get('worked', {})
    updates = load(ctx['updates'])
    speeds = llama_speeds(ctx['journal']('llama')) if ctx.get('journal') else {}
    by_id = {r['id']: r for r in rows}
    for row in rows:
        real = {chain(p)[-1] for p in row['paths']}
        shared = {p for p in real if len(owners.get(p, ())) > 1}
        row['size'] = sum(size_of(p) for p in real)
        row['shared'] = sum(size_of(p) for p in shared)
        row['shared_with'] = sorted({by_id[o]['title'] for p in shared for o in owners[p] if o != row['id']})
        row['used_by'] = [k for k, model in ctx['profiles'].items() if model and model == row['use']]
        row['running'] = any(ctx['running'].get(k) for k in row['used_by'])
        source = sources.get(row.get('source', ''), {})
        if source.get('base'):
            row['group'] = base_name(source['base'])
        if not row.get('modified'):
            row['modified'] = bool(finder.MODIFIED.search(row.get('source', '') or row['title']))
        use = worked.get(row['use'])
        speed = strata_speed(row['log']) if row.get('log') else speeds.get(row['use'])
        row['worked'] = dict(starts=(use or {}).get('starts', 0), last=(use or {}).get('last', 0), speed=speed) if use or speed else None
        row['update'] = updates.get(row['id'])
        row['paths'] = [str(p) for p in row['paths']]
    # Merge groups whose names differ only in case or punctuation.
    titles = {}
    for row in rows:
        titles.setdefault(finder.compact(row['group']), row['group'])
    groups = {}
    for row in rows:
        key = finder.compact(row['group'])
        groups.setdefault(key, dict(key=key, title=titles[key], entries=[]))['entries'].append(row)
    rank = {'strata': 0, 'muse': 1, 'llama': 2, 'files': 3}
    out = []
    for g in groups.values():
        g['entries'].sort(key=lambda r: (rank.get(r['backend'], 4), r.get('stale', False), -r['size']))
        reals = {}
        for r in g['entries']:
            for p in r['paths']:
                reals[chain(Path(p))[-1]] = True
        g['size'] = sum(size_of(p) for p in reals)
        out.append(g)
    out.sort(key=lambda g: -g['size'])
    reals = {chain(p)[-1] for p in owners}
    return dict(groups=out, disks=disks(ctx), total=sum(size_of(p) for p in reals))


def disks(ctx):
    seen, out = set(), []
    for label, root in (('Models', ctx['models']), ('Hugging Face cache', ctx['hub']), ('Strata', ctx.get('strata_data'))):
        if not root:
            continue
        probe = Path(root)
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        try:
            dev = probe.stat().st_dev
            usage = shutil.disk_usage(probe)
        except OSError:
            continue
        if dev in seen:
            continue
        seen.add(dev)
        out.append(dict(label=label, path=str(probe), total=usage.total, used=usage.used, free=usage.free))
    return out


def find(ctx, entry):
    data = inventory(ctx)
    for g in data['groups']:
        for row in g['entries']:
            if row['id'] == entry:
                return row, data
    raise ValueError('That model is no longer on disk. Refresh the list.')


def delete_plan(ctx, entry):
    """Paths only this entry uses, all inside the model folders."""
    row, data = find(ctx, entry)
    if row['running']:
        raise ValueError(f"Stop {', '.join(row['used_by'])} first: it is using this model.")
    if row.get('kind') == 'partial' and row.get('active'):
        raise ValueError('This download was written to in the last hour and may still be running.')
    owners = {}
    for g in data['groups']:
        for r in g['entries']:
            for p in r['paths']:
                owners.setdefault(p, set()).add(r['id'])
    roots = [Path(r).resolve() for r in ctx['delete_roots'] if r]
    remove = []
    for p in row['paths']:
        if owners[p] != {row['id']}:
            continue
        path = Path(p)
        target = Path(os.path.normpath(path.parent.resolve() / path.name))
        inside = [r for r in roots if r in target.parents]
        if not inside:
            raise ValueError(f'Refusing a path outside the model folders: {p}')
        if path.parent.resolve() == ctx['strata_source'].resolve() / 'terminal' and not re.match(r'strata-.+\.(json|log)$', path.name):
            raise ValueError(f'Refusing {p}')
        remove.append(str(path))
    if not remove:
        raise ValueError('Every file of this model is shared with another one; nothing to delete.')
    return row, remove


def update_check(ctx, hub=None):
    """Compare local file hashes with the repository's current ones."""
    hub = hub or finder.Hub()
    data = inventory(ctx)
    results, listings = {}, {}
    for g in data['groups']:
        for row in g['entries']:
            repo = row.get('source', '')
            if row.get('managed') or not finder.REPO.match(repo or '') or row.get('kind') == 'partial':
                continue
            if repo not in listings:
                try:
                    listings[repo] = {f['path']: f for f in hub.files(repo) if f.get('path')}
                except ValueError as exc:
                    listings[repo] = exc
            listing = listings[repo]
            if isinstance(listing, Exception):
                results[row['id']] = dict(error=str(listing)[:200])
                continue
            changed = []
            for p in row['paths']:
                path = Path(p)
                rel = next((str(path.relative_to(base)) for base in path.parents
                            if base.name == row.get('revision') or base.name == repo.split('/')[-1]), '')
                remote = listing.get(rel)
                if not remote:
                    continue
                local = local_hash(path)
                want = (remote.get('lfs') or {}).get('sha256')
                if local and want and local != want:
                    changed.append(dict(path=rel, title=(remote.get('last_commit') or {}).get('title', ''),
                                        date=(remote.get('last_commit') or {}).get('date', '')[:10]))
            results[row['id']] = dict(available=bool(changed), files=[c['path'] for c in changed],
                                      title=changed[0]['title'] if changed else '', date=changed[0]['date'] if changed else '',
                                      checked=int(time.time()))
    store(ctx['updates'], results)
    return results
