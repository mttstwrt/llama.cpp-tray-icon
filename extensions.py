"""Read-only inventory of the MCP servers and skills each agent app can use.

Only user-level configuration is read. Server arguments, environment values,
headers and URL paths never leave this module: a server is described by its
transport, its program or host, and a digest used to tell setups apart."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tomllib
from urllib.parse import urlsplit


def home():
    return Path.home()


def xdg():
    return Path(os.getenv('XDG_CONFIG_HOME') or home()/'.config')


def claude_dir():
    return Path(os.getenv('CLAUDE_CONFIG_DIR') or home()/'.claude')


def codex_dir():
    return Path(os.getenv('CODEX_HOME') or home()/'.codex')


def opencode_dir():
    return Path(os.getenv('OPENCODE_CONFIG_DIR') or xdg()/'opencode')


def claude_state():
    # Claude Code keeps user-scope MCP servers in .claude.json beside its config folder.
    return claude_dir()/'.claude.json' if os.getenv('CLAUDE_CONFIG_DIR') else home()/'.claude.json'


def load_json(path):
    try:
        text = path.read_text()
    except FileNotFoundError:
        return {}
    if not text.strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError('expected a JSON object')
    return data


def servers(table):
    return {k: v for k, v in table.items() if isinstance(k, str) and isinstance(v, dict)} \
        if isinstance(table, dict) else {}


def claude_mcp():
    found = [(name, spec, 'User') for name, spec in servers(load_json(claude_state()).get('mcpServers')).items()]
    settings = load_json(claude_dir()/'settings.json')
    enabled = {k for k, v in (settings.get('enabledPlugins') or {}).items() if v is True}
    installed = load_json(claude_dir()/'plugins/installed_plugins.json').get('plugins') or {}
    for plugin_id in sorted(enabled):
        for install in installed.get(plugin_id) or []:
            root = Path(str((install or {}).get('installPath', '')))
            try:
                data = load_json(root/'.mcp.json') if root.is_absolute() else {}
            except ValueError:
                continue
            table = data.get('mcpServers', data)
            found += [(name, spec, 'Plugin ' + plugin_id.split('@')[0]) for name, spec in servers(table).items()]
            break
    return found


def codex_mcp():
    path = codex_dir()/'config.toml'
    try:
        data = tomllib.loads(path.read_text())
    except FileNotFoundError:
        return []
    except tomllib.TOMLDecodeError as exc:
        raise ValueError('invalid TOML') from exc
    return [(name, spec, 'User') for name, spec in servers(data.get('mcp_servers')).items()]


def opencode_mcp():
    path = opencode_dir()/'opencode.json'
    if not path.exists() and (opencode_dir()/'opencode.jsonc').exists():
        raise ValueError('opencode.jsonc is not read; comments are not supported here')
    mcp = load_json(path).get('mcp') or {}
    table = mcp.get('servers') if isinstance(mcp.get('servers'), dict) else mcp
    return [(name, spec, 'User') for name, spec in servers(table).items()]


def agy_mcp():
    data = load_json(home()/'.gemini/config/mcp_config.json')
    return [(name, spec, 'User') for name, spec in servers(data.get('mcpServers')).items()]


def desktop_mcp():
    data = load_json(xdg()/'Claude/claude_desktop_config.json')
    return [(name, spec, 'User') for name, spec in servers(data.get('mcpServers')).items()]


# (panel app ID, name, executables, MCP reader, MCP files, skill folders in the order the app reads them)
APPS = (
    ('claude-code', 'Claude Code', ('claude',), claude_mcp,
     lambda: [claude_state(), claude_dir()/'settings.json'], lambda: [claude_dir()/'skills']),
    ('codex', 'Codex', ('codex',), codex_mcp,
     lambda: [codex_dir()/'config.toml'], lambda: [home()/'.agents/skills', codex_dir()/'skills']),
    ('opencode', 'OpenCode', ('opencode',), opencode_mcp,
     lambda: [opencode_dir()/'opencode.json'],
     lambda: [opencode_dir()/'skills', opencode_dir()/'skill', home()/'.claude/skills', home()/'.agents/skills']),
    ('antigravity', 'Antigravity CLI', ('agy',), agy_mcp,
     lambda: [home()/'.gemini/config/mcp_config.json'],
     lambda: [home()/'.gemini/config/skills', home()/'.gemini/antigravity-cli/skills', home()/'.gemini/skills']),
    ('claude', 'Claude Desktop', ('claude-desktop',), desktop_mcp,
     lambda: [xdg()/'Claude/claude_desktop_config.json'], lambda: []),
)


def display(path):
    try:
        return '~/' + str(Path(path).relative_to(home()))
    except ValueError:
        return str(path)


def describe(spec):
    """(transport, short target, digest). The target is a program and package or a host only."""
    url = next((spec[k] for k in ('url', 'serverUrl', 'httpUrl') if isinstance(spec.get(k), str)), '')
    command, args = spec.get('command'), spec.get('args') or []
    if isinstance(command, list):
        command, args = (command[0] if command else ''), command[1:]
    command = command if isinstance(command, str) else ''
    args = [a for a in args if isinstance(a, str)] if isinstance(args, list) else []
    digest = hashlib.sha256(json.dumps([url, command, args]).encode()).hexdigest()[:12]
    if url:
        kind = 'sse' if spec.get('type') == 'sse' else 'http'
        return kind, urlsplit(url).hostname or 'remote', digest
    package = next((a for a in args if not a.startswith('-')), '')
    if '/' in package and not package.startswith('@'):
        package = Path(package).name
    # Show what looks like a package or file name, never something that could be a token.
    if (len(package) > 50 or not re.fullmatch(r'@?[\w.-]+(/[\w.-]+)?(@[\w.^~-]+)?', package)
            or (len(package) >= 20 and not re.search(r'[-./@]', package))):
        package = ''
    return 'stdio', ' '.join(filter(None, [Path(command).name, package])) or 'local program', digest


def enabled(spec):
    return spec.get('enabled', True) is not False and spec.get('disabled') is not True


def front_matter(path):
    """name and description from a SKILL.md front matter, single or folded lines."""
    fields, key = {}, None
    try:
        lines = path.read_text(errors='replace').splitlines()
    except OSError:
        return fields
    if not lines or lines[0].strip() != '---':
        return fields
    for line in lines[1:80]:
        if line.strip() == '---':
            break
        match = re.match(r'([A-Za-z_-]+):\s*(.*)$', line)
        if match:
            key, value = match.group(1).lower(), match.group(2).strip()
            fields[key] = '' if value in ('>', '|', '>-', '|-') else value.strip('"\'')
        elif key and line.startswith((' ', '\t')):
            fields[key] = (fields[key] + ' ' + line.strip()).strip()
    return fields


def skills(roots):
    found = {}
    for root in roots:
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            manifest = child/'SKILL.md'
            if child.name.startswith('.') or not manifest.is_file():
                continue
            meta = front_matter(manifest)
            name = re.sub(r'[^\w.:-]', '', meta.get('name') or child.name)[:80] or child.name
            if name in found:
                continue  # The first folder an app reads wins.
            found[name] = dict(root=display(root), linked=child.is_symlink(),
                               digest=hashlib.sha256(manifest.read_bytes()).hexdigest()[:12],
                               description=meta.get('description', '')[:200])
    return found


def variants(entries):
    """Number each distinct setup in the order apps are listed; 0 when all match."""
    digests = list(dict.fromkeys(e['digest'] for e in entries.values()))
    for entry in entries.values():
        index = digests.index(entry.pop('digest'))
        entry['variant'] = index + 1 if len(digests) > 1 else 0
    return len(digests)


def inventory():
    apps, mcp, skill_rows = [], {}, {}
    for key, name, executables, reader, files, roots in APPS:
        paths = files()
        installed = any(shutil.which(e) for e in executables)
        if not installed and not any(p.exists() for p in paths):
            continue
        app = dict(id=key, name=name, installed=installed, error='', skills=bool(roots()),
                   sources=[dict(path=str(p), label=display(p), exists=p.exists()) for p in paths + roots()])
        try:
            for server, spec, origin in reader():
                transport, target, digest = describe(spec)
                entry = dict(transport=transport, target=target, enabled=enabled(spec), origin=origin,
                             digest=digest)
                mcp.setdefault(server, {}).setdefault(key, entry)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            app['error'] = f'MCP configuration unreadable: {exc}'
        for skill, entry in skills(roots()).items():
            row = skill_rows.setdefault(skill, dict(description=entry.pop('description'), apps={}))
            row['apps'][key] = entry
        apps.append(app)
    mcp_rows = []
    for server in sorted(mcp, key=str.lower):
        entries = mcp[server]
        mcp_rows.append(dict(name=server, apps=entries, variants=variants(entries)))
    skill_list = []
    for skill in sorted(skill_rows, key=str.lower):
        row = skill_rows[skill]
        skill_list.append(dict(name=skill, description=row['description'], apps=row['apps'],
                               variants=variants(row['apps'])))
    return dict(apps=apps, mcp=mcp_rows, skills=skill_list)
