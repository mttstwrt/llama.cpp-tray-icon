# AI Control Panel for Linux

Open the same QuickShell panel from your top bar, keyboard, application launcher
or system tray. Choose a local backend, select a model and adjust its settings
before starting it. Only detected backends appear on the Server and Get models
tabs. **Backends** lists every supported installation.

```sh
./inference.py panel           # toggle the embedded panel or standalone overlay
./tray.py --backend unified    # optional system tray front end
./inference.py status          # JSON, no display needed
```

The controller needs Python 3.9+ and a systemd user session. Install QuickShell
(`qs`) for the graphical panel. Only the tray needs the Python and AppIndicator
dependencies described below. Commands open in `kitty --hold` by default. Set
`INFERENCE_TERMINAL` to another terminal prefix, e.g. `foot --hold`.

## ML4W, Hyprland and QuickShell

This checkout includes an integration for the ML4W statusbar with CalendarPanel,
StrataApp and Lua keybindings. Run `python3 integrate_ml4w.py` to preview the
files it would change. Run `python3 integrate_ml4w.py --apply` to install or
refresh the two QML components after updates. The installer checks the bar
layout before writing. First-time backups of existing files are under
`~/.local/state/inference-panel/ml4w-backup/`.

- Click **AI** on the bar or press **Super+I**. The panel opens inside the
  bar's layer surface. Escape, an outside click or the same shortcut closes it.
- Search for **AI Control Panel** in a desktop application launcher such as
  Rofi's drun mode. The entry opens the same panel. No Rofi scripts are needed.
- Use `qs ipc call inference toggle`, `open`, `hide` or `isOpen` from scripts.
  The bar keeps its existing Strata dashboard and calendar.
- On another shell, bind `/absolute/path/to/inference.py panel` to a key or
  button. Without the embedded IPC target it starts a top overlay using
  `panel/shell.qml`. To embed the reusable `panel/AiPanel.qml` in a custom
  QuickShell bar, supply the absolute controller path via `script`, handle
  `dismissed()`, and include the visible card in the bar's input mask.

The embedded panel uses the same live `Theme` as the bar. Changing the wallpaper
or switching between light and dark updates the open panel automatically.
The standalone overlay watches `~/.config/ml4w/colors/colors.json` and uses
the Qt system palette when no ML4W colors are available.

To undo the ML4W integration, restore the original StatusbarWindow.qml and
custom.lua from the backup (merge any newer edits first). Remove the added
AiPanel.qml and AiButton.qml from StatusbarApp and ai-control-panel.desktop
from ~/.local/share/applications. The installer embeds the checkout path.

## Configure a model

1. Pick an installed engine. **Browse** lists local files. You can also paste
   an absolute path. Changing backends keeps drafts during this shell session.
2. Edit all the fields you want. **Save** persists a profile without touching
   the service. **Start model** or **Apply & restart** submits the fields
   together and saves them. A running service stops and starts once.
3. **Logs** follows the journal. **Listening** means the port accepts TCP
   connections. Check the journal for model readiness. **Port busy** indicates
   another listener. Stop it separately or change ports.
4. Once the server is listening, **Open Web UI** opens llama.cpp or Strata
   in your default browser. Muse has no built-in chat page.
5. **Set up OpenCode** adds the running model to OpenCode v2 for any of the
   three backends. It reads the live port, model ID and context length. If
   the model is still loading, retry when ready. Restart OpenCode and use
   `/models` to select it. Repeat setup after changing models, ports or context.

Setup updates `~/.config/opencode/opencode.json` (respecting `XDG_CONFIG_HOME`),
keeps the previous file as `opencode.json.bak`, and preserves an existing
default model. It sets the default when none is configured. JSONC and
symlinked configs require manual setup. Both actions use only panel-managed
servers.

| Backend | Default port | Controls |
| --- | --- | --- |
| llama.cpp | 8081 | GGUF file, context length, GPU layers, KV precision and GPU cache offload |
| Strata | 8080 | Trusted run config, context, KV tokens resident in VRAM, VRAM reserve in MiB, parallel slots and queue limit |
| Muse | 8000 | Selected checkpoint or local .pte/.ptn, context, sessions, prefix cache, DFlash and optional ROCm vision file |

