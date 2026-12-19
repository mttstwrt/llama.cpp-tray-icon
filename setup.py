#!/usr/bin/env python3
"""
Set this tray up: choose the backend, register autostart, and decide whether
the tray starts its server by default.

It writes tray.conf beside this script ({"backend", "start_server"}) and
registers - or removes - an autostart entry. Re-runnable: it shows the
current choices and asks what to change; Enter keeps each one.

Choices:
    backend     unified | llama | strata    all backends or one server
    autostart   xdg | systemd | none    how the tray starts at login
    start       yes | no                tray.py starts the server if it is
                                        not running (otherwise tray-only)

Autostart notes:
    xdg      ~/.config/autostart/llama-tray.desktop - what most desktops
             (Hyprland, GNOME, KDE, XFCE) honour; the default. This is also
             what the old setup used, so re-running it here replaces the
             entry that used to run llama-start.sh.
    systemd  ~/.config/systemd/user/llama-tray.service, enabled for
             graphical-session.target. Caveat: many sessions never pull in
             that target, so the tray may not start at login; xdg is the
             safer choice unless you wire the target yourself.
    none     removes both entries.

Non-interactive (no prompts):
    ./setup.py --backend strata --autostart xdg --start yes

Standard library only - no virtualenv, no dependencies.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONF = HERE / "tray.conf"
TRAY = HERE / "tray.py"
DESKTOP = Path.home() / ".config" / "autostart" / "llama-tray.desktop"
UNIT = Path.home() / ".config" / "systemd" / "user" / "llama-tray.service"

BACKENDS = ("unified", "llama", "strata")
AUTOSTARTS = ("xdg", "systemd", "none")

TITLES = {
    "unified": ("Local inference", "QuickShell controls for local inference"),
    "llama": ("llama.cpp Router Tray",
              "System tray icon and local llama.cpp router (loopback, port 8080)"),
    "strata": ("Strata Tray",
               "System tray icon and local Strata server (loopback, port 8080)"),
}


def load_conf():
    try:
        conf = json.loads(CONF.read_text(encoding="utf-8"))
        return conf if isinstance(conf, dict) else {}
    except (OSError, ValueError):
        return {}


def current_autostart():
    """What is registered right now, so the prompt can offer to keep it."""
    if DESKTOP.exists():
        return "xdg"
    if UNIT.exists():
        return "systemd"
    return "none"


def ask(question, options, current):
    """One prompt; Enter keeps `current`. Returns the choice."""
    hint = "/".join(f"{o} ({current})" if o == current else o for o in options)
    while True:
        answer = input(f"{question} [{hint}]: ").strip().lower()
        if not answer:
            return current
        if answer in options:
            return answer
        print(f"  please pick one of: {', '.join(options)}")


def write_conf(backend, start_server):
    CONF.write_text(json.dumps({"backend": backend, "start_server": start_server},
                               indent=2) + "\n", encoding="utf-8")
    print(f"wrote {CONF}")


def exec_line(backend, start_server):
    parts = [str(TRAY), "--backend", backend]
    if start_server:
        parts.append("--start")
    return " ".join(parts)


def write_desktop(backend, start_server):
    name, comment = TITLES[backend]
    DESKTOP.parent.mkdir(parents=True, exist_ok=True)
    DESKTOP.write_text(
        "[Desktop Entry]\n"
        f"Name={name}\n"
        f"Comment={comment}\n"
        "Type=Application\n"
        f"Exec={exec_line(backend, start_server)}\n"
        "Categories=Utility\n"
        "X-GNOME-Autostart-enabled=true\n",
        encoding="utf-8",
    )
    print(f"wrote {DESKTOP}")


def write_unit(backend, start_server):
    name, comment = TITLES[backend]
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(
        "[Unit]\n"
        f"Description={comment}\n"
        "PartOf=graphical-session.target\n"
        "After=graphical-session.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart={exec_line(backend, start_server)}\n"
        "Restart=on-failure\n"
        "RestartSec=3\n"
        "\n"
        "[Install]\n"
        "WantedBy=graphical-session.target\n",
        encoding="utf-8",
    )
    print(f"wrote {UNIT}")
    print("note: this unit waits for graphical-session.target, which not every")
    print("      session reaches - if the tray does not appear at login, use")
    print("      the xdg autostart instead (re-run setup.py).")
    run(["systemctl", "--user", "daemon-reload"])
    run(["systemctl", "--user", "enable", UNIT.name])


def remove_desktop():
    if DESKTOP.exists():
        DESKTOP.unlink()
        print(f"removed {DESKTOP}")


def remove_unit():
    if UNIT.exists():
        run(["systemctl", "--user", "disable", UNIT.name])
        UNIT.unlink()
        print(f"removed {UNIT}")


def run(cmd):
    try:
        done = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as exc:
        print(f"  {cmd[0]} could not run: {exc}")
        return
    if done.returncode != 0:
        note = (done.stderr or done.stdout).strip().splitlines()
        print(f"  {' '.join(cmd)} failed: {note[-1] if note else done.returncode}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--backend", choices=BACKENDS)
    ap.add_argument("--autostart", choices=AUTOSTARTS)
    ap.add_argument("--start", choices=("yes", "no"))
    args = ap.parse_args()

    conf = load_conf()
    interactive = sys.stdin.isatty() and not (args.backend and args.autostart and args.start)
    if interactive:
        print(f"current: backend={conf.get('backend', 'llama')}, "
              f"autostart={current_autostart()}, "
              f"start_server={conf.get('start_server')}")
        backend = args.backend or ask("Backend", BACKENDS, conf.get("backend", "unified"))
        autostart = args.autostart or ask("Autostart", AUTOSTARTS, current_autostart())
        # With nothing recorded yet, llama keeps the old behaviour: the
        # autostart entry used to run llama-start.sh, which started the router.
        recorded = conf.get("start_server")
        current = recorded if recorded is not None else (backend == "llama")
        prompt = "Start the last saved panel profile" if backend == "unified" else "Start the server by default"
        start = args.start or ask(prompt, ("yes", "no"),
                                  "yes" if current else "no")
        start_server = start == "yes"
    else:
        missing = [f"--{n}" for n in ("backend", "autostart", "start")
                   if getattr(args, n) is None]
        if missing:
            sys.exit(f"setup.py needs {', '.join(missing)} when not run from a terminal")
        backend, autostart = args.backend, args.autostart
        start_server = args.start == "yes"

    TRAY.chmod(TRAY.stat().st_mode | 0o111)
    write_conf(backend, start_server)

    if autostart == "xdg":
        remove_unit()
        write_desktop(backend, start_server)
    elif autostart == "systemd":
        remove_desktop()
        write_unit(backend, start_server)
    else:
        remove_desktop()
        remove_unit()

    print(f"\ndone: {backend} backend, autostart={autostart}, "
          f"start_server={'yes' if start_server else 'no'}")
    print("start it now with:  ./tray.py" + (" --start" if start_server else ""))


if __name__ == "__main__":
    main()
