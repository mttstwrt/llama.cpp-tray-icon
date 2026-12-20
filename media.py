"""Registry of local media services: image, 3D, conversation and text-to-speech.

Built-in presets below can be extended or overridden in
``$XDG_CONFIG_HOME/inference-panel/services.json``. That file is written by the
user, like a shell profile; the panel only ever sends a service ID, never a
command. Commands still open in a terminal only after review.

A service either runs its own loopback server (``launch``) or is an add-on
installed into a host service (``host``), such as a ComfyUI node pack.
"""
import json
import os
from pathlib import Path
import re
import shlex
import shutil

import preferences

HERE = Path(__file__).resolve().parent
KINDS = {'image': 'Image', '3d': '3D', 'conversation': 'Conversation', 'tts': 'Text-to-speech'}
ID = re.compile(r'[a-z][a-z0-9-]{0,31}')
PLACEHOLDER = re.compile(r'\{(root|python|bin|port|host)\}')
FIELDS = {'name', 'kind', 'port', 'source', 'env', 'repo', 'python', 'setup', 'launch', 'environment',
          'marker', 'web_path', 'version_file', 'upgrade', 'note', 'vram', 'host', 'node', 'weights',
          'min_host_version', 'tools', 'models'}

PRESETS = {
    'comfy': dict(
        name='ComfyUI', kind='image', port='8188', source='ComfyUI', env='COMFYUI_SOURCE',
        repo='https://github.com/Comfy-Org/ComfyUI',
        setup=[['uv', 'pip', 'install', '--python', '{python}', '-r', '{root}/requirements.txt']],
        launch=['{python}', '{root}/main.py', '--listen', '127.0.0.1', '--port', '{port}'],
        marker=['{python}', '{root}/main.py'], version_file='comfyui_version.py', upgrade=True,
        models=['checkpoints', 'diffusion_models', 'loras', 'vae', 'text_encoders', 'upscale_models'],
        note='Node-based image workflows. Load a workflow, then pick its checkpoint.'),
    'dust': dict(
        name='Dust 9B', kind='3d', host='comfy', node='comfyui_dust', min_host_version='0.47.0',
        repo='https://github.com/Sandflow-ai/comfyui-dust', tools=['bwrap'], vram=12,
        weights=[['https://huggingface.co/Sandflow/dust-research-v1-comfyui/resolve/main/text_encoders/'
                  'dust-research-v1-9b_int8_convrot.safetensors',
                  'models/text_encoders/dust-research-v1-9b_int8_convrot.safetensors']],
        note='Text or image to GLB inside ComfyUI. Templates → Extensions → comfyui_dust.'),
    'haru': dict(
        name='Haru 4B', kind='conversation', port='8998', source='Haru', env='HARU_SOURCE',
        repo='https://github.com/higurashi-ai/Haru', vram=12,
        setup=[['uv', 'pip', 'install', '--python', '{python}', '-e', '{root}/haru']],
        launch=['{bin}/haru-server', '--hf-repo', 'higurashi-ai/Haru-4B', '--host', '127.0.0.1', '--port', '{port}'],
        note='Full-duplex spoken dialogue: it listens while it talks. Research base model, '
             'not an assistant. First start downloads weights.'),
    'kokoro': dict(
        name='Kokoro', kind='tts', port='8880', source='Kokoro-FastAPI', env='KOKORO_SOURCE',
        repo='https://github.com/remsky/Kokoro-FastAPI', web_path='/web/',
        setup=[['cd', '{root}'], ['uv', 'pip', 'install', '--python', '{python}', '-e', '.[gpu]'],
               ['{python}', 'docker/scripts/download_model.py', '--output', 'api/src/models/v1_0']],
        launch=['{python}', '-m', 'uvicorn', 'api.src.main:app', '--host', '127.0.0.1', '--port', '{port}'],
        marker=['{python}', '{root}/api/src/main.py'],
        environment={'USE_GPU': 'true', 'PYTHONPATH': '{root}:{root}/api', 'MODEL_DIR': 'src/models',
                     'VOICES_DIR': 'src/voices/v1_0', 'WEB_PLAYER_PATH': '{root}/web'},
        note='Text-to-speech with an OpenAI-compatible /v1/audio/speech endpoint.'),
}


