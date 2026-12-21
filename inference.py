#!/usr/bin/env python3
"""Shared local inference profiles, command recipes and desktop entry points."""
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile

import extensions
import packages
import panel_tools
import gpus
import guidance
import media
import models as finder
import library
import preferences
import storage

HERE = Path(__file__).resolve().parent
HOME = Path.home()
CONFIG = preferences.CONFIG
OPENCODE = CONFIG.parent.parent / 'opencode/opencode.json'
# New installs go to the AI home; existing checkouts in earlier places keep working.
SOURCE = preferences.strata_source()
MODELS = preferences.models_folder()
# Download folders still scanned: earlier AI homes' and the old ~/Models.
LEGACY_MODELS = [*(home / 'models' for home in preferences.homes()), HOME / 'Models']
DATA_HOME = Path(os.getenv('XDG_DATA_HOME') or HOME / '.local/share')
CACHE = Path(os.getenv('XDG_CACHE_HOME') or HOME / '.cache')
HUB = Path(os.getenv('HF_HUB_CACHE') or Path(os.getenv('HF_HOME') or CACHE / 'huggingface') / 'hub')
NAMES = {'llama': 'llama.cpp', 'strata': 'Strata', 'muse': 'Muse'}
DEFAULTS = {
    'llama': dict(model='', port='8081', context='8192', layers='auto', cache='f16', kv='on'),
    'strata': dict(model='', port='8080', parallel='1', queue='8', context='', resident='', reserve='', lan='off'),
    'muse': dict(model='', port='8000', context='', concurrency='4', prefixes='8', dflash='auto', vision=''),
}
LABELS = dict(model='Model', port='Port', context='Context tokens', layers='GPU layers',
              parallel='Parallel slots', queue='Queue limit', dflash='DFlash', vision='Vision file', cache='KV precision', kv='KV on GPU',
              concurrency='Sessions', prefixes='Prefix cache slots', resident='KV in VRAM · tokens', reserve='VRAM reserve · MiB',
              lan='LAN access')
PULL = {'llama': ['Hugging Face repository', 'org/model-GGUF', 'File pattern', '*Q4_K_M*.gguf'],
        'strata': ['Model family', 'qwen', 'Size', 'Q2_0'],
        'muse': ['Checkpoint', 'glimmer_1_5', 'Variant (optional)', 'cuda-int4-text']}
STRATA_FLAGS = {'context': ('--max-context', '--context', '--ctx'),
                'resident': ('--kv-resident',), 'reserve': ('--vram-reserve-mib',)}


def strata_values(path):
    cfg = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    return strata_defaults(cfg)


def strata_defaults(cfg):
    if not isinstance(cfg, dict) or not isinstance(cfg.get('args'), list) or not isinstance(cfg.get('user_args', []), list):
        raise ValueError('Expected a Strata run configuration')
    values = dict.fromkeys(STRATA_FLAGS, '')
    for args in [cfg.get('args', []), cfg.get('user_args', [])]:
        for i, flag in enumerate(args[:-1]):
            for field, flags in STRATA_FLAGS.items():
                if flag in flags:
                    values[field] = str(args[i+1])
    return values


def validate_memory(p, effective):
    effective.update({k: p[k] for k in STRATA_FLAGS if p[k]})
    if effective['context'] and int(effective['resident'] or 0) > int(effective['context']):
        raise ValueError('Resident KV tokens cannot exceed the context length')


def strata_config(p):
    path = Path(local(p['model'], ['.json']))
    cfg = json.loads(path.read_text(encoding='utf-8-sig'))
    validate_memory(p, strata_defaults(cfg))
    args = cfg['args']
    if not any(p[k] for k in STRATA_FLAGS):
        return str(path)
    for key, flags in STRATA_FLAGS.items():
        if not p[key]:
            continue
        for group in (args, cfg.get('user_args', [])):
            flag = next((f for f in flags if f in group), flags[0])
            if flag in group:
                index = group.index(flag)
                if key == 'resident' and int(p[key]) == 0:
                    del group[index:index+2]
                else:
                    group[index+1:index+2] = [p[key]]
            elif group is args and not (key == 'resident' and int(p[key]) == 0):
                group.extend([flag, p[key]])
    # The original, including setup's args_written baseline, stays untouched.
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = CONFIG.parent / 'strata-launch.json'
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, mode='w', delete=False) as out:
        json.dump(cfg, out, indent=2)
    os.replace(out.name, target)
    return str(target)


def gpu():
    """(The GPU the panel measures and plans for, or None; a note when none could be read)."""
    found, note = gpus.detect()
    return gpus.pick(found, preferences.chosen('gpu')[0]), note


def memory():
    """Available RAM and the chosen GPU's free VRAM, in GiB (0 when unknown)."""
    ram = next((int(line.split()[1])/2**20 for line in Path('/proc/meminfo').read_text().splitlines()
                if line.startswith('MemAvailable:')), 0)
    card, _ = gpu()
    return ram, card['free'] / 1024 if card else 0


def service_pids():
    """Processes of the panel's units, from the user manager's cgroups."""
    uid = os.getuid()
    manager = Path(f'/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service')
    pids = []
    for procs in manager.glob('*/inference-panel-*.service/cgroup.procs'):
        try:
            pids += [int(pid) for pid in procs.read_text().split()]
        except (OSError, ValueError):
            continue
    return pids


