#!/usr/bin/env python3
"""Headless API. Bind to loopback behind a TLS proxy or supply a certificate and key."""
import hmac
import json
import os
import re
import sqlite3
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import client_routes
import gpus
import monitor
from network_api import ApiError, ident

BUSY = threading.Lock()
READ = {'status', 'activity', 'usage', 'hardware', 'models', 'clients', 'capabilities'}


def service_info(key, spec):
    if 'backend' in spec:
        import inference
        backend = spec['backend']
        if backend not in inference.NAMES and backend not in inference.registry():
            raise ValueError('Unknown backend')
        state = inference.status(backend)
        running = state['owned']
        actions = ['stop', 'restart'] if running else ['start'] if state['state'] in ('Stopped', 'Failed') else []
        current = inference.profile(backend).get('model') if backend in inference.NAMES else ''
        return dict(id=key, state=state['state'], actions=actions, unit=inference.unit(backend),
                    model=next((name for name, path in spec.get('models', {}).items() if path == current), ''),
                    models=list(spec.get('models', {})) if actions else [])
    if 's6' in spec:
        path = Path(spec['s6'])
        if not path.is_absolute() or not path.is_dir():
            raise ValueError('Missing s6 service directory')
        status = subprocess.check_output(['s6-svstat', '-o', 'up', str(path)], text=True, timeout=4).strip()
        if status not in ('true', 'false'):
            raise ValueError('Unknown s6 status')
        running = status == 'true'
        return dict(id=key, unit=str(path), state='active' if running else 'inactive', models=[],
                    actions=['stop', 'restart'] if running else ['start'])
    unit = ident(spec['unit'])
    if not unit.endswith('.service'):
        raise ValueError('Expected a user service')
    result = subprocess.run(['systemctl', '--user', 'is-active', unit], capture_output=True, text=True, timeout=4)
    state = result.stdout.strip() or 'Unknown'
    return dict(id=key, state=state, unit=unit, actions=['stop', 'restart'] if state == 'active'
                else ['start'] if state in ('inactive', 'failed') else [], models=[])


