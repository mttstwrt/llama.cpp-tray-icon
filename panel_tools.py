"""Installed application registry and read-only backend update checks."""
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import packages

# Registry IDs stay stable when a display name or executable changes. Only
# these local commands can be launched, never a command supplied by the UI.
APPS = {
    'codex': ('Codex', 'Terminal', ('codex',), ('codex', 'openai-codex')),
    'claude': ('Claude Desktop', 'Desktop', ('claude-desktop',), ('com.anthropic.Claude', 'claude-desktop')),
    'claude-code': ('Claude Code', 'Terminal', ('claude',), ('claude-code', 'claude-desktop')),
    'antigravity-desktop': ('Antigravity', 'Desktop', ('antigravity',), ('antigravity',)),
    'antigravity': ('Antigravity CLI', 'Terminal', ('agy',), ('antigravity',)),
    'opencode': ('OpenCode', 'Terminal', ('opencode',), ('opencode',)),
    'chatgpt': ('ChatGPT', 'Desktop', ('chatgpt',), ('chatgpt',)),
    't3': ('T3 Code', 'Desktop', ('t3code', 't3code-nightly', 't3-code'),
           ('com.t3tools.T3Code', 't3code', 't3code-nightly')),
}
# Logos for apps that install no desktop entry or theme icon, by icon name.
LOGOS = Path(__file__).resolve().parent / 'panel/icons'


def resolve_app(key):
    name, mode, commands, icons = APPS[key]
    for command in commands:
        path = shutil.which(command)
        if path:
            # Icon names are hints for the panel's desktop-entry lookup; the
            # logo is its fallback, an absolute path so a copied panel finds it.
            app = dict(id=key, name=name, mode=mode, icons=list(icons))
            logo = next((LOGOS / f'{icon}.svg' for icon in icons if (LOGOS / f'{icon}.svg').is_file()), None)
            if logo:
                app['logo'] = str(logo)
            return app, path
    return None


def apps():
    return [result[0] for key in APPS if (result := resolve_app(key))]


def launch_app(key, terminal):
    result = resolve_app(key) if key in APPS else None
    if not result:
        raise ValueError('App unavailable. Refresh the installed apps.')
    app, path = result
    if app['mode'] == 'Terminal':
        terminal([path])
    else:
        subprocess.Popen([path], cwd=Path.home(), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 'Opening ' + app['name']


def output(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=5).stdout.strip()


def installed_version(key, binary):
    """Identify only installations that match the panel's update commands."""
    if key == 'llama':
        # A Git commit (AUR -git package or source build) or a Homebrew version.
        version = packages.identify(binary)['version']
        if version:
            return version
    elif key == 'strata':
        root = Path(binary).parents[2]
        git = ('git', '-C', str(root))
        if (output(*git, 'remote', 'get-url', 'origin').removesuffix('.git') ==
                'https://github.com/Niko1221/Strata' and
                output(*git, 'rev-parse', '--abbrev-ref', '@{upstream}') == 'origin/main'):
            return output(*git, 'rev-parse', 'HEAD')
    else:
        from importlib.metadata import distributions
        root = Path(binary).resolve().parent.parent
        if (root / 'uv-receipt.toml').is_file() and root.name == 'muse-inference':
            paths = list(root.glob('lib/python*/site-packages'))
            for dist in distributions(name='muse-inference', path=paths):
                return dist.version
    raise ValueError('Unrecognized installation')


def remote_json(url):
    from urllib.request import urlopen
    with urlopen(url, timeout=10) as response:
        return json.load(response)


def compare(key, version):
    if key == 'llama' and not re.fullmatch(r'[0-9a-f]{7,40}', version):
        formula = remote_json(f'https://formulae.brew.sh/api/formula/{packages.FORMULA}.json')
        latest = formula['versions']['stable'] + (f"_{formula['revision']}" if formula.get('revision') else '')
        available = version != latest
        return dict(available=available, message=f'Update to {latest}' if available else 'Up to date')
    if key == 'muse':
        from packaging.version import Version
        latest = remote_json('https://pypi.org/pypi/muse-inference/json')['info']['version']
        available = Version(latest) > Version(version)
        message = f'Update to {latest}' if available else 'Up to date'
    else:
        repo, branch = ('ggml-org/llama.cpp', 'master') if key == 'llama' else ('Niko1221/Strata', 'main')
        # Later pages omit the (potentially large) list of changed files.
        data = remote_json(f'https://api.github.com/repos/{repo}/compare/{version}...{branch}?per_page=1&page=2')
        available = data['status'] == 'ahead'
        if available:
            count = data['ahead_by']
            message = f'{count} new commit' + ('s' if count != 1 else '')
        elif data['status'] == 'identical':
            message = 'Up to date'
        else:
            message = 'Local history differs'
    return dict(available=available, message=message)


def updates(binaries, cache, force=False):
    from concurrent.futures import ThreadPoolExecutor
    now = time.time()
    try:
        old = json.loads(cache.read_text())
        if not isinstance(old, dict):
            old = {}
    except (OSError, ValueError):
        old = {}

    def check(key):
        try:
            version = installed_version(key, binaries[key])
        except (ValueError, OSError, subprocess.SubprocessError):
            return dict(available=False, message='Check installation manually')
        previous = old.get(key)
        if (not force and isinstance(previous, dict) and previous.get('version') == version
                and isinstance(previous.get('checked'), (float, int))
                and 0 <= now - previous['checked'] < 12 * 3600):
            return previous
        try:
            result = compare(key, version)
        except ImportError:
            result = dict(available=False, message='Install python-packaging to check')
        except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
            result = dict(available=False, message='Check failed · retry')
        return dict(result, version=version, checked=now)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(zip(binaries, pool.map(check, binaries)))
    if old != results:
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache.parent, mode='w', delete=False) as out:
            json.dump(results, out)
        os.replace(out.name, cache)
    return results