def gib(mib):
    return round(mib / 1024, 1)


def usage():
    """RAM and GPU totals plus VRAM held by each panel-managed service."""
    info = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        name, value = line.split(':', 1)
        info[name] = int(value.split()[0])
    card, note = gpu()
    result = dict(ram=dict(used=gib((info['MemTotal'] - info['MemAvailable']) / 1024),
                           total=gib(info['MemTotal'] / 1024)), gpu=None, services={}, gpu_note=note)
    if not card:
        return result
    result['gpu'] = dict(used=gib(card['used']), total=gib(card['total']), name=card['name'])
    try:
        apps = gpus.held(card, () if card['vendor'] == 'nvidia' else service_pids())
    except (ValueError, OSError, subprocess.SubprocessError):
        return result
    held = {}
    for pid, mib in apps.items():
        try:
            cgroup = Path(f'/proc/{pid}/cgroup').read_text()
        except OSError:
            continue
        match = re.search(r'/inference-panel-([a-z][a-z0-9-]*)\.service', cgroup)
        if match:
            held[match[1]] = held.get(match[1], 0) + mib
    result['services'] = {key: gib(mib) for key, mib in held.items()}
    return result


def held(key, use=None):
    """RAM (excluding page cache) and VRAM in GiB used by a panel-managed service.
    `use`: a usage() result to read the VRAM from, saving a second query."""
    ram = 0.0
    try:
        group = subprocess.run(['systemctl', '--user', 'show', unit(key), '-p', 'ControlGroup', '--value'],
                               capture_output=True, text=True, timeout=3).stdout.strip()
        if group:
            base = Path('/sys/fs/cgroup') / group.lstrip('/')
            stat = dict(line.split() for line in (base / 'memory.stat').read_text().splitlines())
            # The cgroup counts shared memory (Strata's page-locked buffers) as
            # "file", but only the file LRU lists are page cache the OS can drop.
            cache = int(stat.get('active_file', 0)) + int(stat.get('inactive_file', 0))
            ram = max(0, int((base / 'memory.current').read_text()) - cache) / 2**30
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return ram, (use or usage())['services'].get(key, 0.0)


def gguf_options(files, ram, gpu):
    sizes = {f['path']: f['size'] for f in files if f.get('size') and f['path'].endswith('.gguf')
             and 'mmproj' not in f['path'].lower() and not re.search(r'[?*\[]', f['path'])}
    result = []
    for name, size in sizes.items():
        match = re.search(r'-(\d{5})-of-(\d{5})\.gguf$', name)
        if match:
            index, count = match.groups()
            if index != '00001' or int(count) > len(sizes):
                continue
            prefix = name[:match.start()]
            shards = [f'{prefix}-{i:05}-of-{count}.gguf' for i in range(1, int(count)+1)]
            if not all(s in sizes for s in shards):
                continue
            size = sum(sizes[s] for s in shards)
            name = f'{prefix}-*-of-{count}.gguf'
        gib = size / 2**30
        fit = ('GPU candidate' if gib <= gpu * .8 else 'RAM candidate' if gib <= ram * .8
               else 'Partial offload possible' if gib <= (ram+gpu)*.8 else 'Low free memory')
        result.append(dict(variant=name, detail=f'{gib:.1f} GiB · {fit}', size=gib))
    return sorted(result, key=lambda r: r['size'])


WEIGHTS = ('.safetensors', '.gguf', '.ckpt', '.pt', '.pth', '.bin', '.sft')


def media_files(files, gpu):
    rows = []
    for f in files:
        path, size = f.get('path', ''), f.get('size')
        if not size or not path.lower().endswith(WEIGHTS) or re.search(r'[?*\[]', path):
            continue
        gib = size / 2**30
        fit = ('Fits free VRAM' if gib <= gpu * .8 else 'Larger than free VRAM') if gpu else 'VRAM unknown'
        rows.append(dict(variant=path, title=path, detail=f'{gib:.1f} GiB · {fit}', size=gib))
    return sorted(rows, key=lambda r: r['size'])


def hf_files(name):
    if len(name.split('/')) != 2:
        raise ValueError('Enter a Hugging Face owner/repository first')
    for part in name.split('/'):
        token(part)
    result = subprocess.run(['hf', 'models', 'ls', name, '-R', '--json'],
                            capture_output=True, timeout=45, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip()[-300:] or 'Could not query Hugging Face')
    return json.loads(result.stdout)


