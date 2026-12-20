#!/usr/bin/env python3
"""Choices about this PC: the AI home, the model download folder, the terminal,
the GPU the panel measures and how llama.cpp is installed.

Each comes from, in order: its environment variable, the Settings page (the
"preferences" object in settings.json), then a default found on this PC. Every
panel action is a fresh process, so a saved change applies to the next one.

Changing the AI home moves nothing. Installs and downloads already in an
earlier home keep working: lookups try every home the panel has used.
"""
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
HOME = Path.home()
CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or HOME / '.config') / 'inference-panel/settings.json'
# Without a choice, the AI home is the folder that holds this checkout.
DEFAULT_HOME = HERE.parent
# Where Strata checkouts lived before the AI home existed.
LEGACY_STRATA = HOME / 'dev/Strata'
ENV = dict(home='INFERENCE_HOME', models='INFERENCE_MODELS', terminal='INFERENCE_TERMINAL',
           gpu='INFERENCE_GPU', installer='INFERENCE_INSTALLER')
FORMER_LIMIT = 8

# Keeps the window open after the command ends, for terminals started here
# without a hold option of their own: the exit status stays readable.
WAIT = ['sh', '-c', '"$@"; printf "\\nFinished with status %s. Press Enter to close." "$?"; read -r _', 'sh']
# id: (name, command prefix). Automatic tries $TERMINAL first, then this order.
TERMINALS = {
    'kitty': ('kitty', ['kitty', '--hold']),
    'foot': ('foot', ['foot', '--hold']),
    'alacritty': ('Alacritty', ['alacritty', '--hold', '-e']),
    'konsole': ('Konsole', ['konsole', '--hold', '-e']),
    'wezterm': ('WezTerm', ['wezterm', 'start', '--', *WAIT]),
    'ghostty': ('Ghostty', ['ghostty', '-e', *WAIT]),
    'gnome-terminal': ('GNOME Terminal', ['gnome-terminal', '--', *WAIT]),
    'xfce4-terminal': ('Xfce Terminal', ['xfce4-terminal', '-x', *WAIT]),
    'xdg-terminal-exec': ('Desktop default', ['xdg-terminal-exec', *WAIT]),
    'xterm': ('xterm', ['xterm', '-e', *WAIT]),
}


# ---- reading -----------------------------------------------------------------

def read(path=None, strict=False):
    """The whole settings file, or {} when it is missing. Unreadable is {} too,
    unless strict: a write must not replace a file someone can still fix."""
    path = Path(path or CONFIG)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        if strict:
            raise ValueError(f'{path} is not valid JSON ({exc}). Fix or remove it.') from None
        return {}
    if not isinstance(data, dict):
        if strict:
            raise ValueError(f'{path} must hold a JSON object. Fix or remove it.')
        return {}
    return data


def stored():
    prefs = read().get('preferences')
    return prefs if isinstance(prefs, dict) else {}


def chosen(name, prefs=None):
    """(value, source) with source 'env', 'settings' or '' for the default."""
    if os.getenv(ENV[name]):
        return os.environ[ENV[name]], 'env'
    value = (stored() if prefs is None else prefs).get(name)
    return (value, 'settings') if isinstance(value, str) and value else ('', '')


def folder(text):
    return Path(text).expanduser().absolute()


def short(path):
    """~/AI rather than /home/me/AI."""
    home, path = str(HOME), str(path)
    return '~' + path[len(home):] if path == home or path.startswith(home + '/') else path


def ai_home():
    value, _ = chosen('home')
    return folder(value) if value else DEFAULT_HOME


def models_folder():
    value, _ = chosen('models')
    return folder(value) if value else ai_home() / 'models'


def homes():
    """The AI home first, then earlier ones that may still hold installs."""
    former = stored().get('former_homes')
    former = [folder(p) for p in former if isinstance(p, str)] if isinstance(former, list) else []
    return list(dict.fromkeys([ai_home(), *former, DEFAULT_HOME]))


def find(relative):
    """A path relative to the AI home: the first home that has it, else the current home."""
    return next((h / relative for h in homes() if (h / relative).exists()), ai_home() / relative).absolute()


def strata_source():
    if os.getenv('STRATA_SOURCE'):
        return folder(os.environ['STRATA_SOURCE'])
    candidates = [h / 'Strata' for h in homes()] + [LEGACY_STRATA]
    return next((p for p in candidates if (p / 'terminal').is_dir()), ai_home() / 'Strata').absolute()


# ---- terminals ---------------------------------------------------------------

def detected():
    """Installed terminal ids, $TERMINAL's first."""
    preferred = Path(os.getenv('TERMINAL', '')).name
    order = sorted(TERMINALS, key=lambda t: t != preferred)
    return [t for t in order if shutil.which(TERMINALS[t][1][0])]


