#!/usr/bin/env python3
"""
Tray icon and controls for a locally running model server: the llama.cpp
router or Strata.

Usage:
    ./tray.py                     tray for a server you started yourself
    ./tray.py --backend unified   all servers via QuickShell
    ./tray.py --backend strata    force a single backend (llama | strata)
    ./tray.py --start             start the server first if it is not running
    ./tray.py --no-start          skip tray.conf's start-server default
    ./tray.py --status            print one poll as JSON and exit (no display)
    ./tray.py --stop-server       stop the server and exit

The backend comes from --backend, else from tray.conf (written by setup.py),
else llama. `llama_tray.py` is kept as a shim that runs this with
`--backend llama`, so existing launch scripts and autostart entries keep
working. See README.md for the system packages the tray needs, and the
backend modules for each server's API.
"""

import importlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import tray_core as core          # noqa: E402  (bootstraps the dependencies at import)

BACKENDS = {"unified": "inference", "llama": "backend_llama", "strata": "backend_strata"}


def pick_backend(argv):
    if "--backend" in argv:
        i = argv.index("--backend")
        name = argv[i + 1] if i + 1 < len(argv) else ""
        if name not in BACKENDS:
            sys.exit(f"tray: --backend needs one of: {', '.join(BACKENDS)}")
        return name
    name = core.load_conf().get("backend", "llama")
    if name not in BACKENDS:
        sys.exit(f"tray: tray.conf names an unknown backend {name!r} "
                 f"(one of: {', '.join(BACKENDS)})")
    return name


def main():
    argv = sys.argv[1:]
    backend = importlib.import_module(BACKENDS[pick_backend(argv)])
    if backend.__name__ == "inference" and not {"--help", "-h"}.intersection(argv):
        if "--status" in argv:
            print(json.dumps(backend.snapshot(), indent=2))
            return
        selected = backend.settings().get("selected")
        if "--stop-server" in argv:
            if selected not in backend.NAMES:
                sys.exit("Save a profile first")
            print(backend.control(selected, "stop", {}))
            return
        if "--start" in argv or ("--no-start" not in argv and core.load_conf().get("start_server")):
            try:
                if selected not in backend.NAMES:
                    raise ValueError("Save a profile first")
                if not backend.status(selected)["owned"]:
                    backend.control(selected, "start", {})
            except (OSError, ValueError) as exc:
                print(f"tray: {exc}", file=sys.stderr)
        backend.tray()
        return
    core.main(backend, autostart_server=bool(core.load_conf().get("start_server")),
              usage=__doc__)


if __name__ == "__main__":
    main()
