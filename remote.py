"""Desktop registry and one-shot network operations used by QuickShell."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import client_routes
import preferences
from network_api import ApiError, address, api_models, ident, model_id, request

REGISTRY = preferences.CONFIG.with_name('servers.json')
KINDS = ('hermes', 'inference', 'router', 'companion')


def secret(key, action='lookup', value=''):
    args = ['secret-tool', action]
    if action == 'store':
        args += ['--label=AI Control Panel · ' + key]
    result = subprocess.run(args + ['application', 'inference-panel', 'server', key], input=value,
                            capture_output=True, text=True, timeout=12)
    if result.returncode:
        raise ValueError('Check the desktop secret service and server key')
    return result.stdout.strip()


def servers():
    return preferences.read(REGISTRY, strict=True).get('servers', {})


def save(data, token=''):
    key = ident(data['id'])
    if key == 'local' or data['kind'] not in KINDS:
        raise ValueError('Invalid integration')
    url = address(data['url'])
    if url.endswith('/v1'):
        url = url[:-3]
    name = data['name'].strip()
    if not name or len(name) > 64 or name in ('This PC', 'All locations'):
        raise ValueError('Choose an environment name')
    row = dict(id=key, name=name, group=data.get('group', '').strip(), kind=data['kind'], url=url,
               web=address(data['web']) if data.get('web') else '', ca=data.get('ca','').strip(),
               manage=data.get('manage') is True, configure=data.get('configure') is True,
               key_env=data.get('key_env', '').strip(), private=bool(token))
    def change(cfg):
        db = cfg.setdefault('servers', {})
        existing = db.get(key)
        if existing and (existing['url'], existing['kind']) != (url, row['kind']):
            raise ValueError('Use a new ID for a different API or address')
        if token:
            secret(key, 'store', token)
        elif existing:
            row['private'] = existing['private']
        if not row['private'] and row['kind'] in ('companion','hermes'):
            raise ValueError('A bearer token is required')
        db[key] = row
        return cfg
    preferences.write(change, REGISTRY)
    return dict(note='Saved ' + key)


def remove(key):
    def change(cfg):
        row = cfg['servers'].pop(key)
        if row['private']:
            secret(key, 'clear')
        return cfg
    preferences.write(change, REGISTRY)
    return dict(note='Removed connection. Remote services are unchanged.')


def local_policy(db):
    clients = {}
    if shutil.which('opencode') or (REGISTRY.parent.parent/'opencode/opencode.json').exists():
        clients['opencode'] = dict(kind='opencode')
    root = Path(os.getenv('HERMES_HOME') or Path.home()/'.hermes')
    for path in [root, *sorted((root/'profiles').glob('*'))]:
        if (path/'config.yaml').is_file():
            name = 'default' if path == root else path.name
            clients['hermes-' + name] = dict(kind='hermes', home=str(path))
    return dict(clients=clients, providers={key:dict(url=s['url']+'/v1', key_env=s.get('key_env'), ca=s.get('ca'))
                for key,s in db.items() if s['kind'] in ('inference','router') and s.get('configure')})


def hermes(get):
    health = get('/health')
    if not isinstance(health, dict) or 'status' not in health:
        raise ValueError('No Hermes health status')
    def optional(path):
        try:
            return get(path)
        except ApiError as exc:
            if exc.status not in (404,405,501):
                raise
            return {}
    detailed = optional('/health/detailed')
    caps = optional('/v1/capabilities')
    state = detailed.get('status', health['status'])
    jobs = optional('/api/jobs')
    sessions = optional('/api/sessions?limit=20')
    if not detailed and not caps and not jobs and not sessions:
        raise ValueError('No supported Hermes API features')
    result = dict(state='Healthy' if state in ('ok','healthy','ready') and detailed else
                  'Live · readiness unknown' if state == 'ok' else 'Degraded',
                  features=list(caps.get('features', {})), jobs=[], sessions=[], recent=[])
    for j in (jobs if isinstance(jobs, list) else jobs.get('jobs', []))[:100]:
        result['jobs'].append(dict(name=str(j.get('name') or j.get('id') or 'Scheduled job')[:90],
                                   state=str(j.get('last_status') or 'Pending') if j.get('enabled', True) else 'Paused',
                                   next=str(j.get('next_run_at') or '')[:35]))
    for s in (sessions if isinstance(sessions, list) else sessions.get('data', sessions.get('sessions', [])))[:20]:
        state = {'running':'Working','working':'Working','completed':'Completed','failed':'Error',
                 'awaiting_approval':'Needs approval','awaiting_input':'Needs input'}.get(s.get('status'), 'Unknown')
        row = dict(app='Hermes', model=str(s.get('model') or '')[:128], state=state,
                   updated=s.get('updated_at') if type(s.get('updated_at')) in (int, float) else 0)
        result['recent'].append(dict(model=row['model'], state=state, source=str(s.get('source') or 'Session')[:40],
            input=s.get('input_tokens'), output=s.get('output_tokens'), cost=s.get('actual_cost_usd')))
        if state != 'Unknown' and row['updated'] > time.time()-3600:
            result['sessions'].append(row)
    return result


def contact(row, op, data):
    token = secret(row['id']) if row.get('private') else ''
    def get(path, payload=None, timeout=4):
        return request(row['url'], path, token, payload, timeout, row.get('ca'))
    if row['kind'] == 'hermes' and op == 'snapshot':
        return hermes(get)
    if row['kind'] in ('inference','router'):
        router = row['kind'] == 'router'
        models = api_models(get('/models' if router else '/v1/models'))
        if op == 'snapshot':
            return dict(state='Connected', models=models)
        if router and row['manage'] and op in ('load','unload'):
            mid = model_id(data['model'])
            expected = 'unloaded' if op == 'load' else 'loaded'
            if not any(m['id']==mid and m['state']==expected for m in models):
                raise ValueError('Model state changed. Refresh first.')
            if not get('/models/'+op, dict(model=mid), 90).get('success'):
                raise ValueError('Model operation failed')
            return dict(note='Submitted. Check model status.')
    if row['kind'] == 'companion':
        if op == 'snapshot':
            caps = get('/v1/capabilities')
            if caps.get('version') != 1:
                raise ValueError('Incompatible companion version')
            info = get('/v1/status', timeout=9)
            for service in info['services']:
                if not row['manage']:
                    service.update(actions=[], manage=False)
            if not row['configure']:
                for c in info['clients']:
                    c.update(providers=[], rollback='')
            return dict(info, state='Connected', permissions=caps['permissions'])
        if op == 'logs':
            return get('/v1/services/'+ident(data['service'])+'/logs')
        if op == 'actions' and row['manage']:
            return get('/v1/services/'+ident(data['service'])+'/actions', data, 125)
        if row['configure'] and op in ('models','test','preview','apply','rollback'):
            return get('/v1/clients/'+ident(data['client'])+'/'+op, data, 40)
    raise ValueError('Operation unavailable or permission disabled')


def run(op, key, data):
    if op == 'save':
        return save(data, sys.stdin.readline().strip())
    if op == 'remove':
        return remove(ident(key))
    db = servers()
    if op == 'list':
        return dict(rows=list(db.values()), clients=client_routes.clients(local_policy(db)))
    if key == 'local':
        policy = local_policy(db)
        if op == 'cli':
            import inference
            client = policy['clients'][ident(data['client'])]
            inference.terminal(['env', 'HERMES_HOME='+client['home'], 'hermes','chat'])
            return dict(note='Opening Hermes')
        return client_routes.call(policy, data['client'], op, data)
    return contact(db[ident(key)], op, data)


if __name__ == '__main__':
    op, key, raw = (sys.argv[1:] + ['','{}'])[:3]
    signal.alarm(24 if op == 'snapshot' else 150)
    try:
        print(json.dumps(run(op, key, json.loads(raw)), allow_nan=False))
    except (KeyError, AttributeError, TypeError, IndexError, subprocess.SubprocessError, OSError):
        print(json.dumps(dict(error='Check the connection, credential service and API format')))
    except ValueError as exc:
        print(json.dumps(dict(error=str(exc)[:180])))
