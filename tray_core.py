#!/usr/bin/env python3
"""
Shared tray machinery: dependency bootstrap, icons, the status polling loop,
menu scaffolding, configuration and the CLI. The backend modules
(backend_llama, backend_strata) supply what is specific to each server, by
providing at module level:

    LABEL            the menu/tooltip name ("llama.cpp router", "Strata")
    ICON_NAME        the pystray icon id
    poll()           one full state read, returning a tray_core.Status
    menu_items()     an iterator of pystray menu items
    start_server()   bring the server up if it is not running
    stop_server()    bring it down (drain, unload, signal)
    restart_server() stop_server() then start_server()
    stop_server_cli()  stop_server() plus a line for the shell

Usage (through tray.py, or the llama_tray.py shim):
    ./tray.py                     tray for a server you started yourself
    ./tray.py --backend strata    force a backend (llama | strata)
    ./tray.py --start             start the server first if it is not running
    ./tray.py --no-start          skip tray.conf's start-server default
    ./tray.py --status            print one poll as JSON and exit (no display)
    ./tray.py --stop-server       stop the server and exit

The first run creates a virtualenv beside this script, installs pystray,
pillow and requests into it and re-execs, so a fresh clone needs nothing but
python3. On Linux the tray backend also wants a few system packages that pip
cannot supply - see README.md.

States:
    offline    - the server itself is unreachable (not started / crashed)
    starting   - a start was requested and the server is not answering yet
    unloaded   - server running, no model loaded
    loading    - server running, a model is loading or downloading
    installing - (strata) a model download/preparation is running
    loaded     - server running, a model is loaded, nothing generating
    running    - server running, a loaded model is actively processing

Configuration lives in tray.conf beside this script (written by setup.py).
"""

# Standard library only above ensure_deps(): the third-party imports below it
# are what the bootstrap exists to make importable.
import functools
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEP_MODULES = ("pystray", "PIL", "requests")
FALLBACK_REQUIREMENTS = ("pystray", "pillow", "requests")
BOOTSTRAP_FLAG = "LLAMA_TRAY_BOOTSTRAPPED"
CONF_PATH = HERE / "tray.conf"


def _venv_python(venv):
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python3")


def _venv_dir():
    """Reuse whichever virtualenv is already here - `venv/` is what earlier
    versions of this script used - and otherwise create `.venv/`."""
    for name in ("venv", ".venv"):
        if _venv_python(HERE / name).exists():
            return HERE / name
    return HERE / ".venv"


def _missing_here():
    """Which dependencies this interpreter cannot import.

    find_spec rather than a real import: importing pystray opens a connection
    to the display, which would make --status unusable on a headless box."""
    missing = []
    for module in DEP_MODULES:
        try:
            if importlib.util.find_spec(module) is None:
                missing.append(module)
        except (ImportError, ValueError):
            missing.append(module)
    return missing


def _missing_in(python):
    """The same question, asked of another interpreter."""
    probe = (
        "import importlib.util as u;"
        f"print(' '.join(m for m in {DEP_MODULES!r} if u.find_spec(m) is None))"
    )
    done = subprocess.run([str(python), "-c", probe], capture_output=True, text=True)
    return done.stdout.split() if done.returncode == 0 else list(DEP_MODULES)


