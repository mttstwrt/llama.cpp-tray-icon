"""Shared HTTP boundary. Never follow redirects, forward desktop credentials or use ambient proxies."""
import http.client
import json
import os
import re
import ssl
from urllib.parse import urlsplit


class ApiError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__({401: 'Unauthorized', 403: 'Forbidden', 404: 'Unsupported endpoint',
                          409: 'Companion busy. Retry when ready', 422: 'Check client reachability, service state and configuration',
                          502: 'Client provider request failed. Check its address and credentials.',
                          429: 'Rate limited'}.get(status, f'HTTP {status}'))


def address(value):
    value = value.strip().rstrip('/')
    parts = urlsplit(value)
    if (not parts.hostname or parts.username is not None or parts.query or parts.fragment
            or re.search(r'[\s\\\x00-\x1f{}]', value) or '..' in parts.path.split('/')
            or parts.scheme != 'https' and not (parts.scheme == 'http' and
                                                parts.hostname in ('127.0.0.1', '::1', 'localhost'))):
        raise ValueError('Use an HTTPS URL without credentials, query or fragment')
    if parts.port == 0:
        raise ValueError('Invalid port')
    return value


def request(base, path, token='', payload=None, timeout=4, ca=None):
    u = urlsplit(address(base))
    if u.scheme == 'https':
        conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout,
                                          context=ssl.create_default_context(cafile=ca or None))
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers['Content-Type'] = 'application/json'
    try:
        conn.request('GET' if body is None else 'POST', u.path + path, body, headers)
        response = conn.getresponse()
        if not 200 <= response.status < 300:
            raise ApiError(response.status)
        raw = response.read(2097153)
        if len(raw) > 2097152:
            raise ValueError('Response too large')
        return json.loads(raw)
    except ssl.SSLError:
        raise ValueError('TLS verification or handshake failed') from None
    except (OSError, http.client.HTTPException):
        raise ValueError('Offline or timed out') from None
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('Invalid API response') from None
    finally:
        conn.close()


def ident(value):
    if not isinstance(value, str) or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}', value):
        raise ValueError('Use a short identifier with letters, digits, dots, underscores or dashes')
    return value


def model_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[\w./:@+-]{1,256}', value):
        raise ValueError('Unsupported model identifier')
    return value


def api_models(data):
    rows = data.get('data', data.get('models')) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError('Missing model list')
    result = []
    for row in rows:
        try:
            mid = model_id(row.get('id') or row.get('model'))
        except (ValueError, AttributeError):
            continue
        status = row.get('status', {})
        state = status.get('value') if isinstance(status, dict) else status
        if state in ('downloading', 'incomplete'):
            continue
        limit = row.get('limit') or {}
        context = row.get('context_length') or (limit.get('context') if isinstance(limit, dict) else None)
        result.append(dict(id=mid, state=state if state in ('loaded', 'unloaded', 'loading', 'sleeping',
                           'unloading', 'failed') else '', context=context if type(context) is int else None))
    return result


def provider_token(provider):
    key = provider.get('key_env')
    if not key:
        return ''
    if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*', key) or not os.getenv(key):
        raise ValueError('Missing client provider credential')
    return os.environ[key]