Click **Context tokens** or **KV in VRAM** for presets or an exact value.
1K means 1,024 tokens. Context includes both input and output. For Strata,
a smaller resident cache keeps fewer tokens on the GPU. Shortening context
below the current resident count also lowers that count in the draft.
Selecting a Strata config resets the three memory overrides. **Inherit** or a
blank field follows the run config. **All** (resident KV of zero)
removes the paging flag. Strata overrides go into a private launch copy beside
the panel settings. The original setup JSON stays unchanged. Choose context
lengths and cache modes supported by the selected engine and model.

The panel binds servers to loopback. It controls only recognized
`inference-panel-{llama,strata,muse,comfy,haru}.service` user units. Closing the UI leaves
them running. Profiles live in `~/.config/inference-panel/settings.json`
(or under `$XDG_CONFIG_HOME`).

### Reading memory hints

The visible Server tab samples available RAM and the most free VRAM on a
single NVIDIA GPU every ten seconds. Running processes count against free
memory, including the server you may be replacing. Estimates are advisory.

- GGUF headers supply model context limits when available. For supported
  transformer architectures the estimate includes all weight shards, 1.5 GiB
  of runtime space and the selected KV precision. CPU KV uses a conservative
  RAM budget. Partial offload can differ substantially.
- Strata Qwen4-35B GGUF profiles use the KV format, parallel slots, reserve
  and allowances for vision and speculation. With automatic expert streaming
  the estimate assumes an 8 GiB GPU base for large trunks. RAM pressure can
  still cause disk paging. The context limit and resident KV budget differ.
- Known Muse Glimmer 1.5 CUDA variants show their serving preset. Unknown
  limits and unsupported KV layouts are left unestimated.

## Media services

**Media** controls independent loopback servers. **Set up** and **Upgrade**
preview terminal commands. Review the source and dependencies before running
them. Setup uses Git and uv. Refresh once the terminal finishes. The panel
looks for sibling directories named `ComfyUI` and `Haru` with a `venv` or
`.venv`. Override them with `COMFYUI_SOURCE` and `HARU_SOURCE`.

- **ComfyUI** runs on port 8188. Start it, open the web UI and load a workflow
  with its required models. Upgrade uses a fast-forward Git pull and installs
  the checkout's requirements in its environment.