def service_action(policy, sid, op, data):
    spec = policy['services'][ident(sid)]
    info = service_info(sid, spec)
    if op == 'logs':
        if not spec.get('logs') or ('s6' in spec and not spec.get('log_file')):
            raise PermissionError()
        if spec.get('log_file'):
            path = Path(spec['log_file'])
            if path.is_symlink() or not path.is_file() or not path.is_absolute():
                raise ValueError('Invalid log path')
            with path.open('rb') as stream:
                stream.seek(max(0, os.fstat(stream.fileno()).st_size-64000))
                lines = '\n'.join(stream.read(64000).decode(errors='replace').splitlines()[-100:])
        else:
            lines = subprocess.check_output(['journalctl', '--user', '-u', info['unit'], '--no-pager',
                                             '-n', '100', '-o', 'short-iso'], timeout=5, text=True)
        sensitive = re.compile(r'(?i)token|api.?key|authorization|secret|bearer|password|prompt|cookie|://\S+@|sk-')
        return dict(logs='\n'.join('[redacted]' if sensitive.search(line) else line[:500]
                                   for line in lines.splitlines())[-32000:])
    action = data['action']
    changes = {}
    if action == 'switch' and 'backend' in spec:
        changes['model'] = spec['models'][data['model']]
        action = 'restart' if 'restart' in info['actions'] else 'start'
    if action not in info['actions']:
        raise ValueError('Operation unavailable')
    if 'backend' in spec:
        import inference
        inference.control(spec['backend'], action, changes)
    elif 's6' in spec:
        flag = {'start':'-u', 'stop':'-d', 'restart':'-r'}[action]
        subprocess.run(['s6-svc', flag, info['unit']], check=True, timeout=5, capture_output=True)
    else:
        subprocess.run(['systemctl', '--user', action, info['unit']], check=True, timeout=90,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dict(note='Submitted. Check service readiness.')


def snapshot(policy, scopes, section='status'):
    full = section == 'status'
    result = {}
    if full or section in ('usage', 'activity'):
        info = monitor.snapshot()
        fields = ('app','state','updated','started','since','detail','project','model','tools','hint')
        result.update(sessions=[{k:r[k] for k in fields if k in r} for r in info['sessions']],
                      usage=[dict(app=u['app'],windows=u['windows'],stale=u['stale']) for u in info['usage']])
        if policy.get('observer'):
            from hermes_observer import activity
            try:
                result['hermesUsage'], sessions = activity(Path(policy['observer']))
                result['sessions'].extend(sessions)
            except (sqlite3.Error, OSError, ValueError):
                result['observerError'] = 'Hermes observer unavailable'
    if full or section == 'hardware':
        result['hardware'] = gpus.detect()[0] if policy.get('hardware') else []
    if full or section == 'clients':
        result['clients'] = client_routes.clients(policy)
        if 'configure' not in scopes:
            for row in result['clients']:
                row.update(providers=[], rollback='')
    if full or section == 'models':
        result['services'] = []
        for key, spec in policy.get('services', {}).items():
            try:
                row = service_info(ident(key), spec)
                del row['unit']
                row['logs'] = bool(spec.get('logs') and 'logs' in scopes and
                                   ('s6' not in spec or spec.get('log_file')))
            except (OSError, ValueError, subprocess.SubprocessError, KeyError):
                row = dict(id=key, state='Unavailable', actions=[], models=[])
            row['manage'] = 'manage' in scopes
            if not row['manage']:
                row['actions'] = []
            row['kind'] = spec.get('kind', 'chat')
            row['provider'] = spec.get('provider', '')
            result['services'].append(row)
        result['models'] = [dict(id=name, service=s['id']) for s in result['services'] for name in s['models']]
    return result


def dispatch(policy, scopes, method, path, data):
    parts = path.split('/')
    if parts[:2] != ['', 'v1'] or 'read' not in scopes:
        raise PermissionError()
    if len(parts) == 3 and method == 'GET' and parts[2] in READ:
        if parts[2] == 'capabilities':
            return dict(version=1, permissions=sorted(scopes), endpoints=sorted(READ))
        return snapshot(policy, scopes, parts[2])
    if len(parts) != 5:
        raise KeyError()
    category, key, op = parts[2:]
    if category == 'services' and op == 'logs' and method == 'GET' and 'logs' in scopes:
        return service_action(policy, key, op, data)
    if method != 'POST':
        raise PermissionError()
    if not BUSY.acquire(blocking=False):
        raise BlockingIOError()
    try:
        if category == 'services' and op == 'actions' and 'manage' in scopes:
            return service_action(policy, key, op, data)
        if category == 'clients' and 'configure' in scopes and op in ('models','test','preview','apply','rollback'):
            try:
                return client_routes.call(policy, key, op, data)
            except ApiError as exc:
                # Never return the upstream body or confuse provider auth with companion auth.
                raise ConnectionError('Provider rejected the client') from exc
        raise PermissionError()
    finally:
        BUSY.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_api(self):
        self.connection.settimeout(10)
        code, reply = 200, {}
        try:
            auth = self.headers.get('Authorization', '')
            scopes = next((v for k,v in self.server.tokens.items() if hmac.compare_digest(auth, 'Bearer '+k)), None)
            if scopes is None:
                code = 401
            else:
                length = int(self.headers.get('Content-Length', '0'))
                if length < 0 or length > 8192 or self.headers.get('Transfer-Encoding'):
                    raise ValueError()
                data = json.loads(self.rfile.read(length)) if length else {}
                if not isinstance(data, dict):
                    raise ValueError()
                reply = dispatch(self.server.policy, scopes, self.command, self.path, data)
        except PermissionError:
            code = 403
        except KeyError:
            code = 404
        except BlockingIOError:
            code = 409
        except ConnectionError:
            code = 502
        except (ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
            code = 422
        body = json.dumps(reply).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = handle_api


def serve(policy):
    host = policy.get('bind', '127.0.0.1')
    tokens = {os.environ[k]: set(v) for k,v in policy['tokens'].items()}
    if not tokens or min(map(len, tokens)) < 32 or len(tokens) != len(policy['tokens']):
        raise ValueError('Use unique tokens of at least 32 characters')
    if host != '127.0.0.1' and not policy.get('cert'):
        raise ValueError('A TLS certificate is required outside loopback')
    with ThreadingHTTPServer((host, policy.get('port', 9741)), Handler) as server:
        server.tokens, server.policy = tokens, policy
        if policy.get('cert'):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(policy['cert'], policy['key'])
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
        server.serve_forever()


if __name__ == '__main__':
    serve(json.loads(Path(sys.argv[1]).read_text()))