def discover(key, name):
    if key not in NAMES:
        rows = media_files(hf_files(name), memory()[1])
        return dict(note='Weight files in this repository. Pick one, then choose its folder.',
                    rows=[dict(r, name=name) for r in rows])
    if key == 'llama':
        files = hf_files(name)
        ram, gpu = memory()
        vram = f'{gpu:.1f} GiB free VRAM' if gpu else 'VRAM unknown'
        rows = gguf_options(files, ram, gpu)
        return dict(note=f'{ram:.1f} GiB available RAM · {vram}. Estimates exclude KV cache and runtime overhead.',
                    rows=[dict(r, name=name, title=r['variant']) for r in rows])
    if key == 'muse':
        result = subprocess.run([binary(key), 'pull', '--list'], text=True, timeout=20, capture_output=True)
        if result.returncode:
            raise ValueError(result.stderr.strip() or 'Muse catalog unavailable')
        rows = []
        family = ''
        for line in result.stdout.splitlines():
            if re.match(r'^  [\w.-]+ \(aliases:', line):
                family = line.split()[0]
            elif family and line.startswith('    ') and line.strip() and '[needs ' not in line:
                variant = line.split()[0]
                rows.append(dict(name=family, variant=variant, title=variant, detail=family + '  ' + line.strip()[len(variant):]))
        return dict(note='Muse variants for this platform. Leave variant empty for automatic selection.', rows=rows)
    try:
        data = strata_catalog()
    except Exception as exc:
        raise ValueError(f'Strata catalog unavailable: {exc}') from exc
    rows = []
    for family in data['families']:
        for size in family['sizes']:
            if size.get('offered') is False:
                continue
            detail = size.get('on_this_pc') or 'Fit unknown'
            if size.get('download_gb'):
                detail += f" · {size['download_gb']:.1f} GB download"
            rows.append(dict(title=f"{family['title']} · {size['model']}", name=family['family'],
                             variant=size['model'], detail=detail))
    return dict(note=data['summary'], rows=rows)


def strata_catalog():
    root = SOURCE / 'terminal'
    for path in (str(root / 'tools'), str(root)):
        if path not in sys.path:
            sys.path.insert(0, path)
    import strata_mcp
    return strata_mcp.Tools(strata_mcp.Strata(root)).strata_models()


def strata_data():
    return Path(os.getenv('STRATA_DATA_DIR') or SOURCE.parent / 'Strata-data')


def legacy_models():
    return list(dict.fromkeys(p.absolute() for p in LEGACY_MODELS if p.is_dir() and p.absolute() != MODELS))


def model_folders():
    """Folders of hf --local-dir downloads: the chosen one, earlier ones, and ones the user added."""
    folders = [MODELS] + legacy_models()
    for folder in storage.user_model_folders(storage_paths()):
        if folder not in folders:
            folders.append(folder)
    return folders


def strata_files():
    """Names of the model files already in Strata's data folder."""
    data = strata_data() / 'models'
    names = set()
    for folder in data.glob('*'):
        if folder.is_dir():
            names.update(p.name for p in folder.iterdir() if p.is_file())
    return frozenset(names)


def muse_listing():
    result = subprocess.run([binary('muse'), 'pull', '--list'], text=True, timeout=20, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'Muse catalog unavailable')
    return result.stdout


def resolve_models(query):
    if len(query) > 300:
        raise ValueError('Model name too long')
    ram, gpu = memory()
    present = {k for k in ('strata', 'muse') if Path(binary(k)).is_file()}
    result = finder.resolve(query, ram, gpu, strata=strata_catalog if 'strata' in present else None,
                            muse=muse_listing if 'muse' in present else None,
                            on_disk=strata_files() if 'strata' in present else frozenset())
    vram = f'{gpu:.1f} GiB free VRAM' if gpu else 'VRAM unknown'
    result['memory'] = f'{ram:.1f} GiB available RAM · {vram}'
    result['folder'] = str(MODELS)
    return result


def models(key):
    if key == 'strata':
        files = (SOURCE / 'terminal').glob('strata-*.json')
        return sorted(str(p) for p in files if 'shared-settings' not in p.name)
    roots = model_folders() + [CACHE / 'llama.cpp', HUB]
    found = set()
    for root in roots:
        for ext in (['gguf'] if key == 'llama' else ['pte', 'ptn']):
            for path in root.rglob('*.' + ext):
                if 'mmproj' in path.name.lower() or not path.is_file():
                    continue
                split = re.search(r'-(\d{5})-of-(\d{5})\.gguf$', path.name)
                if split:
                    index, count = split.groups()
                    if index != '00001' or not all(
                        path.with_name(f'{path.name[:split.start()]}-{i:05}-of-{count}.gguf').is_file()
                        for i in range(2, int(count) + 1)
                    ):
                        continue
                found.add(str(path))
    return sorted(found)


def settings():
    return json.loads(CONFIG.read_text()) if CONFIG.exists() else {}


def registry():
    return media.services(reserved=NAMES)


def profile(key, changes=None):
    if key not in NAMES:
        spec = registry()[key]
        if changes or spec.get('host'):
            raise ValueError('Media ports are fixed')
        return dict(port=spec['port'])
    values = DEFAULTS[key] | settings().get(key, {}) | (changes or {})
    if values.keys() != DEFAULTS[key].keys():
        raise ValueError('Unknown profile field')
    for field, value in values.items():
        if not isinstance(value, str) or '\x00' in value or '\n' in value:
            raise ValueError('Invalid field value')
        if key == 'strata' and field in STRATA_FLAGS and not value:
            continue
        if key == 'muse' and ((field == 'context' and not value) or (field == 'dflash' and value == 'auto')):
            continue
        if field == 'cache':
            if value not in ('f16', 'q8_0', 'q4_0'):
                raise ValueError('Use f16, q8_0 or q4_0 for KV precision')
        elif field in ('dflash', 'kv', 'lan'):
            if value not in ('on', 'off'):
                raise ValueError(f'{LABELS[field]} must be on or off')
        elif field not in ('model', 'vision') and not (field == 'layers' and value == 'auto'):
            low = 0 if field in ('layers', 'resident', 'reserve', 'prefixes') or (field == 'context' and key == 'llama') else 1
            high = {'port': 65535, 'queue': 4096, 'parallel': 1024}.get(field, 2147483647)
            if not value.isdecimal() or not low <= int(value) <= high:
                raise ValueError(f'{LABELS[field]} must be between {low} and {high}')
    return values


