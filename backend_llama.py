#!/usr/bin/env python3
"""
The llama.cpp router backend for tray.py (`./tray.py --backend llama`, or the
llama_tray.py shim).

Router API, verified against llama.cpp b10630 (`llama serve`):

  GET  /v1/models         -> {"data": [{"id": ..., "aliases": [...],
                               "status": {"value": "unloaded"|"loading"|"loaded"|...}}]}
      In router mode this lists EVERY model the router knows about, not just
      the resident ones, so a non-empty `data` says nothing about whether
      anything is loaded - only `status.value` does.

  GET  /slots?model=<id>  -> [{..., "is_processing": bool}, ...]
      The `model` query parameter is REQUIRED in router mode (without it:
      400 "model name is missing from the request"), and asking about a model
      that is not resident makes the router AUTOLOAD it - which can kick off a
      multi-gigabyte download. Only ever query models already reported loaded.

  POST /models/load       {"model": "<exact id>"} -> {"success": true}, async
  POST /models/unload     {"model": "<exact id>"}
      The id must match /v1/models exactly; an unknown one comes back as a
      404 "File Not Found".

  GET  /props             -> {"role": "router", "max_instances": N, ...}
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

import requests

import tray_core as core

LABEL = "llama.cpp router"
ICON_NAME = "llama-router"

# Arguments for "Start server" and --start. Edit to taste: --models-max 1 keeps
# a single model resident at a time.
SERVE_ARGS = ["--models-max", "1"]
MCP_CONFIG = Path.home() / ".config" / "llama" / "mcp-config.json"

# Applied only where the environment is silent, so a tray started by
# llama-start.sh uses that script's bind settings rather than contradicting
# them.
SERVER_ENV_DEFAULTS = {"LLAMA_ARG_HOST": "127.0.0.1", "LLAMA_ARG_PORT": str(core.PORT)}
SERVER_LOG = Path(
    os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state"))
) / "llama" / "serve.log"

LOADED = "loaded"
BUSY_VALUES = ("loading", "downloading")


def is_processing(model_id):
    """Whether any slot of a resident model is mid-request.

    Only call this for a model already reported as loaded - see the /slots
    note in the module docstring."""
    try:
        slots = core._get("/slots", model=model_id)
    except (requests.RequestException, ValueError):
        return False
    if isinstance(slots, dict):              # some builds wrap the list
        slots = slots.get("slots") or []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        if "is_processing" in slot:
            if slot["is_processing"]:
                return True
        elif slot.get("state") not in (None, 0, "idle"):   # pre-is_processing builds
            return True
    return False


def display_label(model_id, aliases):
    """The preset alias when there is one, otherwise a trimmed id - the org
    prefix and the -GGUF marker only make the menu wide."""
    if aliases:
        return aliases[0]
    return model_id.rsplit("/", 1)[-1].replace("-GGUF", "").replace("_GGUF", "")


def _status(state, models, active, detail):
    """A Status whose menu_key covers everything the menu shows."""
    return core.Status(state, models, active, detail,
                       menu_key=f"{state}|{active}|{models!r}")


def poll():
    """One full state read: /v1/models, plus /slots for resident models only."""
    try:
        data = core._get("/v1/models").get("data") or []
    except (requests.RequestException, ValueError):
        return core.Status()

    models, resident, busy = [], [], []
    for entry in data:
        model_id = entry.get("id")
        if not model_id:
            continue
        label = display_label(model_id, entry.get("aliases") or [])
        # A plain (non-router) llama-server omits `status` entirely and only
        # ever lists the model it already has loaded.
        value = (entry.get("status") or {}).get("value", LOADED)
        models.append((model_id, label, value))
        if value == LOADED:
            resident.append((model_id, label))
        elif value in BUSY_VALUES:
            busy.append((label, value))

    models = tuple(models)
    if busy:
        labels = ", ".join(label for label, _ in busy)
        return _status("loading", models, labels, busy[0][1])
    if not resident:
        return _status("unloaded", models, "", "no model loaded")

    labels = ", ".join(label for _, label in resident)
    if any(is_processing(model_id) for model_id, _ in resident):
        return _status("running", models, labels, "generating")
    return _status("loaded", models, labels, "idle")


def server_command():
    """`llama serve` plus the MCP config only when there is one: the router
    exits with status 1 if --mcp-servers-config names a file that does not
    exist, which a fresh clone would hit on its very first run."""
    cmd = ["llama", "serve", *SERVE_ARGS]
    if MCP_CONFIG.exists():
        cmd += ["--mcp-servers-config", str(MCP_CONFIG)]
    return cmd


def _is_router(argv):
    return (len(argv) >= 2
            and os.path.basename(argv[0]) == "llama"
            and argv[1] == "serve")


def server_pids():
    """PIDs of the router and of the per-model instances it spawns - both run
    as `llama serve ...`."""
    return core.pids_matching(_is_router)


@core.starting
def start_server():
    if server_pids():
        # A previous stop may still be draining. Wait for it instead of
        # silently doing nothing.
        print("tray: waiting for the old server to exit before starting ...")
        deadline = time.monotonic() + 90.0
        while server_pids() and time.monotonic() < deadline:
            time.sleep(0.5)
        if server_pids():
            raise RuntimeError("the old server is still shutting down; "
                               "try starting again in a moment")
    try:
        core._get("/v1/models")           # something else already serves the port
        print("tray: a server is already serving the port - nothing to start")
        core.end_start()                  # nothing is coming up: drop `starting`
        return
    except (requests.RequestException, ValueError):
        pass
    cmd = server_command()
    if shutil.which(cmd[0]) is None:
        raise RuntimeError(f"`{cmd[0]}` is not on PATH - install llama.cpp first")
    SERVER_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(SERVER_LOG, "ab") as log:
        log.write(f"\n=== tray start {time.strftime('%F %T')} ===\n".encode())
        log.flush()
        # start_new_session so the router outlives the tray.
        subprocess.Popen(
            cmd,
            env={**SERVER_ENV_DEFAULTS, **os.environ},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )


def stop_server():
    """SIGTERM first, so the router unloads its models and reaps the per-model
    instances it spawned; SIGKILL only whatever is still alive after that.
    Waits for the port itself, so a start behind it does not meet a claimed one."""
    core.terminate_scan(server_pids)
    if not core.wait_port_free(90.0):
        raise RuntimeError(f"port {core.PORT} is still claimed after stopping - "
                           "another program may hold it")


def restart_server():
    stop_server()
    start_server()


def load_model(model_id):
    core._post("/models/load", {"model": model_id})


def unload_model(model_id):
    core._post("/models/unload", {"model": model_id})


def unload_all():
    for model_id, _, value in core.STATUS.models:
        if value == LOADED:
            unload_model(model_id)


def stop_server_cli():
    """`--stop-server`, so a launch script gets this exact process matching and
    the SIGTERM-then-SIGKILL sequence rather than its own pkill."""
    pids = server_pids()
    stop_server()
    print(f"stopped {len(pids)} llama serve process(es)")


def model_items():
    """Submenu of every model the router knows about. Clicking a resident one
    unloads it, clicking any other loads it."""
    status = core.STATUS
    if not status.models:
        yield core.MenuItem("(no models)", None, enabled=False)
        return
    for model_id, label, value in status.models:
        resident = value == LOADED
        text = label if value in (LOADED, "unloaded") else f"{label} ({value})"
        yield core.MenuItem(
            text,
            core.action(unload_model if resident else load_model, model_id),
            checked=lambda item, resident=resident: resident,
        )


def menu_items():
    status = core.STATUS
    yield core.MenuItem(f"{LABEL} - {status.state}", None, enabled=False)
    if status.detail:
        summary = f"{status.active} - {status.detail}" if status.active else status.detail
        yield core.MenuItem(f"   {summary}", None, enabled=False)

    if status.online:
        yield core.Menu.SEPARATOR
        yield core.MenuItem("Models", core.Menu(model_items))
        if status.state in (LOADED, "running"):
            yield core.MenuItem("Unload all models", core.action(unload_all))
        yield core.Menu.SEPARATOR
        yield core.MenuItem("Open Web UI", core.action(core.open_webui))
        yield core.Menu.SEPARATOR
        yield core.MenuItem("Restart server", core.action(restart_server))
        yield core.MenuItem("Stop server", core.action(stop_server))
    else:
        yield core.Menu.SEPARATOR
        if status.state == "starting":
            yield core.MenuItem("Starting server ...", None, enabled=False)
        else:
            yield core.MenuItem("Start server", core.action(start_server))

    yield core.Menu.SEPARATOR
    yield core.MenuItem("Quit tray (leaves the server running)", core.quit_tray)