def config_path():
    base = Path(os.getenv('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / 'inference-panel/services.json'


def _text(value, field):
    if not isinstance(value, str) or '\x00' in value or '\n' in value:
        raise ValueError(f'{field} must be a single-line string')
    return value


def _argv(value, field):
    if not isinstance(value, list) or not value:
        raise ValueError(f'{field} must be a non-empty list of strings')
    return [_text(part, field) for part in value]


def validate(key, spec, reserved=()):
    """Check one merged service definition and return it unchanged."""
    if not ID.fullmatch(key) or key in reserved:
        raise ValueError(f'Invalid service ID {key!r}')
    unknown = set(spec) - FIELDS
    if unknown:
        raise ValueError(f'{key}: unknown field {sorted(unknown)[0]}')
    if spec.get('kind') not in KINDS:
        raise ValueError(f'{key}: kind must be one of {", ".join(KINDS)}')
    _text(spec.get('name', ''), f'{key}.name')
    for field in ('source', 'env', 'note', 'web_path', 'version_file', 'node', 'min_host_version'):
        if field in spec:
            _text(spec[field], f'{key}.{field}')
    if 'repo' in spec and not _text(spec['repo'], f'{key}.repo').startswith('https://'):
        raise ValueError(f'{key}: repo must be an https:// URL')
    if spec.get('host'):
        if not spec.get('node') and not spec.get('weights'):
            raise ValueError(f'{key}: an add-on needs node or weights')
        if 'launch' in spec:
            raise ValueError(f'{key}: an add-on runs inside its host and has no launch')
    else:
        port = spec.get('port')
        if not isinstance(port, str) or not port.isdecimal() or not 1024 <= int(port) <= 65535:
            raise ValueError(f'{key}: port must be a string between 1024 and 65535')
        launch = _argv(spec.get('launch'), f'{key}.launch')
        if '{port}' not in launch:
            raise ValueError(f'{key}: launch must pass {{port}}')
        if any(part in ('0.0.0.0', '::', '[::]') for part in launch):
            raise ValueError(f'{key}: services bind to loopback only')
        if not spec.get('source'):
            raise ValueError(f'{key}: source directory required')
    for step in spec.get('setup', []):
        _argv(step, f'{key}.setup')
    for field in ('marker', 'tools', 'models'):
        if field in spec:
            _argv(spec[field], f'{key}.{field}')
    for pair in spec.get('weights', []):
        url, dest = _argv(pair, f'{key}.weights')
        if not url.startswith('https://') or Path(dest).is_absolute() or '..' in Path(dest).parts:
            raise ValueError(f'{key}: weights need an https URL and a relative destination')
    env = spec.get('environment', {})
    if not isinstance(env, dict) or not all(re.fullmatch(r'[A-Z_][A-Z0-9_]*', k) for k in env):
        raise ValueError(f'{key}: environment must map NAMES to strings')
    for name, value in env.items():
        _text(value, f'{key}.environment.{name}')
    if 'vram' in spec and not isinstance(spec['vram'], (int, float)):
        raise ValueError(f'{key}: vram must be a number of GiB')
    if not isinstance(spec.get('upgrade', False), bool):
        raise ValueError(f'{key}: upgrade must be true or false')
    return spec


def services(reserved=()):
    """Built-in presets merged with the user's file; user fields win."""
    merged = {key: dict(spec) for key, spec in PRESETS.items()}
    path = config_path()
    if path.is_file():
        try:
            user = json.loads(path.read_text())
        except ValueError as exc:
            raise ValueError(f'Invalid {path.name}: {exc}') from exc
        if not isinstance(user, dict):
            raise ValueError(f'{path.name} must map service IDs to objects')
        for key, spec in user.items():
            if spec is None:
                merged.pop(key, None)  # "id": null hides a preset
                continue
            if not isinstance(spec, dict):
                raise ValueError(f'{path.name}: {key} must be an object')
            merged[key] = merged.get(key, {}) | spec
    for key, spec in merged.items():
        validate(key, spec, reserved)
        host = spec.get('host')
        if host and (host not in merged or merged[host].get('host')):
            raise ValueError(f'{key}: host {host!r} is not a service')
    return merged


def root(spec):
    path = Path(os.getenv(spec.get('env', '')) or spec['source']).expanduser()
    return path.absolute() if path.is_absolute() else preferences.find(path)


def python(folder):
    for name in ('venv', '.venv'):
        candidate = folder / name / 'bin/python'
        if candidate.is_file():
            return candidate
    return folder / '.venv/bin/python'


def expand(text, spec, port=None):
    folder = root(spec)
    interpreter = python(folder)
    values = dict(root=str(folder), python=str(interpreter), bin=str(interpreter.parent),
                  port=str(port or spec.get('port', '')), host='127.0.0.1')
    return PLACEHOLDER.sub(lambda m: values[m[1]], text)


def argv(spec, port):
    return [expand(part, spec, port) for part in spec['launch']]


def environment(spec):
    return {name: expand(value, spec) for name, value in spec.get('environment', {}).items()}


def markers(spec):
    return [Path(expand(part, spec)) for part in spec.get('marker', spec.get('launch', [])[:1])]


def installed(spec):
    return bool(markers(spec)) and all(path.is_file() for path in markers(spec))


def version(spec):
    if not spec.get('version_file'):
        return ()
    try:
        text = (root(spec) / spec['version_file']).read_text()
    except OSError:
        return ()
    match = re.search(r"""__version__\s*=\s*["'](\d+)\.(\d+)\.(\d+)""", text)
    return tuple(map(int, match.groups())) if match else ()


def parse_version(text):
    return tuple(int(part) for part in text.split('.'))


def addon_paths(spec, host):
    base = root(host)
    paths = [base / 'custom_nodes' / spec['node'] / '__init__.py'] if spec.get('node') else []
    return paths + [base / dest for _, dest in spec.get('weights', [])]


def addon_installed(spec, host):
    return all(path.is_file() for path in addon_paths(spec, host))


def addon_blocker(spec, host):
    """Why the add-on cannot be installed yet, or an empty string."""
    if not installed(host):
        return f'Set up {host.get("name")} first.'
    need = spec.get('min_host_version')
    if need and version(host) < parse_version(need):
        return f'Requires {host.get("name")} {need} or newer. Upgrade first.'
    missing = [tool for tool in spec.get('tools', []) if not shutil.which(tool)]
    if missing:
        return f'Install {", ".join(missing)} first.'
    return ''


def setup(spec, action, registry):
    """Shell command for install, upgrade (services) or install (add-ons)."""
    steps = []
    if spec.get('host'):
        if action != 'install':
            raise ValueError('Add-ons only support install')
        host = registry[spec['host']]
        blocker = addon_blocker(spec, host)
        if blocker:
            raise ValueError(blocker)
        base, interpreter = root(host), python(root(host))
        if spec.get('node'):
            node = base / 'custom_nodes' / spec['node']
            if not node.exists():
                steps.append(['git', 'clone', spec['repo'], node])
            steps.append(['uv', 'pip', 'install', '--python', interpreter, '-r', node / 'requirements.txt'])
        for url, dest in spec.get('weights', []):
            target = base / dest
            if not target.exists():
                steps.extend([['mkdir', '-p', target.parent],
                              ['curl', '-fL', '-C', '-', '-o', f'{target}.part', url],
                              ['mv', '-n', f'{target}.part', target]])
    elif action in ('install', 'upgrade'):
        folder = root(spec)
        if action == 'upgrade':
            if not spec.get('upgrade') or not (folder / '.git').exists():
                raise ValueError('Update this installation manually')
            steps.append(['git', '-C', folder, 'pull', '--ff-only'])
        elif not folder.exists():
            if not spec.get('repo'):
                raise ValueError(f'Install {spec.get("name")} into {folder} manually')
            steps.append(['git', 'clone', spec['repo'], folder])
        interpreter = python(folder)
        if not interpreter.exists():
            steps.append(['uv', 'venv', '--python', spec.get('python', '3.12'), interpreter.parent.parent])
        steps.extend([expand(part, spec) for part in step] for step in spec.get('setup', []))
    else:
        raise ValueError('Unknown setup action')
    if not steps:
        raise ValueError('Already installed')
    return ['bash', '-c', ' && '.join(shlex.join(map(str, step)) for step in steps)]


def public(key, spec):
    """Fields the panel displays. Commands stay on this side."""
    fields = ('name', 'kind', 'host', 'note', 'vram', 'port', 'web_path', 'models')
    return dict({field: spec[field] for field in fields if field in spec}, id=key,
                upgrade=bool(spec.get('upgrade')))