def ensure_deps(entry=None):
    """Make the third-party imports below work, then return.

    If they already do - a system-wide install, or the virtualenv we have
    already re-exec'd into - this does nothing at all. Otherwise it creates a
    virtualenv beside this script, installs into it and re-execs the entry
    point (tray.py by default) with the same arguments. The environment flag
    makes that happen at most once, so a failed install reports itself instead
    of looping. Callers must call this before importing any module that
    imports requests or PIL."""
    if not _missing_here():
        return
    if os.environ.get(BOOTSTRAP_FLAG):
        sys.exit(
            "tray: still cannot import "
            + ", ".join(_missing_here())
            + f" after setting up {_venv_dir()} - see README.md"
        )

    venv = _venv_dir()
    python = _venv_python(venv)
    if not python.exists():
        print(f"tray: creating virtualenv in {venv}", file=sys.stderr)
        # --system-site-packages so pystray can reach the system PyGObject and
        # GTK typelibs it needs for the appindicator backend; pip cannot
        # supply those.
        subprocess.run(
            [sys.executable, "-m", "venv", "--system-site-packages", str(venv)],
            check=True,
        )

    if _missing_in(python):
        requirements = HERE / "requirements.txt"
        spec = (["-r", str(requirements)] if requirements.exists()
                else list(FALLBACK_REQUIREMENTS))
        print(f"tray: installing dependencies into {venv}", file=sys.stderr)
        subprocess.run([str(python), "-m", "pip", "install", "--quiet", *spec], check=True)

    os.environ[BOOTSTRAP_FLAG] = "1"
    # Re-exec the entry point that imported this module (tray.py, or the
    # llama_tray.py shim's target), not tray_core.py itself - running the
    # core as a script would just import it and exit.
    argv0 = Path(sys.argv[0]).resolve() if sys.argv and sys.argv[0] else None
    script = entry or argv0 or Path(__file__).resolve()
    os.execv(str(python), [str(python), str(script), *sys.argv[1:]])


# The bootstrap must run before the third-party imports below, at import time:
# every entry point (tray.py) imports this module first, and the re-exec above
# restarts that entry point with the virtualenv's python.
ensure_deps()

import requests                          # noqa: E402  (after the bootstrap)
from PIL import Image, ImageDraw         # noqa: E402

# pystray is imported later still, in run_tray(): it connects to the display at
# import time, so importing it here would make --status unusable headless
# (over ssh, from a systemd unit, and so on).
Menu = MenuItem = None

# Both servers bind loopback by default; the tray always talks to them over
# loopback. The port falls back to the environment the servers themselves read,
# so one setting covers both: LLAMA_ARG_PORT for the router, STRATA_PORT for
# Strata. TRAY_PORT / TRAY_HOST override everything.
HOST = os.environ.get("TRAY_HOST") or os.environ.get("LLAMA_TRAY_HOST") or "127.0.0.1"
PORT = int(os.environ.get("TRAY_PORT")
           or os.environ.get("LLAMA_TRAY_PORT")
           or os.environ.get("LLAMA_ARG_PORT")
           or os.environ.get("STRATA_PORT")
           or 8080)
BASE_URL = f"http://{HOST}:{PORT}"

POLL_SECONDS = 2.0
HTTP_TIMEOUT = 1.5          # per request - it is loopback, this is generous
ACTION_TIMEOUT = 10.0       # load/unload return as soon as the work is queued
STOP_GRACE_SECONDS = 10.0   # SIGTERM -> SIGKILL window when stopping the server
START_TIMEOUT_SECONDS = 120.0  # how long a start may still count as `starting`

STATE_COLORS = {
    "offline":    (178, 34, 34),    # dark red   - server unreachable
    "starting":   (240, 90, 60),    # bright red - tray is bringing the server up
    "unloaded":   (140, 140, 140),  # gray       - server up, nothing loaded
    "loading":    (55, 130, 235),   # blue       - loading / downloading
    "installing": (150, 90, 220),   # violet     - (strata) model install running
    "loaded":     (60, 180, 75),    # green      - model resident, idle
    "running":    (230, 160, 20),   # amber      - actively generating
}


def make_dot(color, size=64, scale=4):
    """A dot with a translucent dark rim, so it stays legible on light and
    dark panels alike. Drawn oversized and downsampled because PIL's ellipse
    is not antialiased."""
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pad = 6 * scale
    ImageDraw.Draw(img).ellipse(
        (pad, pad, big - pad, big - pad),
        fill=color + (255,),
        outline=(0, 0, 0, 90),
        width=2 * scale,
    )
    return img.resize((size, size), Image.LANCZOS)


ICONS = {state: make_dot(color) for state, color in STATE_COLORS.items()}