- **[Haru-4B](https://github.com/higurashi-ai/Haru)** runs on port 8998.
  Allow about 12 GB of GPU memory. First start downloads the checkpoint.
  Open the web UI, allow microphone access and record or upload a clean,
  single-speaker reference you have permission to use (3 seconds to 3 minutes).
- **[Dust 9B](https://github.com/Sandflow-ai/comfyui-dust)** runs inside
  ComfyUI 0.47.0 or newer. Stop ComfyUI, upgrade if needed, refresh and
  select **Install Dust 9B**. This installs third-party nodes, dependencies
  and the default INT8 weights. The recipe checks for bubblewrap and uses
  curl. Plan for 32 GB RAM and 12 GB or more VRAM on RTX 30 or newer.
  Start ComfyUI and open Browse Templates → Extensions → comfyui_dust.
  Choose `dust_text_to_glb` or `dust_image_to_glb` and press Run. Sand3D
  executes generated Python in a separate process and downloads its own
  environment on first use. Find GLBs in `ComfyUI/output/3d/`.

## Apps and backend updates

**Apps** lists installed shortcuts independently of the selected server. Codex,
Claude Code, Antigravity CLI (`agy`) and OpenCode use the configured terminal.
Claude Desktop, Antigravity, ChatGPT and T3 Code (including Nightly) launch
directly. **Refresh** rescans PATH, including `~/.local/bin`. The registry in
`panel_tools.py` defines the app IDs, names, launch modes and executable names.
The launcher does not install apps or change their model settings.

**Backends** shows an update count and the installed revision or version.
QuickShell checks in the background on startup and reuses results for 12 hours
under `$XDG_CACHE_HOME/inference-panel` (default `~/.cache/inference-panel`).
The embedded bar can check while closed. The standalone panel checks while
its process runs. **Check for updates** bypasses the cache.

- llama.cpp compares the commit in the installed Arch CUDA Git package
  against upstream master on GitHub. Update rebuilds it with paru.
- Strata compares the local commit against the official GitHub main branch.
  Update runs `setup.sh --update --no-start`. Commit counts include development
  changes between releases.
- Muse compares its uv tool version with PyPI using Python's `packaging`
  module (`python-packaging` on Arch). Update runs `uv tool upgrade muse-inference`.

GitHub receives the installed commit IDs for comparisons. Unrecognized
installations require manual checks. Stop the server, choose **Update**,
review the command and choose **Run in terminal**. Refresh once it finishes.
No update is installed automatically.

## Installing engines and models

The built-in setup recipes target Arch/CachyOS with NVIDIA CUDA. Review a
command before choosing **Run in terminal**. Click **Refresh** after it
finishes. The panel never downloads weights just to check fit.

- **llama.cpp** uses `paru -S llama.cpp-cuda-git`. Removal checks the package
  owning `llama-server` with pacman. Under Get models, use **Hugging Face**
  to find a GGUF repository. Enter `owner/repository` and click **Check files**
  to query `hf models ls`, group shards and fill the file pattern. Estimates
  compare weight sizes with 80% of available RAM and the most free VRAM on
  one NVIDIA GPU. They exclude context, runtime overhead and architecture
  checks. Existing services reduce the reported free memory. Downloads go
  under `~/Models` (override with `INFERENCE_MODELS`). Browse also scans the
  llama.cpp and Hugging Face caches.
- **[Strata](https://github.com/Niko1221/Strata)** uses `~/dev/Strata`
  (override with `STRATA_SOURCE`). Install clones it. Refresh and run Setup
  for dependencies. **Catalog** reads Strata's own hardware recommendations
  and fills family and size. Uninstall moves the checkout beside itself with
  a `.disabled` suffix. Rename it back to restore it.
- **[Muse](https://github.com/meta-models/muse-inference)** uses
  `uv tool install --python 3.12 muse-inference`. Put the uv tool directory
  on PATH. **Catalog** reads platform variants from `muse-inference pull --list`.
  Leave variant blank for automatic selection. A pull selects the next default
  checkpoint. Removal targets the uv tool. For ROCm use the upstream wheels.

To opt into the unified tray at login, run
`./setup.sh --backend unified --autostart xdg --start no`. Use `--start yes`
to launch the last saved profile. In unified mode `--stop-server` targets
that profile. Existing tray.conf selections are respected.

Run `python3 -m unittest` for the offline tests.

## Original single-backend tray

A system tray icon for a locally running model server, with a menu to load and
unload models and to start, restart or stop the server. Two backends:

- **llama.cpp** — the [llama.cpp](https://github.com/ggml-org/llama.cpp) router
  (`llama serve`), as before.
- **Strata** — a local [Strata](https://github.com/Niko1221/Strata) server:
  status, a model catalog with one-click install-and-serve, model switching,
  VRAM reserve and default-setting controls.

The icon colour is the state at a glance:

| colour       | state        | meaning                                          |
| ------------ | ------------ | ------------------------------------------------ |
| red          | `offline`    | the server is unreachable (not started/crashed)  |
| bright red   | `starting`   | the tray is starting the server (not answering yet) |
| grey         | `unloaded`   | server up, no model loaded                       |
| blue         | `loading`    | a model is loading or downloading                |
| violet       | `installing` | (Strata) a model download/preparation is running |
| green        | `loaded`     | a model is resident and idle                     |
| amber        | `running`    | a loaded model is processing a request           |

Asking the tray to start a server — the menu item, `--start`, or (Strata)
serving a model — shows `starting` until the server answers, so the icon no
longer goes straight from `offline` to whatever state comes first.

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
