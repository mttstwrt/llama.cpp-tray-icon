#!/usr/bin/env python3
"""
The Strata backend for tray.py (`./tray.py --backend strata`).

Strata is monitored over the same loopback HTTP the tray already speaks:

  GET /v1/status    -> {"model", "loaded", "engine", "uptime_s",
                        "context": {"native": N}, ...}
  GET /v1/telemetry -> {"rates": {"answer_tok_s", "output_tokens_server_counter"},
                        "devices": [{"mem_used", "mem_total", ...}], "ram": {...},
                        "totals": {"requests"}, "work": {"active", "queued"}, ...}
  GET /status       -> {"busy", "queued", "phase", "prompt_tokens", ...}
  GET /v1/models    -> llama.cpp-compatible listing (status.value)
  POST /unload      -> {"status": "unloaded"}          (409 while busy)
  POST /v1/vram     {"reserve_mib": N | null}         (vram_elastic engines)
  POST /config      {"set": {key: value}}             (used from the next start)

The control plane - the model catalog, one-click install, switching models and
a clean tracked stop - is Strata's own `strata_mcp.py`, imported in-process
from a source checkout (STRATA_SOURCE, default <AI home>/Strata or ~/dev/Strata; the checkout's
`terminal/` folder is what Strata() gets). It is loaded lazily: with no
checkout the tray still polls, shows status and can start/stop a server via
strata-start.sh, but the install/switch menus explain what is missing. The
Context submenu rewrites the run config's context flag and restarts, since
the engine reads its context at start.

An install runs as Strata's own background job (its state files carry the
progress); this module polls the job, shows "installing" on the icon, offers
Cancel, and serves the model as soon as the install exits 0.
"""

import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

import tray_core as core

LABEL = "Strata"
ICON_NAME = "strata-tray"

# Where the Strata source checkout is: STRATA_SOURCE points at the checkout
# root; the Terminal part (serve/, tools/, setup.py, the run configs) is its
# `terminal/` folder.
# New installs go to the AI home (INFERENCE_HOME, by default the folder that
# holds this checkout); an existing checkout in ~/dev/Strata keeps working.
_AI_HOME = Path(os.environ.get("INFERENCE_HOME") or Path(__file__).resolve().parent.parent).expanduser()
STRATA_SOURCE = Path(os.environ.get("STRATA_SOURCE") or next(
    (p for p in (_AI_HOME / "Strata", Path.home() / "dev" / "Strata") if (p / "terminal").is_dir()),
    _AI_HOME / "Strata"))
ROOT = STRATA_SOURCE / "terminal"
MCP_FILE = ROOT / "tools" / "strata_mcp.py"

# Live figures for the menu's info lines, refreshed by every poll. The menu is
# rebuilt only on menu_key changes, so these are read at build time.
INFO = {"model": "", "loaded": False, "engine": None, "uptime_s": None,
        "ctx_native": None, "phase": "", "busy": False, "requests": None,
        "vram": None, "ram": None, "vram_elastic": False, "tok_s": None}

# The install this tray started (Strata keeps its own job state on disk; this
# mirrors what the menu shows).
INSTALL = {"running": False, "model": "", "step": "", "percent": None,
           "file": "", "cancel": False}

# The model catalog for the "Install a model" submenu, refreshed in the
# background (the first hardware probe takes a moment, so never on the menu's
# thread).
CATALOG = {"rows": [], "fetched": 0.0, "refreshing": False, "error": ""}

_TOKS = {"last": (None, 0.0)}          # fallback tok/s: counter delta while busy
_CFG_CACHE = {"mtime": None, "elastic": False}
_MCP = {"tried": False, "strata": None, "tools": None, "error": None}


