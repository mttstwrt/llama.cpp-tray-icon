"""Provider edits run on the client machine. Only local policy selects URLs, files and keys."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile

from network_api import address, api_models, ident, model_id, provider_token, request


def config_path(client):
    if client['kind'] == 'opencode':
        path = Path(client.get('path') or Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'opencode/opencode.json')
        if path.with_suffix('.jsonc').exists():
            raise ValueError('Configure JSONC manually')
    elif client['kind'] == 'hermes':
        path = Path(client['home'])/'config.yaml'
    else:
        raise ValueError('Unknown client')
    if not path.is_absolute() or path.is_symlink():
        raise ValueError('Use a regular file at an absolute path')
    return path


def read(client):
    path = config_path(client)
    raw = path.read_bytes() if path.exists() else None
    if raw is not None:
        raw.decode('utf-8')
    if client['kind'] == 'hermes':
        try:
            import yaml
        except ImportError:
            raise ValueError('Install PyYAML for Hermes configuration') from None
        try:
            cfg = yaml.safe_load(raw) if raw else {}
        except yaml.YAMLError:
            raise ValueError('Invalid Hermes YAML') from None
    else:
        cfg = json.loads(raw) if raw else {}
        if not isinstance(cfg, dict) or 'provider' in cfg:
            raise ValueError('Expected OpenCode v2 JSON')
    if not isinstance(cfg, dict):
        raise ValueError('Invalid client configuration')
    return raw, cfg


def current(client):
    _, cfg = read(client)
    value = cfg.get('model', '')
    if isinstance(value, dict):
        return str(value.get('provider', '')).removeprefix('custom:') + '/' + str(value.get('default', ''))
    return str(value)


def encode(client, cfg, key, provider, model, context):
    url = address(provider['url'])
    env = provider.get('key_env')
    name = 'panel-' + key
    providers = cfg.setdefault('providers', {})
    entry = providers.setdefault(name, {})
    if client['kind'] == 'opencode':
        package = '@opencode/ai/providers/openai-compatible'
        settings = {'baseURL': url}
        if env:
            settings['apiKey'] = '{env:' + env + '}'
        if entry and (entry.get('package') != package or entry.get('settings') != settings):
            raise ValueError('OpenCode provider name conflict')
        entry.update(name=name, package=package, settings=settings)
        item = entry.setdefault('models', {}).setdefault(model, {'name': model})
        if context:
            item.setdefault('limit', {})['context'] = context
        cfg['model'] = name + '/' + model
        return json.dumps(cfg, indent=2).encode()
    import yaml
    if not env:
        raise ValueError('Hermes needs an explicit key_env on the client')
    if entry and (entry.get('api') != url or entry.get('key_env') != env):
        raise ValueError('Hermes provider name conflict')
    entry.update(api=url, key_env=env, default_model=model)
    if isinstance(cfg.get('model'), str):
        cfg['model'] = {}
    main = cfg.setdefault('model', {})
    if main.get('api_key'):
        raise ValueError('Move the existing inline key to a named provider first')
    main.pop('base_url', None)
    main.update(provider='custom:' + name, default=model)
    return yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True).encode()


def atomic(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def digest(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else 'absent'


def files(client):
    path = config_path(client)
    return path, path.with_name(path.name + '.panel-backup')


def rollback_revision(path, backup):
    if not backup.is_file() or backup.is_symlink() or not path.is_file():
        return ''
    current_revision = digest(path.read_bytes())
    try:
        if json.loads(backup.read_text()).get('after') == current_revision:
            return current_revision
    except (ValueError, AttributeError, OSError):
        pass
    return ''


def edit(client, op, payload, provider=None, key='', model='', context=None):
    path, backup = files(client)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_name(path.name + '.panel-lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw, cfg = read(client)
        if op == 'rollback':
            if backup.is_symlink():
                raise ValueError('Invalid configuration backup')
            previous = json.loads(backup.read_text())
            if digest(raw) != previous['after'] or payload.get('revision') != previous['after']:
                raise ValueError('Configuration changed since apply')
            if previous['original'] is None:
                path.unlink()
            else:
                atomic(path, previous['original'].encode())
            backup.unlink()
            return dict(note='Restored previous configuration. Reload the client.')
        new = encode(client, cfg, key, provider, model, context)
        revision = digest((digest(raw) + digest(new)).encode())
        if op == 'preview':
            return dict(revision=revision, note=f'{current(client) or "Default"} → panel-{key}/{model}\n'
                        + address(provider['url']) + '\nClient can reach this model. Save as default and reload the client.'
                        + (' YAML comments and formatting will be removed.' if client['kind'] == 'hermes' else ''))
        if op != 'apply' or revision != payload.get('revision'):
            raise ValueError('Configuration changed. Review again.')
        if raw == new:
            return dict(note='Already configured')
        atomic(backup, json.dumps(dict(original=raw.decode() if raw is not None else None, after=digest(new))).encode())
        if (path.read_bytes() if path.exists() else None) != raw:
            raise ValueError('Configuration changed. Review again.')
        atomic(path, new)
        if path.read_bytes() != new:
            raise ValueError('Could not verify saved configuration')
        return dict(note='Saved and verified. Reload the client to activate the default.')


def call(policy, cid, op, payload):
    client = policy['clients'][ident(cid)]
    if op == 'rollback':
        return edit(client, op, payload)
    key = ident(payload['provider'])
    if key not in client.get('providers', policy['providers']):
        raise ValueError('Provider unavailable to this client')
    provider = policy['providers'][key]
    url = address(provider['url'])
    token = provider_token(provider)
    ca = provider.get('ca')
    models = api_models(request(url, '/models', token, ca=ca))
    if op == 'models':
        return dict(models=models, url=url)
    model = model_id(payload['model'])
    selected = next((m for m in models if m['id'] == model), None)
    if not selected or selected['state'] in ('unloaded', 'loading', 'unloading', 'failed'):
        raise ValueError('Model unavailable. Load it first.')
    if op == 'test':
        if payload.get('inference') is True:
            response = request(url, '/chat/completions', token, dict(model=model, max_tokens=2,
                               messages=[dict(role='user', content='Reply OK')]), timeout=30, ca=ca)
            if not response.get('choices'):
                raise ValueError('No completion returned')
            return dict(note='Client received a completion')
        return dict(note='Client reached the provider and found the model')
    return edit(client, op, payload, provider, key, model, selected['context'])


def clients(policy):
    rows = []
    for key, client in policy.get('clients', {}).items():
        try:
            path, backup = files(client)
            rows.append(dict(id=ident(key), kind=client['kind'], model=current(client)[:320],
                             providers=list(client.get('providers', policy.get('providers', {}))),
                             rollback=rollback_revision(path, backup)))
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            rows.append(dict(id=key, kind=client['kind'], model='Check configuration', providers=[]))
    return rows