def terminal_prefix(value=None):
    """The command prefix that opens a terminal. Raises ValueError if there is none."""
    if value is None:
        value, _ = chosen('terminal')
    if not value:
        found = detected()
        if not found:
            raise ValueError('No terminal found. Install one or choose a command on Settings.')
        return list(TERMINALS[found[0]][1])
    if value in TERMINALS:
        return list(TERMINALS[value][1])
    try:
        prefix = shlex.split(value)
    except ValueError as exc:
        raise ValueError(f'Terminal command: {exc}') from None
    if not prefix:
        raise ValueError('Enter a terminal command')
    if not shutil.which(prefix[0]):
        raise ValueError(f'{prefix[0]} is not installed or not on PATH')
    return prefix


# ---- the Settings page -------------------------------------------------------

def overview():
    import gpus
    import packages
    prefs = stored()
    found = detected()

    def field(name, value, default):
        """value is what applies now, stored what Settings holds, env the variable overriding it."""
        source = chosen(name, prefs)[1]
        return dict(value=str(value), stored=prefs.get(name) or '', default=str(default),
                    env=ENV[name] if source == 'env' else '')

    try:
        command = shlex.join(terminal_prefix())
    except ValueError as exc:
        command = ''
        problem = str(exc)
    else:
        problem = ''
    term = field('terminal', '', TERMINALS[found[0]][0] if found else 'none found')
    term.update(value=chosen('terminal', prefs)[0], command=command, problem=problem,
                choices=[dict(id=t, name=TERMINALS[t][0]) for t in found])
    cards, note = gpus.detect()
    value = chosen('gpu', prefs)[0]
    largest = gpus.pick(cards)
    gpu = field('gpu', value, gpus.label(largest) if largest else '')
    if value and not any(g['id'] == value for g in cards):
        note = ' '.join(filter(None, [note, 'The chosen GPU is not present, so the largest one is used.']))
    gpu.update(choices=[dict(id=g['id'], name=gpus.label(g)) for g in cards], note=note)
    installer = field('installer', chosen('installer', prefs)[0], '') | packages.overview(gpus.vendor(cards))
    return dict(home=field('home', ai_home(), DEFAULT_HOME),
                models=field('models', models_folder(), ai_home() / 'models'),
                terminal=term, gpu=gpu, installer=installer,
                former=[str(h) for h in homes()[1:] if h.is_dir()])


def check_folder(text, label):
    if not Path(text).expanduser().is_absolute():
        raise ValueError(f'{label}: use an absolute path, such as ~/AI')
    path = folder(text)
    if not path.is_dir():
        raise ValueError(f'{label}: {text} is not a folder. Create it first.')
    if path == HOME or path in HOME.parents:
        raise ValueError(f'{label}: choose a folder inside your home folder, not the home folder itself')
    return str(path)


def write(change, path=None):
    """Apply change(data) -> data to the settings file under its lock."""
    path = Path(path or CONFIG)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path.parent / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = change(read(path, strict=True))
        with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as out:
            json.dump(data, out, indent=2)
        os.replace(out.name, path)


def save(changes):
    """Store the Settings page's fields. Blank means the default."""
    if not isinstance(changes, dict) or set(changes) - set(ENV):
        raise ValueError('Unknown setting')
    clean = {}
    for name, value in changes.items():
        if not isinstance(value, str) or '\x00' in value or '\n' in value:
            raise ValueError('Invalid setting value')
        value = value.strip()
        if value and name in ('home', 'models'):
            value = check_folder(value, 'AI home' if name == 'home' else 'Model downloads')
        elif value and name == 'terminal':
            terminal_prefix(value)
        elif value and name == 'gpu':
            import gpus
            if not any(g['id'] == value for g in gpus.detect()[0]):
                raise ValueError('That GPU is not present. Refresh and choose again.')
        elif value:
            import packages
            if not packages.available().get(value):
                raise ValueError(f'{packages.METHODS.get(value, value)} is not available on this PC')
        clean[name] = value
    before = ai_home()

    def change(data):
        prefs = data.get('preferences') if isinstance(data.get('preferences'), dict) else {}
        prefs = prefs | clean
        if 'home' in clean and not os.getenv(ENV['home']):
            after = folder(clean['home']) if clean['home'] else DEFAULT_HOME
            if after != before:
                # Remember where earlier installs went, so they keep working.
                former = [p for p in prefs.get('former_homes', []) if isinstance(p, str) and folder(p) != after]
                prefs['former_homes'] = list(dict.fromkeys([str(before), *former]))[:FORMER_LIMIT]
        return data | {'preferences': {k: v for k, v in prefs.items() if v}}

    write(change)
    locked = [ENV[n] for n in clean if os.getenv(ENV[n])]
    return 'Saved' + (f' · {", ".join(locked)} still overrides it' if locked else ' · applies from the next action')


if __name__ == '__main__':
    # For shell scripts: ./preferences.py strata-source | ai-home | models
    lookups = {'strata-source': strata_source, 'ai-home': ai_home, 'models': models_folder}
    if len(sys.argv) != 2 or sys.argv[1] not in lookups:
        sys.exit('usage: preferences.py ' + ' | '.join(lookups))
    print(lookups[sys.argv[1]]())