def _load():
    """(Strata, Tools) from the checkout, loaded once. Raises RuntimeError
    with the reason when there is no usable checkout."""
    if _MCP["tried"]:
        if _MCP["error"]:
            raise RuntimeError(_MCP["error"])
        return _MCP["strata"], _MCP["tools"]
    _MCP["tried"] = True
    if not MCP_FILE.exists():
        _MCP["error"] = (f"Strata source not found at {STRATA_SOURCE} - set "
                         f"STRATA_SOURCE to the checkout")
        raise RuntimeError(_MCP["error"])
    try:
        # strata_mcp's methods import strata_control from the Terminal folder.
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        spec = importlib.util.spec_from_file_location("strata_mcp_for_tray", MCP_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        strata = module.Strata(ROOT)
        _MCP["strata"] = strata
        _MCP["tools"] = module.Tools(strata)
    except Exception as exc:                       # noqa: BLE001 - report, degrade to status-only
        _MCP["error"] = f"Strata's control module could not be loaded: {exc}"
        raise RuntimeError(_MCP["error"]) from exc
    return _MCP["strata"], _MCP["tools"]


def _is_server(argv):
    """The Python server (`serve/server.py` - the process that holds the port)
    and the engine child it spawns (`strata --serve`): both must die on a stop,
    or the port stays claimed or the VRAM stays held."""
    if len(argv) < 2:
        return False
    if argv[1].replace("\\", "/").endswith("serve/server.py"):
        return True
    return os.path.basename(argv[0]) == "strata" and argv[1] == "--serve"


def server_pids():
    """PIDs of our own `serve/server.py` processes - the tray-started one and
    any started by hand (Strata's own stop can only drain a server it started
    itself, so the tray matches the command line like the llama backend does)."""
    return core.pids_matching(_is_server)


def _run_config():
    """The most recently used run config - setup's start marks it by touching
    the file, the same rule Strata's own tools use."""
    try:
        cfgs = [p for p in ROOT.glob("strata-*.json")
                if not p.name.endswith(".shared-settings.json")]
        if not cfgs:
            return None
        return max(cfgs, key=lambda p: p.stat().st_mtime)
    except OSError:
        return None


def _vram_elastic():
    """Whether the run config started the engine with --vram-elastic (as a
    config key or an engine arg): only then can POST /v1/vram resize anything,
    so only then the menu offers it."""
    path = _run_config()
    if path is None:
        return False
    try:
        mtime = path.stat().st_mtime
        if mtime != _CFG_CACHE["mtime"]:
            cfg = json.loads(path.read_text(encoding="utf-8-sig"))
            _CFG_CACHE["mtime"] = mtime
            _CFG_CACHE["elastic"] = (
                isinstance(cfg, dict)
                and (cfg.get("vram_elastic") is True
                     or "--vram-elastic" in (cfg.get("args") or [])))
    except (OSError, ValueError):
        return False
    return _CFG_CACHE["elastic"]


def _active_config():
    """The run config of the model loaded now, else the most recently used
    one - what Start would serve."""
    try:
        strata, _tools = _load()
        return strata.find_config(INFO.get("model") or None)
    except Exception:                      # noqa: BLE001 - no checkout: the freshest config will do
        return _run_config()


def _config_args(path):
    """The engine args of a run config, as a list ([] when unreadable)."""
    if path is None:
        return []
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    args = cfg.get("args") if isinstance(cfg, dict) else None
    return args if isinstance(args, list) else []


def _flag_value(args, flag):
    """The integer value of `flag` in engine args, or None."""
    if flag in args and args.index(flag) + 1 < len(args):
        value = args[args.index(flag) + 1]
        return int(value) if str(value).isdigit() else None
    return None


def _config_context(path):
    """The context the run config starts the engine with (--max-context, or
    the --context / --ctx aliases a config may use), or None."""
    args = _config_args(path)
    for flag in ("--max-context", "--context", "--ctx"):
        value = _flag_value(args, flag)
        if value is not None:
            return value
    return None


def _context_sizes():
    """The context sizes this build may use. qwen4_fit knows the engine's own
    ceiling (1M once the installed engine has the context_1m feature); setup's
    table is the fallback when it cannot be imported."""
    try:
        from strata_control import qwen4_fit
        return [c for c in qwen4_fit.contexts_for(None) if isinstance(c, int)]
    except Exception:                      # noqa: BLE001
        try:
            _strata, tools = _load()
            return [c for c in (tools.strata_models().get("contexts") or [])
                    if isinstance(c, int)]
        except Exception:                  # noqa: BLE001
            return []


def _tok_s(tel, busy):
    """Tokens per second of the answer being generated: the server's own rate
    when it reports one, else the delta of its output-token counter across
    polls while a request runs."""
    rates = (tel or {}).get("rates") or {}
    value = rates.get("answer_tok_s")
    if busy and value:
        return float(value)
    counter = rates.get("output_tokens_server_counter")
    now = time.monotonic()
    prev_count, prev_at = _TOKS["last"]
    _TOKS["last"] = (counter, now)
    if (busy and isinstance(counter, (int, float))
            and isinstance(prev_count, (int, float))
            and counter >= prev_count and now > prev_at):
        return (counter - prev_count) / (now - prev_at)
    return None


def poll():
    """One full state read over HTTP: /v1/status, best-effort /v1/telemetry
    and /status."""
    if INSTALL["running"]:
        detail = _install_detail()
        return core.Status("installing", (), INSTALL["model"], detail,
                           menu_key=f"installing|{INSTALL['model']}|{detail}")
    try:
        v1s = core._get("/v1/status")
    except (requests.RequestException, ValueError):
        INFO.update(loaded=False, model="", phase="", busy=False)
        return core.Status()

    try:
        tel = core._get("/v1/telemetry")
    except (requests.RequestException, ValueError):
        tel = {}
    try:
        st = core._get("/status")
    except (requests.RequestException, ValueError):
        st = {}

    loaded = bool(v1s.get("loaded"))
    model = v1s.get("model") or (tel.get("model") or {}).get("id") or ""
    work = tel.get("work") or {}
    busy = bool(st.get("busy")) or int(work.get("active") or 0) > 0
    phase = st.get("phase") or ""
    rate = _tok_s(tel, busy)
    native = (v1s.get("context") or {}).get("native")
    devices = tel.get("devices") or []
    ram = tel.get("ram") or {}

    INFO.update(
        model=model, loaded=loaded, engine=v1s.get("engine"),
        uptime_s=v1s.get("uptime_s"), ctx_native=native, phase=phase, busy=busy,
        tok_s=rate,
        requests=(tel.get("totals") or {}).get("requests"),
        vram_elastic=_vram_elastic(),
        vram=tuple(round(devices[0][k] / 2**30, 1)
                   for k in ("mem_used", "mem_total")) if devices and
            isinstance(devices[0].get("mem_total"), (int, float)) else None,
        ram=tuple(round(ram[k] / 2**30, 1) for k in ("used", "total"))
            if isinstance(ram.get("total"), (int, float)) else None,
    )

    elastic = INFO["vram_elastic"]
    if not loaded:
        state = "loading" if busy else "unloaded"
        detail = phase or ("loading" if busy else "no model loaded")
        return core.Status(state, (), "", detail,
                           menu_key=f"{state}|||{elastic}")
    models = ((model, model, "loaded"),)
    if busy:
        detail = phase or "generating"
        if rate:
            detail += f" · {rate:.1f} tok/s"
        state = "running"
    else:
        detail = "idle"
        state = "loaded"
    return core.Status(state, models, model, detail,
                       menu_key=f"{state}|{model}|{models!r}|{elastic}")


# ---- server control

def _wait_idle(seconds):
    """Wait (up to `seconds`) for a running request to finish, so a stop does
    not cut one off. A server that is not answering has nothing to wait for."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            st = core._get("/status")
        except (requests.RequestException, ValueError):
            return True
        if not st.get("busy") and not st.get("queued"):
            return True
        time.sleep(0.5)
    return False


@core.starting
def start_server():
    if server_pids():
        # A previous stop may still be draining (unloading a long context parks
        # K/V before exit). Wait for it instead of silently doing nothing -
        # that was the "Start does nothing for a minute" case.
        print("tray: waiting for the old server to exit before starting ...")
        deadline = time.monotonic() + 90.0
        while server_pids() and time.monotonic() < deadline:
            time.sleep(0.5)
        if server_pids():
            raise RuntimeError("the old server is still shutting down; "
                               "try starting again in a moment")
    try:
        core._get("/v1/status")           # something else already serves the port
        print("tray: a server is already serving the port - nothing to start")
        core.end_start()                  # nothing is coming up: drop `starting`
        return
    except (requests.RequestException, ValueError):
        pass
    try:
        _strata, tools = _load()
    except RuntimeError:
        tools = None
    if tools:
        # Tracked start: Strata's own bookkeeping, so a later stop drains it
        # properly. The most recently used config; "loading" if it is slow.
        res = tools.strata_start(wait_seconds=10)
        print(f"tray: {res.get('summary', 'Strata starting')}")
        return
    script = core.HERE / "strata-start.sh"
    if script.exists():
        subprocess.run([str(script)], check=True)
        return
    raise RuntimeError(f"no Strata server could be started: no checkout at "
                       f"{STRATA_SOURCE} (set STRATA_SOURCE) and no strata-start.sh")


def stop_server():
    """Stop, and do not return until the port is free: a server mid-unload
    (parking a long context's K/V) keeps its listen socket until it is gone,
    so a start right behind it would still meet a claimed port."""
    _wait_idle(30.0)
    try:
        strata, tools = _load()
    except RuntimeError:
        tools = None
    if tools:
        tracked = strata.tracked_server()
        if tracked and not tracked.get("ended"):
            res = tools.strata_stop(force=True)
            print(f"tray: {res.get('summary', 'Strata stopped')}")
            if not server_pids() and core.wait_port_free(5.0):
                return
    if not server_pids() and core.wait_port_free(5.0):
        return
    print("tray: the old server is still shutting down - forcing it")
    try:                                  # unload first, so the engine gives the VRAM back cleanly
        core._post("/unload", {}, timeout=60.0)
    except Exception:                     # noqa: BLE001 - the signals below finish the job anyway
        pass
    core.terminate_scan(server_pids)      # covers the engine child too, so no VRAM is orphaned
    if not core.wait_port_free(90.0):
        raise RuntimeError(f"port {core.PORT} is still claimed after stopping - "
                           "another program may hold it")


def restart_server():
    stop_server()
    start_server()


def stop_server_cli():
    pids = server_pids()
    stop_server()
    print(f"stopped {len(pids)} Strata server process(es)")


def unload_model():
    # A big model's unload can take a while; the server answers when it is done.
    res = core._post("/unload", {}, timeout=60.0)
    print(f"tray: unload -> {res.get('status')}")


def serve_model(tag):
    """Stop whatever runs now, then start `tag` (Strata serves one model)."""
    _strata, tools = _load()
    stop_server()
    core.begin_start()                    # `starting` until the new server answers
    try:
        res = tools.strata_start(model=tag, wait_seconds=240)
    except Exception:
        core.end_start()
        raise
    print(f"tray: {res.get('summary', 'Strata starting')}")


def set_vram(reserve_mib):
    # The server waits for a running request to finish (up to five minutes)
    # before resizing, so this call can block for a while - it runs in a
    # worker thread, so the menu stays responsive.
    res = core._post("/v1/vram", {"reserve_mib": reserve_mib}, timeout=320.0)
    note = res.get("note")
    print(f"tray: VRAM reserve -> {res.get('status')}" + (f" ({note})" if note else ""))


def set_config(key, value):
    res = core._post("/config", {"set": {key: value}})
    changed = res.get("changed") or []
    print(f"tray: config -> {', '.join(changed) or 'nothing changed'} (used from the next start)")


def _set_run_arg(flags, value):
    """Set `flag value` in the run config's engine args (the first of `flags`
    present, else flags[0]); value None removes the flag. Strata writes these
    configs with indent=1 - match it so the file stays identical in style.
    Returns the config path."""
    strata, _tools = _load()
    path = strata.find_config(INFO.get("model") or None)
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    args = cfg.get("args") if isinstance(cfg.get("args"), list) else []
    flag = next((f for f in flags if f in args), flags[0])
    if flag in args:
        i = args.index(flag)
        end = i + 2 if i + 1 < len(args) else i + 1
        args = (args[:i] + args[end:]) if value is None else \
            args[:i + 1] + [str(value)] + args[i + 2:]
    elif value is not None:
        args = args + [flag, str(value)]
    cfg["args"] = args
    path.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    return path


def set_context(size):
    """Rewrite the context flag in the run config and restart: the engine
    reads its context at start, so this is not one of the live /config keys."""
    path = _set_run_arg(("--max-context", "--context", "--ctx"), int(size))
    print(f"tray: context -> {int(size)} in {path.name}, restarting the server")
    restart_server()


def set_kv_resident(tokens):
    """--kv-resident: how many tokens of the oldest context keep their K/V in
    VRAM while the rest pages to RAM. None removes the flag - every token stays
    resident, nothing pages. Applies on restart, like the context."""
    path = _set_run_arg(("--kv-resident",), tokens)
    shown = "all resident (no paging)" if tokens is None else f"{tokens // 1024}K"
    print(f"tray: kv-resident -> {shown} in {path.name}, restarting the server")
    restart_server()


# ---- opencode client config

# opencode never reads a custom provider's /v1/models for the context limit:
# without an explicit `limit` in its config it assumes 200000 tokens - far
# below what the server runs. The "Configure opencode" item writes the real
# one here.
OPENCODE_CONFIG = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
                   / "opencode" / "opencode.json")


def _opencode_config():
    """(config, providers.strata, its models) from opencode's config, linked so
    filling the parts fills the config; a file that will not parse raises."""
    cfg = {}
    if OPENCODE_CONFIG.exists():
        try:
            loaded = json.loads(OPENCODE_CONFIG.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise RuntimeError(f"{OPENCODE_CONFIG} is not valid JSON ({exc}) - "
                               "fix it by hand (comments are not accepted)")
        if isinstance(loaded, dict):
            cfg = loaded
    providers = cfg.get("providers")
    if not isinstance(providers, dict):
        providers = {}
        cfg["providers"] = providers
    prov = providers.get("strata")
    if not isinstance(prov, dict):
        prov = {}
        providers["strata"] = prov
    models = prov.get("models")
    if not isinstance(models, dict):
        models = {}
        prov["models"] = models
    return cfg, prov, models


def _opencode_context():
    """The context limit opencode's config gives its strata models, or None."""
    try:
        _cfg, _prov, models = _opencode_config()
    except RuntimeError:
        return None
    for entry in models.values():
        limit = entry.get("limit") if isinstance(entry, dict) else None
        if isinstance(limit, dict) and isinstance(limit.get("context"), int):
            return limit["context"]
    return None


def configure_opencode():
    """Point opencode at this server, give it the server's real context limit
    and the reasoning effort levels Strata serves, keeping the person's own
    model id. A .bak copy of the old config is kept next to it."""
    try:
        rows = core._get("/v1/models").get("data") or []
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"the server is not answering: {exc}")
    row = next((m for m in rows if m.get("id") == INFO.get("model")),
               rows[0] if rows else None)
    if not row:
        raise RuntimeError("the server lists no models")
    context = int((row.get("limit") or {}).get("context")
                  or row.get("context_length") or 0)
    if context <= 0:
        raise RuntimeError(f"the server reports no context limit for {row.get('id')}")
    cfg, prov, models = _opencode_config()
    was = next((e["limit"]["context"] for e in models.values()
                if isinstance(e, dict) and isinstance((e.get("limit") or {}).get("context"), int)),
               None)
    prov.setdefault("name", "Strata (local)")
    settings = prov.get("settings")
    settings = settings if isinstance(settings, dict) else {}
    settings["baseURL"] = core.BASE_URL + "/v1"
    prov["settings"] = settings
    mid = next(iter(models), None) or INFO.get("model") or row.get("id") or "strata"
    entry = models.get(mid)
    entry = entry if isinstance(entry, dict) else {}
    models[mid] = entry
    entry.setdefault("name", row.get("id") or mid)
    limit = entry.get("limit")
    limit = limit if isinstance(limit, dict) else {}
    limit["context"] = context
    entry["limit"] = limit
    caps = entry.get("capabilities")
    caps = caps if isinstance(caps, dict) else {}
    arch = row.get("architecture") or {}
    inputs = arch.get("input_modalities")
    if isinstance(inputs, list) and inputs:
        caps["input"] = inputs
    caps.setdefault("tools", True)
    caps.setdefault("output", ["text"])
    # Reasoning effort: opencode turns the selected variant into the request's
    # reasoning_effort, and Strata maps the word onto the template of whichever
    # model it serves - none/low/medium/high/xhigh reach every family (Qwen4
    # keeps low/high/xhigh and folds medium into high, Hy4 clamps, Inkling
    # maps, Ling thinks on any level and off for none). The first three ids
    # match what opencode builds on its own, so existing sessions keep
    # resolving; xhigh and none are the additions. Written every time so the
    # item stays the canonical wiring.
    caps["reasoning"] = {"supported": True,
                         "effort": ["none", "low", "medium", "high", "xhigh"]}
    entry["capabilities"] = caps
    if OPENCODE_CONFIG.exists():
        OPENCODE_CONFIG.with_suffix(".json.bak").write_text(
            OPENCODE_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
    OPENCODE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    OPENCODE_CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    shown = str(was) if was is not None else "the 200000 default"
    print(f"tray: opencode configured - model {mid}, context {context} "
          f"(was {shown}), effort none/low/medium/high/xhigh in {OPENCODE_CONFIG}")


# ---- install

def _install_detail():
    parts = [INSTALL["step"] or "starting"]
    if INSTALL["percent"] is not None:
        parts.append(f"{INSTALL['percent']}%")
    elif INSTALL["file"]:
        parts.append(INSTALL["file"])
    return " · ".join(parts)


def install_then_serve(family, size, tag):
    """One click: stop the server (setup may update the engine files it uses),
    run Strata's install job in the background, watch its progress, then serve
    the model when the install exits 0."""
    strata, tools = _load()
    stop_server()
    INSTALL.update(running=True, model=tag, step="starting",
                   percent=None, file="", cancel=False)
    core._wake.set()
    try:
        tools.strata_install(family=family, model=size, confirm=True)
        while True:
            job = strata.install_job() or {}
            if not job.get("running"):
                break
            download = job.get("download") or {}
            INSTALL.update(step=job.get("step") or "",
                           percent=download.get("percent"),
                           file=download.get("file") or "")
            core._wake.set()
            if INSTALL["cancel"]:
                tools.strata_install(cancel=True)
                break
            time.sleep(2.0)
        job = strata.install_job() or {}
        result = job.get("result")
        if result == "stopped" or INSTALL["cancel"]:
            print("tray: install cancelled - calling the install again resumes it "
                  "(downloads continue where they stopped)")
            return
        if result != "installed" or job.get("exit_code") != 0:
            raise RuntimeError(f"install {result or 'failed'}"
                               + (f": {job['error']}" if job.get("error") else "")
                               + f" - see {job.get('log', 'the setup log')}")
        res = tools.strata_start(model=tag, wait_seconds=240)
        print(f"tray: {res.get('summary', 'Strata starting')}")
    finally:
        INSTALL.update(running=False, step="", percent=None, file="")
        core._wake.set()


def cancel_install():
    INSTALL["cancel"] = True
    try:
        _strata, tools = _load()
        tools.strata_install(cancel=True)
    except Exception as exc:                 # noqa: BLE001
        print(f"tray: cancel failed: {exc}", file=sys.stderr)
    core._wake.set()


def _refresh_catalog():
    CATALOG["refreshing"] = True
    try:
        _strata, tools = _load()
        data = tools.strata_models()
        CATALOG.update(rows=data.get("families") or [], fetched=time.monotonic(), error="")
    except Exception as exc:                 # noqa: BLE001 - the menu shows the reason
        CATALOG["error"] = str(exc)
    finally:
        CATALOG["refreshing"] = False


# ---- menu

def _free_dot(gib):
    """VRAM is meant to run full - what matters is what is left free."""
    if gib >= 2.0:
        return "🟢"
    return "🟡" if gib >= 0.5 else "🔴"


def _use_dot(pct):
    """RAM pressure is real (swap starts before it looks bad): amber when tight."""
    if pct < 75:
        return "🟢"
    return "🟡" if pct < 90 else "🔴"


def _info_lines():
    """The mini dashboard's figures, read at menu-build time."""
    lines = []
    if not INFO.get("loaded"):
        return lines
    phase = INFO.get("phase")
    if phase:
        lines.append(f"🔄 {phase}")
    if INFO.get("busy") and INFO.get("tok_s"):
        lines.append(f"⚡ {INFO['tok_s']:.0f} tok/s")
    ctx = _config_context(_active_config())
    native = INFO.get("ctx_native")
    if ctx:
        lines.append(f"🧠 context {ctx} tokens"
                     + (f" of {native} native" if native and native != ctx else ""))
    requests_total, uptime = INFO.get("requests"), INFO.get("uptime_s")
    if requests_total is not None and uptime is not None:
        lines.append(f"📨 {requests_total} requests · ⏱ up {int(uptime) // 60} min")
    vram, ram = INFO.get("vram"), INFO.get("ram")
    if vram:
        free = max(0.0, vram[1] - vram[0])
        lines.append(f"🖥 VRAM {vram[0]} / {vram[1]} GiB · "
                     f"{free:.1f} GiB free {_free_dot(free)}")
    if ram and ram[1]:
        pct = ram[0] / ram[1] * 100
        lines.append(f"💾 RAM {ram[0]} / {ram[1]} GiB · {pct:.0f}% {_use_dot(pct)}")
    oc = _opencode_context()
    if oc is not None:
        lines.append(f"🔧 opencode cap {oc}")
    return lines


def model_items():
    """Submenu of the models installed in the checkout. Clicking one serves
    it, stopping whatever runs now."""
    try:
        strata, _tools = _load()
    except RuntimeError as exc:
        yield core.MenuItem(f"({exc})", None, enabled=False)
        return
    found = False
    for path in strata.configs():
        desc = strata.describe_config(path)
        tag = desc.get("model") or path.stem[len("strata-"):]
        current = INFO.get("loaded") and INFO.get("model") == tag
        found = True
        text = tag if desc.get("ready") else f"{tag} (files missing)"
        yield core.MenuItem(text, core.action(serve_model, tag),
                            checked=lambda item, current=current: current,
                            enabled=bool(desc.get("ready", True)))
    if not found:
        yield core.MenuItem("(no models installed yet)", None, enabled=False)


def install_items():
    """Submenu of the catalog: every family and size setup offers. Clicking an
    installed size serves it; any other downloads, prepares and serves it."""
    try:
        _strata, _tools = _load()
    except RuntimeError as exc:
        yield core.MenuItem(f"({exc})", None, enabled=False)
        return
    if not CATALOG["rows"] and not CATALOG["refreshing"]:
        threading.Thread(target=_refresh_catalog, daemon=True).start()
        yield core.MenuItem("(loading the model catalog...)", None, enabled=False)
        return
    if CATALOG["error"] and not CATALOG["rows"]:
        yield core.MenuItem(f"(catalog failed: {CATALOG['error']})", None, enabled=False)
        return
    for family in CATALOG["rows"]:
        sizes = family.get("sizes") or []
        if not sizes:
            continue
        yield core.MenuItem(family.get("title") or family.get("family"), None, enabled=False)
        for size in sizes:
            tag = size.get("id") or ""
            bits = []
            if size.get("download_gb"):
                bits.append(f"{size['download_gb']:.0f} GB download")
            if size.get("on_this_pc"):
                bits.append(size["on_this_pc"])
            installed = bool(size.get("installed"))
            if installed:
                bits.append("installed - click to serve")
            elif size.get("offered") is False:
                bits.append("not offered on this PC")
            text = f"   {size.get('model')}" + (" - " + ", ".join(bits) if bits else "")
            if installed:
                yield core.MenuItem(text, core.action(serve_model, tag))
            elif size.get("offered") is False:
                yield core.MenuItem(text, None, enabled=False)
            else:
                yield core.MenuItem(text, core.action(install_then_serve,
                                                      family.get("family"), size.get("model"), tag))


def vram_items():
    """POST /v1/vram: keep this much VRAM free for other programs; null goes
    back to the reserve the engine started with."""
    yield core.MenuItem("Keep this much VRAM free for other programs", None, enabled=False)
    for gib in (4, 8, 16):
        yield core.MenuItem(f"{gib} GiB", core.action(set_vram, gib * 1024))
    yield core.MenuItem("Back to the start reserve", core.action(set_vram, None))


def defaults_items():
    """POST /config: the reasoning cap is settable here; the sampling values
    are read-only (they are per-request settings the server defaults to)."""
    try:
        cfg = core._get("/config")
    except (requests.RequestException, ValueError):
        yield core.MenuItem("(server not answering)", None, enabled=False)
        return
    values = {k.get("key"): k.get("value") for k in cfg.get("keys") or []}
    yield core.MenuItem("Reasoning budget (cap thinking)", None, enabled=False)
    current = values.get("reasoning_budget_tokens")
    for label, tokens in (("off", 0), ("8k tokens", 8192),
                          ("16k tokens", 16384), ("32k tokens", 32768)):
        yield core.MenuItem(label, core.action(set_config, "reasoning_budget_tokens", tokens),
                            checked=lambda item, tokens=tokens, current=current:
                                (current or 0) == tokens)
    yield core.Menu.SEPARATOR
    yield core.MenuItem("Sampling defaults (read-only)", None, enabled=False)
    for key in ("sampling.temperature", "sampling.top_p", "sampling.top_k", "sampling.min_p"):
        value = values.get(key)
        shown = "model default" if value is None else value
        yield core.MenuItem(f"   {key.split('.', 1)[1]}: {shown}", None, enabled=False)


def context_items():
    """Submenu: the context sizes this build offers. Clicking one rewrites
    --max-context in the run config and restarts the server - the engine reads
    its context at start, it is not a live setting."""
    try:
        strata, _tools = _load()
    except RuntimeError as exc:
        yield core.MenuItem(f"({exc})", None, enabled=False)
        return
    try:
        path = strata.find_config(INFO.get("model") or None)
    except Exception as exc:               # noqa: BLE001 - nothing installed yet
        yield core.MenuItem(f"(no model installed: {exc})", None, enabled=False)
        return
    current = _config_context(path)
    sizes = _context_sizes()
    if not sizes:
        yield core.MenuItem("(no context table available)", None, enabled=False)
        return
    yield core.MenuItem(f"Maximum context ({path.stem})", None, enabled=False)
    yield core.MenuItem("The engine reads it at start - a click restarts the server",
                        None, enabled=False)
    yield core.Menu.SEPARATOR
    for size in sizes:
        yield core.MenuItem(f"{size // 1024}K", core.action(set_context, size),
                            checked=lambda item, size=size, current=current:
                                current == size)
    yield core.Menu.SEPARATOR
    kv_current = _flag_value(_config_args(path), "--kv-resident")
    yield core.MenuItem("K/V resident in VRAM (the rest pages to RAM)", None,
                        enabled=False)
    for tokens in (16384, 32768, 65536, 131072, 262144):
        yield core.MenuItem(f"{tokens // 1024}K", core.action(set_kv_resident, tokens),
                            checked=lambda item, tokens=tokens, cur=kv_current:
                                cur == tokens)
    yield core.MenuItem("All resident (no paging)", core.action(set_kv_resident, None),
                        checked=lambda item, cur=kv_current: cur is None)
    yield core.Menu.SEPARATOR
    yield core.MenuItem("More resident: faster reads of the old context, fewer",
                        None, enabled=False)
    yield core.MenuItem("   expert slots in VRAM (Strata's pick: 32K up to 24 GB cards)",
                        None, enabled=False)


STATE_GLYPH = {"loaded": "🟢", "running": "🔵", "installing": "🟠",
               "loading": "🟡", "unloaded": "⚪", "offline": "⚫",
               "starting": "🔴"}


def menu_items():
    status = core.STATUS
    yield core.MenuItem(f"{STATE_GLYPH.get(status.state, '⚪')} {LABEL} - {status.state}",
                        None, enabled=False)
    if status.detail:
        summary = f"{status.active} - {status.detail}" if status.active else status.detail
        yield core.MenuItem(f"   {summary}", None, enabled=False)

    if INSTALL["running"]:
        yield core.MenuItem(f"Installing {INSTALL['model']}: {_install_detail()}",
                            None, enabled=False)
        yield core.MenuItem("Cancel install", core.action(cancel_install))

    if status.online:
        yield core.Menu.SEPARATOR
        yield core.MenuItem("Models", core.Menu(model_items))
        yield core.MenuItem("Context", core.Menu(context_items))
        yield core.MenuItem("Install a model", core.Menu(install_items))
        if status.state in ("loaded", "running"):
            yield core.MenuItem("Unload model", core.action(unload_model))
        if INFO.get("vram_elastic"):
            yield core.MenuItem("VRAM reserve", core.Menu(vram_items))
        yield core.MenuItem("Defaults", core.Menu(defaults_items))
        for line in _info_lines():
            yield core.MenuItem(f"   {line}", None, enabled=False)
        yield core.Menu.SEPARATOR
        yield core.MenuItem("Open Web UI", core.action(core.open_webui))
        yield core.MenuItem("Configure opencode", core.action(configure_opencode))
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