def save(key, changes):
    def change(data):
        values = profile(key, changes)
        if key == 'strata' and values['model']:
            validate_memory(values, strata_values(local(values['model'], ['.json'])))
        return data | {key: values, 'selected': key}
    preferences.write(change, CONFIG)


def binary(key):
    if key not in NAMES:
        spec = registry()[key]
        return str(media.markers(spec)[-1]) if not spec.get('host') and media.installed(spec) else ''
    if key == 'strata':
        return str(SOURCE / 'terminal/serve/server.py')
    name = 'llama-server' if key == 'llama' else 'muse-inference'
    # Desktop shells may start before the interactive shell adds uv's bin directory.
    found = shutil.which(name) or shutil.which(name, path=str(HOME / '.local/bin'))
    if not found and key == 'llama' and (built := packages.source_root() / 'build/bin' / name).is_file():
        found = str(built)
    return found or name


def local(value, extensions):
    path = Path(value).expanduser()
    if not path.is_absolute() or path.suffix.lower() not in extensions or not path.is_file():
        raise ValueError('Choose an existing ' + ' or '.join(extensions) + ' file')
    return str(path)


def launch(key, p):
    if key not in NAMES:
        return media.argv(registry()[key], p['port'])
    exe = binary(key)
    model = p['model']
    if key == 'muse':
        args = [exe, 'serve', '--host', '127.0.0.1', '--port', p['port'],
                '--concurrency', p['concurrency'], '--prefix-cache-entries', p['prefixes']]
        if p['context']:
            args.extend(['--context', p['context']])
        if model:
            args += ['--model', local(model, ['.pte', '.ptn'])]
        if p['vision']:
            args += ['--native-vision-ptn', local(p['vision'], ['.ptn'])]
        if p['dflash'] != 'auto':
            args.append('--dflash' if p['dflash'] == 'on' else '--no-dflash')
        return args
    # Only Strata may listen beyond this PC: its server checks Host and Origin
    # headers itself and warns when it runs without an API key.
    host = '0.0.0.0' if key == 'strata' and p['lan'] == 'on' else '127.0.0.1'
    bind = ['--host', host, '--port', p['port']]
    if key == 'llama':
        return [exe, '-m', local(model, ['.gguf']), '--ctx-size', p['context'],
                '--gpu-layers', p['layers'], '--cache-type-k', p['cache'], '--cache-type-v', p['cache'],
                '--kv-offload' if p['kv'] == 'on' else '--no-kv-offload', *bind]
    python = SOURCE / 'terminal/.venv/bin/python'
    return [str(python) if python.exists() else sys.executable, exe, '--engine', 'strata',
            '--config', strata_config(p), '--parallel', p['parallel'],
            '--max-queue', p['queue'], *bind]


def unit(key):
    return f'inference-panel-{key}.service'


def token(value):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', value):
        raise ValueError('Enter a name using letters, numbers, dots, underscores or dashes')
    return value


def media_pull(spec, name, pattern, folder):
    parts = name.split('/')
    if len(parts) != 2 or not pattern or pattern.startswith('-') or '..' in pattern.split('/'):
        raise ValueError('Enter org/repository and a file pattern')
    for part in parts:
        token(part)
    if folder not in spec.get('models', []):
        raise ValueError('Choose a model folder')
    return ['hf', 'download', name, '--include', pattern, '--local-dir', str(media.root(spec) / 'models' / folder)]


STRATA_PLE = ('q4', 'q8', 'default', 'bf16')
STRATA_DRAFTERS = ('mtp', 'dflash2', 'off')