@dataclass(frozen=True)
class Status:
    """An immutable snapshot of what the server is doing. The poll thread
    publishes a new one; menu callbacks on the GTK thread read whichever is
    current. Rebinding a name is atomic, so no lock is needed as long as this
    stays immutable.

    menu_key covers everything the MENU shows (state, resident models, an
    install's progress, ...); the poll publishes a new key whenever any of it
    changes, and the menu is rebuilt then. `detail` feeds only the tooltip and
    the menu's second line, so it may change every poll without rebuilding."""
    state: str = "offline"
    models: tuple = ()   # ((model_id, label, status_value), ...)
    active: str = ""     # label(s) of the resident model(s)
    detail: str = ""     # secondary line for the menu
    menu_key: str = ""

    @property
    def online(self):
        # `starting` counts as not up: the server is not answering yet, so
        # menus keep offering the start controls rather than ones for a
        # server that is not there.
        return self.state not in ("offline", "starting")


STATUS = Status()
BACKEND = None           # the backend module, set by run_tray()

# Set from the moment a server start is requested (menu click, --start, or
# serving a model) until the server answers: the poll shows `starting` in
# place of `offline`, so the tray does not sit on the same red for "never
# started" and "coming up". Cleared by the poll the first time the server
# answers, by a start that raises, or by START_TIMEOUT_SECONDS.
STARTING = threading.Event()
_start_deadline = 0.0


def begin_start():
    """Mark a server start as under way."""
    global _start_deadline
    STARTING.set()
    _start_deadline = time.monotonic() + START_TIMEOUT_SECONDS


def end_start():
    """Mark the start as over - the server answered, or the start gave up."""
    STARTING.clear()


def starting(func):
    """Decorator for a function that brings the server up: `starting` shows
    from the call until the poll sees the server answer, and a start that
    raises drops the flag again so the icon returns to `offline` instead of
    pretending a start is still under way."""
    @functools.wraps(func)
    def run(*args, **kwargs):
        begin_start()
        try:
            return func(*args, **kwargs)
        except BaseException:
            end_start()
            raise
    return run


def _shown_status(status):
    """The status to display. While a start is under way but the server is
    not answering yet, `offline` becomes `starting` - the icon, tooltip and
    menu all follow, since this is what the poll thread publishes."""
    if not STARTING.is_set():
        return status
    if status.state == "offline":
        if time.monotonic() < _start_deadline:
            return replace(status, state="starting",
                           detail="waiting for the server ...",
                           menu_key=f"starting|{status.menu_key}")
        end_start()                     # the start gave up or hung
    else:
        end_start()                     # the server answered: the start worked
    return status

_wake = threading.Event()      # poll now instead of waiting out the interval
_stopping = threading.Event()

# Never let http_proxy/HTTPS_PROXY from the environment sit between the tray
# and a loopback server, and reuse the connection across polls.
_session = requests.Session()
_session.trust_env = False


