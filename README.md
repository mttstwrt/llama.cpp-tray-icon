# llama-tray

A system tray icon for a locally running model server, with a menu to load and
unload models and to start, restart or stop the server. Two backends:

- **llama.cpp** — the [llama.cpp](https://github.com/ggml-org/llama.cpp) router
  (`llama serve`), as before.
- **Strata** — a local [Strata](https://github.com/Niko1221/Strata) server:
  status, a model catalog with one-click install-and-serve, model switching,
  VRAM reserve and default-setting controls.

The icon colour is the state at a glance:

| colour   | state        | meaning                                          |
| -------- | ------------ | ------------------------------------------------ |
| red      | `offline`    | the server is unreachable (not started/crashed)  |
| grey     | `unloaded`   | server up, no model loaded                       |
| blue     | `loading`    | a model is loading or downloading                |
| violet   | `installing` | (Strata) a model download/preparation is running |
| green    | `loaded`     | a model is resident and idle                     |
| amber    | `running`    | a loaded model is processing a request           |

## Quick start

```sh
git clone git@github.com:mttstwrt/llama.cpp-tray-icon.git && cd llama-tray
./setup.sh            # choose backend, autostart, start-server default
./tray.py --start     # or: ./llama-start.sh for the llama backend
```

`setup.sh` is only a wrapper — `python3 setup.py` does the same thing, and it
needs no virtualenv. `setup.py` writes `tray.conf` (backend + whether to start
the server by default) and registers autostart — an XDG `.desktop` entry (the
default), a systemd user service, or neither. It is re-runnable: it shows the
current choices and asks what to change.

The first tray run creates a virtualenv beside the script, installs its three
Python dependencies into it and re-execs; later runs start in about a tenth of
a second.

## Requirements

- **Python 3.9+**. `pystray`, `pillow` and `requests` are installed for you.
- For the **llama** backend: **llama.cpp** built with the `llama` CLI, on your
  `PATH`. Check with `llama serve --help`.
- For the **Strata** backend: a Strata **source checkout** (the tray imports
  its own `strata_mcp.py` from it — default `~/dev/Strata`, override with
  `STRATA_SOURCE`). Without a checkout the tray still shows status and can
  start/stop a server via `strata-start.sh`, but the install/switch menus say
  what is missing. Strata's own setup instructions apply to the checkout.
- A desktop with a system tray. On Linux, `pystray` prefers the AppIndicator
  backend, which needs a few things pip cannot provide:

  | distro        | packages                                                     |
  | ------------- | ------------------------------------------------------------ |
  | Arch          | `python-gobject gtk3 libayatana-appindicator`                 |
  | Debian/Ubuntu | `python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1`    |
  | Fedora        | `python3-gobject gtk3 libayatana-appindicator-gtk3`            |

  The Arch names are verified; the others are the usual equivalents. Without
  these `pystray` falls back to its X11 backend, which needs XWayland and does
  not appear in most Wayland panels. The virtualenv is created with
  `--system-site-packages` so it can see them.

macOS should work; the process control is POSIX-only, so Windows is untested.

## Usage

```
./tray.py                     tray for a server you started yourself
./tray.py --backend strata    force a backend (llama | strata)
./tray.py --start             start the server first if it is not running
./tray.py --no-start          skip tray.conf's start-server default
./tray.py --status            print one poll as JSON and exit (no display)
./tray.py --stop-server       stop the server and exit
```

`--status` is the quickest way to see whether the endpoint handling still
matches your server build — it needs no display, so it works over ssh.

Quitting the tray leaves the server running; "Stop server" is a separate menu
item.

`llama_tray.py` is kept as a shim that runs `tray.py --backend llama`, so the
old autostart entries and `llama-start.sh` keep working unchanged.

## The Strata backend

The tray watches the server over plain HTTP (`/v1/status`, `/v1/telemetry`,
`/status`, every 2 s) and drives the control plane — catalog, install, model
switching, tracked stop — by importing the checkout's `strata_mcp.py`
in-process.

- **Models** submenu: the models installed in the checkout. Clicking one stops
  whatever runs now and serves it.
- **Context** submenu: the context sizes this build offers (up to 1M on
  engines with the `context_1m` feature), and the `--kv-resident` picker (how
  much K/V stays in VRAM while the rest pages to RAM). Clicking one rewrites
  the run config and restarts the server — both are engine args read at start.
  More resident KV speeds up reads of the old context, at the cost of expert
  slots in VRAM.
- **Install a model**: the catalog setup offers, with download size and a fit
  verdict for this PC. Clicking an installed size serves it; clicking any other
  **downloads, prepares and serves it** in one click, with progress on the menu
  and a Cancel item (Strata resumes downloads where they stopped).
- **VRAM reserve** (only when the run config started the engine with
  `vram_elastic`): keep 4/8/16 GiB free for other programs, or go back to the
  reserve the engine started with.
- **Defaults**: cap the reasoning budget (off/8k/16k/32k); the sampling
  defaults are shown read-only. Config changes apply from the next start.
- The menu also shows activity/phase, context size, request count and uptime,
  and VRAM/RAM usage; the tooltip carries a live tok/s while generating.
- **Configure opencode**: writes this server's real context limit into
  `~/.config/opencode/opencode.json` — opencode never reads a custom provider's
  `/v1/models`, so without it opencode assumes 200000 tokens and compacts long
  conversations early. Keeps the model id you already use; a `.bak` copy of the
  old config is written next to it. The menu shows the cap opencode currently
  has.

"Stop server" waits for a running request, unloads, then signals the server —
so it also stops a server you started by hand (Strata's own tools can only
drain a server they started themselves). A restart then **waits for the port
to be free** before starting again, so a slow unload (parking a long context's
K/V) no longer makes the next start meet a claimed port; the engine child is
signalled too, so no VRAM is orphaned. "Start server" likewise waits for a
dying server instead of silently doing nothing.

The server's output goes to `${XDG_STATE_HOME:-~/.local/state}/strata/server.log`
when started via `strata-start.sh` (or Strata's own state directory when
started through its tools).

## Configuration

- `tray.conf` (written by `setup.py`): `backend`, `start_server`.
- `HOST` / `PORT` — where the tray looks for the server (top of `tray_core.py`).
  The port falls back to `LLAMA_ARG_PORT` / `STRATA_PORT`, which the tray
  inherits from whatever started the server, so one setting covers both.
  `TRAY_HOST` / `TRAY_PORT` override everything.
- `STRATA_SOURCE` — where the Strata checkout is (default `~/dev/Strata`).
- llama backend: `SERVE_ARGS`, `MCP_CONFIG` and `POLL_SECONDS` live at the top
  of `backend_llama.py`. `--models-max 1` keeps one model resident at a time;
  the MCP config is passed only if the file exists. Models themselves are
  configured on the llama.cpp side, in `~/.config/llama/my-models.ini`.

## Notes on the APIs

`backend_llama.py`'s module docstring records what the router endpoints
actually return, verified against llama.cpp build b10630 — including two that
are easy to get wrong: in router mode `/v1/models` lists every *known* model
rather than the loaded ones, and `/slots` requires a `?model=` parameter and
will **autoload** (and potentially download) a model you ask about that is not
resident. `backend_strata.py`'s docstring records the Strata endpoints it uses.