def recipe(key, action, name='', variant='', folder='', options=None):
    if key not in NAMES and action == 'pull':
        return media_pull(registry()[key], name, variant, folder)
    if key not in NAMES and action != 'logs':
        return media.setup(registry()[key], action, registry())
    if action == 'update':
        try:
            panel_tools.installed_version(key, binary(key))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise ValueError('Cannot verify this installation. Update it manually.') from exc
        if key == 'llama':
            return packages.update(binary(key))
        if key == 'strata':
            return [str(SOURCE / 'setup.sh'), '--update', '--no-start']
        return ['uv', 'tool', 'upgrade', 'muse-inference']
    if action == 'logs':
        return ['journalctl', '--user', '-u', unit(key), '-n', '100', '-f']
    if action == 'pull':
        if key == 'llama':
            parts = name.split('/')
            if len(parts) != 2 or not variant or variant.startswith('-') or '..' in variant.split('/'):
                raise ValueError('Enter org/repository and a file pattern')
            dest = MODELS.joinpath(*(token(part) for part in parts))
            return ['hf', 'download', name, '--include', variant, '--local-dir', str(dest)]
        if key == 'strata':
            options = options or {}
            extra = []
            if options.get('ple'):
                if options['ple'] not in STRATA_PLE:
                    raise ValueError('Unknown PLE table')
                extra += ['--ple', options['ple']]
            if options.get('drafter'):
                if options['drafter'] not in STRATA_DRAFTERS:
                    raise ValueError('Unknown drafter')
                extra += ['--drafter', options['drafter']]
            # The panel showed the build and its parts; setup takes its recommended answers for the rest.
            return [str(SOURCE / 'setup.sh'), '--family', token(name), '--model', token(variant), *extra, '--yes', '--no-start']
        return [binary(key), 'pull', token(name)] + (['--variant', token(variant)] if variant else [])
    if action == 'install':
        if key == 'llama':
            return packages.install(gpus.vendor())
        if key == 'muse':
            return ['uv', 'tool', 'install', '--python', '3.12', 'muse-inference']
        if (SOURCE / 'setup.sh').is_file():
            return [str(SOURCE / 'setup.sh'), '--no-start']
        return ['git', 'clone', 'https://github.com/Niko1221/Strata.git', str(SOURCE)]
    if action == 'remove':
        if key == 'llama':
            try:
                return packages.remove(binary(key))
            except (OSError, subprocess.SubprocessError) as exc:
                raise ValueError('No llama.cpp installation the panel can remove') from exc
        if key == 'muse':
            return ['uv', 'tool', 'uninstall', 'muse-inference']
        if not (SOURCE / 'terminal/strata.py').is_file() or SOURCE.is_symlink() or SOURCE in (HOME, Path('/')):
            raise ValueError('No removable Strata checkout found')
        archive = SOURCE.with_name(SOURCE.name + '.disabled')
        if archive.exists():
            raise ValueError(f'Archive already exists at {archive}')
        return ['mv', '-T', '--no-clobber', '--', str(SOURCE), str(archive)]
    raise ValueError('Unknown action')


def service(key):
    result = subprocess.run(['systemctl', '--user', 'show', unit(key),
                             '-p', 'ActiveState', '-p', 'Description'],
                            text=True, capture_output=True, timeout=4)
    info = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    match = DESCRIPTION.fullmatch(info.get('Description', ''))
    state = info.get('ActiveState', 'unavailable')
    if state != 'inactive' and not match and state != 'unavailable':
        return 'foreign', None
    return state, int(match[1]) if match else None


# The unit description records the port and, for a LAN bind, says so: the
# panel reads both back from the running unit rather than the saved profile.
DESCRIPTION = re.compile(r'Inference panel port (\d+)( on LAN)?')


def on_lan(key):
    """Whether the panel-managed unit of `key` was started listening on the LAN."""
    try:
        result = subprocess.run(['systemctl', '--user', 'show', unit(key), '-p', 'Description'],
                                text=True, capture_output=True, timeout=4)
    except (OSError, subprocess.TimeoutExpired):
        return False
    match = DESCRIPTION.fullmatch(result.stdout.strip().partition('=')[2])
    return bool(match and match[2])