def _get(path, **params):
    resp = _session.get(BASE_URL + path, params=params or None, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def _post(path, payload, timeout=ACTION_TIMEOUT):
    resp = _session.post(BASE_URL + path, json=payload, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def pids_matching(predicate):
    """PIDs of our own processes whose first argv words match `predicate`.

    Matched on argv rather than with a `pkill -f`-style full-command-line
    pattern: that also catches any shell, editor or grep merely mentioning the
    string, and stop would then signal those. Restricted to our own uid, so a
    stray match elsewhere on a multi-user box cannot be signalled either."""
    uid = os.getuid()
    pids = []
    if Path("/proc/self/cmdline").exists():
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != uid:
                    continue
                with open(f"/proc/{entry.name}/cmdline", "rb") as handle:
                    raw = handle.read().split(b"\0")[:2]
            except OSError:
                continue                     # exited between scandir and open
            if predicate([part.decode("utf-8", "replace") for part in raw]):
                pids.append(int(entry.name))
        return pids
    try:                                     # macOS, and anything else POSIX without /proc
        done = subprocess.run(["ps", "-Ao", "pid=,uid=,args="],
                              capture_output=True, text=True)
    except OSError:
        return []
    for line in done.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[1] == str(uid) and predicate(fields[2].split()[:2]):
            pids.append(int(fields[0]))
    return pids


def terminate_scan(server_pids, grace=STOP_GRACE_SECONDS):
    """SIGTERM first (so the server can unload its models and reap children),
    SIGKILL only whatever is still alive after the grace window. `server_pids`
    is re-scanned every round, so processes the server spawns are caught too."""
    def signal_all(sig):
        for pid in server_pids():
            try:
                os.kill(pid, sig)
            except OSError:
                pass

    signal_all(signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and server_pids():
        time.sleep(0.25)
    signal_all(getattr(signal, "SIGKILL", signal.SIGTERM))


def wait_port_free(seconds):
    """True once nothing answers on the tray's port anymore; False if it is
    still claimed after `seconds`. A server mid-unload keeps its listen socket
    until it is gone, so a start right behind a stop can still meet it."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            with socket.create_connection((HOST, PORT), timeout=1.0):
                pass                     # something answered: still claimed
        except OSError:
            return True                  # refused: free
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def open_webui():
    webbrowser.open(BASE_URL)


def action(func, *args):
    """Wrap a command as a menu callback. Menu callbacks run on the GTK main
    thread, so the work goes to a worker to keep the menu responsive, and the
    poll thread is woken to pick up the result."""
    def run():
        try:
            func(*args)
        except Exception as exc:                     # never kill the menu
            print(f"tray: {func.__name__} failed: {exc}", file=sys.stderr)
        finally:
            _wake.set()

    def callback(icon, item):
        threading.Thread(target=run, daemon=True).start()

    return callback


def quit_tray(icon, item):
    _stopping.set()
    _wake.set()
    icon.stop()


def apply_status(icon, status):
    global STATUS
    previous, STATUS = STATUS, status

    if status.state != previous.state:
        icon.icon = ICONS[status.state]

    title = f"{BACKEND.LABEL} - {status.state}"
    if status.active:
        title += f" ({status.active})"
    icon.title = title

    # The appindicator backend cannot build the menu on demand, so a menu that
    # reflects live state has to be rebuilt whenever that state changes. The
    # backend publishes a menu_key covering everything the menu shows; a change
    # in `detail` alone (a tok/s figure, say) must not rebuild it.
    if status.menu_key != previous.menu_key:
        icon.update_menu()


def poll_loop(icon):
    """pystray's setup callback: runs in its own thread once the icon exists.
    A custom setup has to make the icon visible itself."""
    icon.visible = True
    while not _stopping.is_set():
        try:
            apply_status(icon, _shown_status(BACKEND.poll()))
        except Exception as exc:     # a dead poll thread means a frozen icon
            print(f"tray: poll failed: {exc}", file=sys.stderr)
        _wake.wait(POLL_SECONDS)
        _wake.clear()


def print_status(backend):
    """`--status`: one poll as JSON, no display needed."""
    status = backend.poll()
    print(json.dumps({
        "state": status.state,
        "active": status.active,
        "detail": status.detail,
        "models": [
            {"id": model_id, "label": label, "status": value}
            for model_id, label, value in status.models
        ],
    }, indent=2))


def run_tray(backend):
    global Menu, MenuItem, BACKEND
    import pystray
    from pystray import Menu, MenuItem

    BACKEND = backend
    # A --start whose server has not answered yet: do not flash `offline`
    # before the first poll replaces it.
    initial = "starting" if STARTING.is_set() else "offline"
    icon = pystray.Icon(
        backend.ICON_NAME,
        ICONS[initial],
        f"{backend.LABEL} - {initial}",
        menu=Menu(backend.menu_items),
    )
    icon.run(setup=poll_loop)


def load_conf():
    """tray.conf beside this script (written by setup.py): {"backend": ...,
    "start_server": ...}. Absent or broken reads as no configuration."""
    try:
        conf = json.loads(CONF_PATH.read_text(encoding="utf-8"))
        return conf if isinstance(conf, dict) else {}
    except (OSError, ValueError):
        return {}


def main(backend, autostart_server=False, usage=None):
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        print((usage or __doc__).strip())
    elif "--status" in args:
        print_status(backend)
    elif "--stop-server" in args:
        backend.stop_server_cli()
    else:
        if "--start" in args or (autostart_server and "--no-start" not in args):
            backend.start_server()
        run_tray(backend)