def lan_address():
    """This PC's IPv4 address on the default route (a UDP connect sends nothing), or None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('10.255.255.255', 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith(('127.', '169.254.', '0.')) else ip


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.15)
        return s.connect_ex(('127.0.0.1', port)) == 0


def status(key):
    state, current = service(key)
    port = current or int(profile(key).get('port', 8000))
    busy = state != 'unavailable' and listening(port)
    owned = state in ('active', 'activating', 'deactivating')
    label = {'unavailable': 'No user bus', 'foreign': 'Unit busy', 'failed': 'Failed',
             'deactivating': 'Stopping'}.get(state)
    if state == 'failed' and busy:
        label = 'Port busy'
    if not label:
        label = ('Listening' if busy else 'Starting') if owned else ('Port busy' if busy else 'Stopped')
    path = registry()[key].get('web_path', '/') if key not in NAMES else '/'
    web_url = f'http://127.0.0.1:{port}{path}' if label == 'Listening' and key != 'muse' else None
    lan = key == 'strata' and owned and on_lan(key)
    ip = lan_address() if lan and label == 'Listening' else None
    return dict(state=label, port=port, owned=owned, installed=Path(binary(key)).is_file(), web_url=web_url,
                lan=lan, lan_url=f'http://{ip}:{port}/' if ip else None)


def server_json(port, path):
    # Contact only the managed loopback listener, without proxies or redirects.
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=4)
    try:
        conn.request('GET', path)
        response = conn.getresponse()
        if response.status == 200:
            data = json.loads(response.read(2**20))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    raise ValueError('Model information unavailable. Wait for loading to finish and retry.')


def section(parent, key):
    value = parent.setdefault(key, {})
    if not isinstance(value, dict):
        raise ValueError(f'Expected an object for {key} in OpenCode settings')
    return value


def write_private(path, content):
    out = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with out:
            out.write(content)
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def configure_opencode(key):
    info = status(key)
    if info['state'] != 'Listening':
        raise ValueError('Start a panel-managed server first')
    port = info['port']
    rows = server_json(port, '/v1/models').get('data')
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise ValueError('No model available yet. Retry after loading.')
    row = rows[0]  # The panel starts one model per service.
    mid = row.get('id')
    if not isinstance(mid, str) or not mid.strip():
        raise ValueError('The server returned no model ID')
    limit = row.get('limit')
    context = (limit.get('context') if isinstance(limit, dict) else None) or row.get('context_length')
    if key == 'llama' and not context:
        props = server_json(port, '/props')
        defaults = props.get('default_generation_settings')
        context = defaults.get('n_ctx') if isinstance(defaults, dict) else None
    if type(context) is not int or context <= 0:
        raise ValueError('Server reported no context length. Retry after loading.')

    if OPENCODE.is_symlink() or OPENCODE.with_suffix('.jsonc').exists():
        raise ValueError('OpenCode uses a symlink or JSONC. Configure the provider manually.')
    original = OPENCODE.read_bytes() if OPENCODE.exists() else None
    try:
        cfg = json.loads(original) if original is not None else {}
    except ValueError as exc:
        raise ValueError('Invalid opencode.json. Fix the JSON before retrying.') from exc
    if not isinstance(cfg, dict) or 'provider' in cfg:
        raise ValueError('Expected an OpenCode v2 JSON configuration')
    cfg.setdefault('$schema', 'https://opencode.ai/config.json')
    cfg.setdefault('model', f'{key}/{mid}')
    provider = section(section(cfg, 'providers'), key)
    provider.setdefault('name', f'{NAMES[key]} (local)')
    package = '@opencode/ai/providers/openai-compatible'
    if provider.setdefault('package', package) != package:
        raise ValueError(f'OpenCode provider {key} already uses a different package')
    section(provider, 'settings')['baseURL'] = f'http://127.0.0.1:{port}/v1'
    model = section(section(provider, 'models'), mid)
    model.setdefault('name', mid)
    section(model, 'limit')['context'] = context
    caps = section(model, 'capabilities')
    caps.setdefault('tools', True)
    caps.setdefault('output', ['text'])
    architecture = row.get('architecture')
    inputs = architecture.get('input_modalities') if isinstance(architecture, dict) else None
    if isinstance(inputs, list) and inputs:
        caps['input'] = inputs
    if key == 'strata':
        section(caps, 'reasoning').update(supported=True, effort=['none', 'low', 'medium', 'high', 'xhigh'])

    if original is None or cfg != json.loads(original):
        OPENCODE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if original is not None:
            write_private(OPENCODE.with_suffix('.json.bak'), original)
        write_private(OPENCODE, (json.dumps(cfg, indent=2) + '\n').encode())
    return f'OpenCode configured. Restart OpenCode and select {key}/{mid} in /models.'


def checked(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'Command failed')


def control(key, action, changes):
    state, current = service(key)
    if state in ('unavailable', 'foreign'):
        raise ValueError('Check your systemd user session and unit name')
    owned = state in ('active', 'activating', 'deactivating')
    if action in ('stop', 'restart') and not owned:
        raise ValueError('No panel-managed server to stop')
    if action == 'start' and owned:
        raise ValueError('Already running. Use Restart to apply changes.')
    if action != 'stop':
        p = profile(key, changes)
        args = launch(key, p)
        if not Path(binary(key)).is_file():
            raise ValueError('Install the backend first')
        port = int(p.get('port', 8000))
        if (not owned or port != current) and listening(port):
            raise ValueError(f'Port {port} is in use')
    if owned:
        checked(['systemctl', '--user', 'stop', unit(key)])
    if action == 'stop':
        return 'Server stopped'
    cwd = SOURCE / 'terminal' if key == 'strata' else HOME
    env = []
    if key not in NAMES:
        spec = registry()[key]
        cwd = media.root(spec)
        env = [f'--setenv={name}={value}' for name, value in media.environment(spec).items()]
    checked(['systemd-run', '--user', '--collect', '--unit', unit(key),
             '--description', f'Inference panel port {port}' + (' on LAN' if p.get('lan') == 'on' else ''),
             '--property=Type=exec',
             '--expand-environment=no', '--working-directory', str(cwd), *env, '--', *args])
    if key in NAMES:
        save(key, p)
    return 'Launch submitted · check Logs if the server exits'


MODEL_STATE = CONFIG.parent / 'models.json'


def snapshot():
    states = {k: status(k) for k in NAMES}
    for k, state in states.items():
        if state['state'] == 'Listening' and state['owned']:
            try:
                library.record_worked(MODEL_STATE, profile(k).get('model', ''))
            except OSError:
                pass
    return states


def journal(key):
    try:
        return subprocess.run(['journalctl', '--user', '-u', unit(key), '-n', '20000', '-o', 'cat', '--no-pager'],
                              capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def library_context():
    hosts = [(k, s['name'], media.root(s) / 'models', s.get('models', [])) for k, s in registry().items()
             if s.get('models') and not s.get('host')]
    folders = model_folders()
    return dict(models=MODELS, folders=folders, hub=HUB, llama_cache=CACHE / 'llama.cpp',
                strata_source=SOURCE if (SOURCE / 'terminal').is_dir() else None, strata_data=strata_data(),
                media=hosts, profiles={k: profile(k).get('model', '') for k in NAMES},
                running={k: status(k)['owned'] for k in NAMES}, state=MODEL_STATE,
                updates=CACHE / 'inference-panel/model-updates.json', journal=journal,
                delete_roots=[*folders, HUB, CACHE / 'llama.cpp', strata_data(), SOURCE / 'terminal']
                + [root for _, _, root, _ in hosts])


def storage_paths():
    return dict(locations=CONFIG.parent / 'locations.json', state_dir=CACHE / 'inference-panel')


def storage_context():
    services = [(k, s['name'], media.root(s)) for k, s in registry().items() if not s.get('host')]
    return library_context() | storage_paths() | dict(
        home=preferences.ai_home(), panel=HERE, user_home=HOME, cache=CACHE, data_home=DATA_HOME,
        legacy_models=legacy_models(), services=services)


def model_recipe(kind, entry):
    ctx = library_context()
    if kind == 'delete':
        _, paths = library.delete_plan(ctx, entry)
        return ['rm', '-rf', '--one-file-system', '--', *paths]
    row, _ = library.find(ctx, entry)
    if row.get('managed') or not finder.REPO.match(row.get('source') or ''):
        raise ValueError('Update this model with its own backend.')
    pattern = row.get('pattern') or ''
    if row['backend'] == 'muse':
        pattern = str(Path(row['use']).parent.name) + '/*'
    if not pattern or pattern.startswith('-'):
        raise ValueError('No file pattern recorded for this model.')
    args = ['hf', 'download', row['source'], '--include', pattern]
    if row.get('kind') == 'folder':
        args += ['--local-dir', row.get('local_dir') or str(MODELS.joinpath(*row['source'].split('/')))]
    return args


def catalog():
    installed = [k for k in NAMES if Path(binary(k)).is_file()]
    selected = settings().get('selected', 'strata')
    if selected not in installed:
        selected = next(iter(installed), 'llama')
    files = {k: models(k) for k in installed}
    defaults = {}
    for path in files.get('strata', []):
        try:
            defaults[path] = strata_values(path)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    ways = dict(llama=packages.describe(packages.method(), gpus.vendor()),
                strata='Source checkout · Git', muse='uv tool · Python 3.12')
    return dict(selected=selected, installed=installed, names=NAMES, labels=LABELS, ways=ways,
                profiles={k: profile(k) for k in NAMES}, pull=PULL,
                models=files, defaults=defaults, apps=panel_tools.apps(),
                kinds=media.KINDS, services=[media.public(k, s) for k, s in registry().items()],
                page=settings().get('ui', {}).get('page', 'home'))


def model_count(spec):
    base = media.root(spec) / 'models'
    return sum(1 for folder in spec.get('models', []) if (base / folder).is_dir()
               for path in (base / folder).rglob('*') if path.suffix.lower() in WEIGHTS and path.is_file())


PAGES = ('home', 'chat', 'models', 'storage', 'image', '3d', 'voice', 'apps', 'extensions', 'backends',
         'settings', 'hermes', 'servers', 'connections')


def save_ui(data):
    if data.get('page') not in PAGES:
        raise ValueError('Unknown page')
    page = data['page']
    preferences.write(lambda settings: settings | {'ui': {'page': page}}, CONFIG)
    return ''


def services_file():
    path = media.config_path()
    if not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text('{}\n')
    return str(path)


def media_status():
    services = registry()
    result = {}
    for key, spec in services.items():
        if spec.get('host'):
            continue
        info = status(key)
        found = media.version(spec)
        info.update(version='.'.join(map(str, found)), upgrade=bool(spec.get('upgrade')) and info['installed'],
                    models=model_count(spec))
        result[key] = info
    for key, spec in services.items():
        host = spec.get('host')
        if host:
            parent = result[host]
            result[key] = dict(state=parent['state'], owned=parent['owned'], web_url=parent['web_url'],
                               installed=media.addon_installed(spec, services[host]),
                               blocker=media.addon_blocker(spec, services[host]), host=host)
    return result


def terminal(args, choice=None):
    prefix = preferences.terminal_prefix(choice)
    subprocess.Popen([*prefix, *args], start_new_session=True, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def dispatch(action, key, data):
    if key not in NAMES:
        services = registry()
        if key not in services:
            raise ValueError('Unknown backend')
        host = services[key].get('host')
        allowed = ('preview', 'run') if host else ('start', 'stop', 'logs', 'preview', 'run', 'discover')
        if action not in allowed:
            raise ValueError('Unknown media action')
        if action in ('preview', 'run') and data.get('kind') != 'pull' and \
                status(host or key)['state'] not in ('Stopped', 'Failed'):
            name = services[host or key]['name']
            raise ValueError(f'Stop {name} before setup and check its port.')
    if action == 'usage':
        return usage()
    if action == 'ui':
        return save_ui(data)
    if action == 'services-file':
        return services_file()
    if action == 'preferences':
        return preferences.overview()
    if action == 'preferences-save':
        return preferences.save(data)
    if action == 'terminal-test':
        # Try the page's unsaved choice; blank is Automatic. The variable still wins.
        choice = None if os.getenv(preferences.ENV['terminal']) else str(data.get('terminal', '')).strip()
        terminal(['sh', '-c', 'echo "The AI control panel runs reviewed commands in this window."'], choice)
        return 'Opened a test terminal'
    if action == 'opencode-launch':
        message = configure_opencode(key)
        panel_tools.launch_app('opencode', terminal)
        return message.split('.')[0] + ' · opening OpenCode'
    if action == 'guidance':
        ram, gpu = memory()
        use = usage()
        machine = dict(ram=use['ram']['total'], gpu=(use['gpu'] or {}).get('total', 0))
        reclaimed, now = status(key)['owned'], None
        if reclaimed:
            # Plan the restart: the running server's memory becomes free again.
            held_ram, held_gpu = held(key, use)
            ram, gpu = ram + held_ram, gpu + held_gpu if gpu else gpu
            now = dict(ram=held_ram, gpu=held_gpu)
        return guidance.inspect_model(key, data, ram, gpu, machine, now) | dict(reclaimed=reclaimed)
    if action == 'extensions':
        return extensions.inventory()
    if action == 'launch-app':
        return panel_tools.launch_app(data['id'], terminal)
    if action == 'updates':
        binaries = {k: path for k in NAMES if Path(path := binary(k)).is_file()}
        return panel_tools.updates(binaries, CACHE / 'inference-panel/updates.json', data.get('force', False))
    if action == 'discover':
        return discover(key, data.get('name', ''))
    if action == 'resolve':
        return resolve_models(str(data.get('query', '')))
    if action == 'library':
        return library.inventory(library_context()) | dict(folder=str(MODELS))
    if action == 'model-updates':
        results = library.update_check(library_context())
        found = sum(1 for r in results.values() if r.get('available'))
        return f'{found} update{"s" * (found != 1)} available' if found else 'All checked models are current'
    if action == 'catalog':
        return catalog()
    if action == 'storage':
        return storage.overview(storage_context())
    if action == 'storage-scan':
        return storage.scan(storage_context())
    if action == 'location-add':
        return storage.add_location(storage_context(), data.get('path', ''), data.get('kind', ''), data.get('name', ''))
    if action == 'location-remove':
        return storage.remove_location(storage_context(), str(data.get('id', '')))
    if action == 'status':
        return snapshot() | media_status()
    if action == 'save':
        save(key, data)
        return 'Saved · applies on next start'
    if action in ('start', 'stop', 'restart'):
        return control(key, action, data)
    if action == 'opencode':
        return configure_opencode(key)
    if action == 'logs':
        terminal(recipe(key, 'logs'))
        return 'Opened journal'
    if action in ('preview', 'run'):
        kind = data['kind']
        if kind == 'update' and status(key)['state'] not in ('Stopped', 'Failed'):
            raise ValueError('Stop the server before updating and check that its port is free.')
        if kind in ('delete', 'model-update'):
            args = model_recipe(kind, str(data.get('name', '')))
        elif kind in ('clean', 'cleanup'):
            args = storage.recipe(storage_context(), kind, str(data.get('name', '')))
        else:
            args = recipe(key, kind, data.get('name', ''), data.get('variant', ''), data.get('folder', ''),
                          {k: data[k] for k in ('ple', 'drafter') if data.get(k)})
        if kind == 'remove' and status(key)['owned']:
            raise ValueError('Stop this server before uninstalling')
        command = shlex.join(args)
        if action == 'preview':
            return command
        if command != data['confirmed']:
            raise ValueError('Command changed. Review again.')
        if kind == 'pull' and key in NAMES:
            try:
                library.record_source(MODEL_STATE, data.get('name', ''), data.get('variant', ''), key,
                                      str(data.get('base', ''))[:200])
            except OSError:
                pass
        terminal(args)
        return 'Opened terminal · refresh when finished'
    raise ValueError('Unknown action')


def panel():
    if subprocess.run(['qs', 'ipc', 'call', 'inference', 'toggle'], capture_output=True).returncode == 0:
        return
    path = str(HERE / 'panel')
    result = subprocess.run(['qs', 'ipc', '-p', path, 'call', 'inference', 'toggle'],
                            capture_output=True)
    if result.returncode:
        checked(['qs', '-d', '-n', '-p', path])


def tray():
    import tray_core
    import pystray
    from threading import Event
    from pystray import Menu, MenuItem

    stopped = Event()

    def quit_tray(icon):
        stopped.set()
        icon.stop()

    def open_view(view):
        return lambda: subprocess.Popen([sys.executable, __file__, view])

    def poll(icon):
        icon.visible = True
        previous = None
        while not stopped.is_set():
            try:
                states = snapshot()
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                icon.title = str(exc)
                previous = None
                stopped.wait(4)
                continue
            if states == previous:
                stopped.wait(4)
                continue
            previous = states
            icon.title = ' · '.join(f"{NAMES[k]}: {s['state']}" for k, s in states.items() if s['installed'])
            icon.icon = tray_core.ICONS['loaded' if any(s['owned'] for s in states.values()) else 'offline']
            icon.menu = Menu(MenuItem('AI control panel', open_view('panel'), default=True),
                             Menu.SEPARATOR,
                             *(MenuItem(f"{NAMES[k]} · {s['state']}  :{s['port']}", None, enabled=False)
                               for k, s in states.items() if s['installed']),
                             Menu.SEPARATOR, MenuItem('Quit tray', quit_tray))
            stopped.wait(4)

    pystray.Icon('inference-panel', tray_core.ICONS['offline'], 'AI control panel').run(setup=poll)


if __name__ == '__main__':
    os.environ['PATH'] = os.environ.get('PATH', os.defpath) + os.pathsep + str(HOME / '.local/bin')
    action, key, data = (sys.argv[1:] + [''] * 3)[:3]
    try:
        if action in ('panel', 'tray'):
            {'panel': panel, 'tray': tray}[action]()
        else:
            result = dispatch(action or 'status', key or 'strata', json.loads(data or '{}'))
            print(json.dumps(dict(result=result)))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(error=str(exc))))
        sys.exit(1)
