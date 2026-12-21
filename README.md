# AI Control Panel for Linux

Open the same QuickShell panel from your top bar, keyboard, application launcher
or system tray. **Home** shows monitored agent activity, GPU memory by service and a card for the chat
engine, every image, 3D and voice service, and your AI apps. Start, stop or open
a service from its card. Click a card for its page in the sidebar: **Chat**
(local LLM engines), **Models**, **Storage**, **Image**, **3D**, **Voice**, **Apps** and
**Extensions** (the MCP servers and skills each agent app can use). **Backends** at the
bottom installs and updates chat engines and shows a badge when updates exist.
**Settings** below it chooses the AI home, the model download folder and the terminal.
Escape returns to Home, then closes the panel. The panel reopens on the last page.

```sh
./inference.py panel           # toggle the embedded panel or standalone overlay
./tray.py --backend unified    # optional system tray front end
./inference.py status          # JSON, no display needed
```

The controller needs Python 3.9+ and a systemd user session. Install QuickShell
(`qs`) for the graphical panel. Only the tray needs the Python and AppIndicator
dependencies described below. Reviewed commands open in a terminal: by default
the one `$TERMINAL` names, else the first installed of kitty, foot, Alacritty,
Konsole, WezTerm, Ghostty, GNOME Terminal, Xfce Terminal, `xdg-terminal-exec` and
xterm. Choose another on **Settings**.

## Hermes and remote servers

Open **Settings → Servers → Add API** to connect a Hermes profile, an OpenAI-compatible
inference server, a llama.cpp router or a headless companion. The location selector
appears when you register an API. **Connections** tests and changes the default
model from the chosen Hermes or OpenCode client. No SSH access is needed.

See [Homelab setup](deploy/README.md) for permissions, client-side testing, the
optional observer plugin, container deployment and service management.
For an embedded ML4W panel, refresh the QML files and restart QuickShell once
as described under [ML4W](#ml4w-hyprland-and-quickshell).

## Settings

**Settings** holds the choices that depend on this PC. Each one can also come
from an environment variable, which wins; the page then shows it locked.

| Setting | Default | Variable |
| --- | --- | --- |
| **AI home**: new services, a new Strata checkout and model downloads | The folder that holds this checkout | `INFERENCE_HOME` |
| **Model downloads** | `<AI home>/models` | `INFERENCE_MODELS` |
| **Terminal** for reviewed commands | Automatic, as above | `INFERENCE_TERMINAL` |
| **GPU** the meter and estimates use | The one with the most memory | `INFERENCE_GPU` |
| **Installing llama.cpp**: `aur`, `brew` or `source` | The first that works here, in that order | `INFERENCE_INSTALLER` |

Changing the AI home moves nothing. The panel remembers earlier homes and keeps
finding the services, Strata checkouts and model downloads in them; the page
lists them. A custom terminal is a command prefix such as `foot --hold`; the
reviewed command is added after it, so keep the window open with the
terminal's hold option. **Try** opens a test window with the choice on screen,
saved or not.

The panel reads NVIDIA cards through `nvidia-smi` and AMD cards from the
amdgpu driver's files in `/sys`, so it needs no ROCm tools to measure them.
With several GPUs, choose the one to plan for. Engines still see every GPU;
limit them with `CUDA_VISIBLE_DEVICES` or `HIP_VISIBLE_DEVICES`. When a card
cannot be read, Home and Settings say why, for example when `nvidia-smi` is
missing. Choices are stored under `preferences` in
`~/.config/inference-panel/settings.json` and apply from the next action.
Restart the tray to use them there.

## ML4W, Hyprland and QuickShell

This checkout includes an integration for the ML4W statusbar with CalendarPanel,
StrataApp and Lua keybindings. Run `python3 integrate_ml4w.py` to preview the
files it would change. Run `python3 integrate_ml4w.py --apply` to install or
refresh the panel's QML components after updates. A running bar reloads
changed components by itself. When an update adds new component files, restart
QuickShell once with `qs kill && qs -d`; the installer says when. The installer checks the bar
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
  `panel/shell.qml`. To embed the panel in a custom QuickShell bar, copy every
  `panel/Ai*.qml` file into one directory of your shell, use `AiPanel`, supply
  the absolute controller path via `script`, handle `dismissed()`, and include
  the visible card (800 × 660) in the bar's input mask. The components share the
  `AiStyle` singleton, so they must stay together.

The embedded panel uses the same live `Theme` as the bar. Changing the wallpaper
or switching between light and dark updates the open panel automatically.
The standalone overlay watches `~/.config/ml4w/colors/colors.json` and uses
the Qt system palette when no ML4W colors are available.

To undo the ML4W integration, restore the original StatusbarWindow.qml and
custom.lua from the backup (merge any newer edits first). Remove the added
Ai*.qml files from StatusbarApp and ai-control-panel.desktop
from ~/.local/share/applications. The installer embeds the checkout path.

## Configure a model

Open **Chat** in the sidebar.

1. Pick an installed engine. **Browse** lists local files. You can also paste
   an absolute path. Changing backends keeps drafts during this shell session.
2. Edit all the fields you want. **Save** persists a profile without touching
   the service. **Start model** or **Apply & restart** submits the fields
   together and saves them. A running service stops and starts once.
3. **Logs** follows the journal. **Listening** means the port accepts TCP
   connections. Check the journal for model readiness. **Port busy** indicates
   another listener. Stop it separately or change ports.
4. Once the server is listening, the open-in-browser button opens llama.cpp or
   Strata's web UI. Muse has no built-in chat page. **Add model** opens the
   sheet described under *Adding a model*.
5. The code button (**Set up OpenCode**) adds the running model to OpenCode v2 for any of the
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
| Strata | 8080 | Trusted run config, context, KV tokens resident in VRAM, VRAM reserve in MiB, parallel slots, queue limit and LAN access |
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

The panel binds servers to loopback. The one exception is Strata's **LAN
access** toggle. Set it to **LAN**, then Start or Apply & restart, and Strata
listens on `0.0.0.0`. The switch sits beside the port, and Strata's card then
shows **LAN** with the address other devices use. Strata answers its LAN address and this
PC's name and asks for no API key unless the run config sets `api_key`, so
anyone on the network can use the model. A firewall may still block the port.
Web UI and OpenCode setup keep using `127.0.0.1`. The panel controls only recognized
`inference-panel-<id>.service` user units for chat engines and registry services. Closing the UI leaves
them running. Profiles live in `~/.config/inference-panel/settings.json`
(or under `$XDG_CONFIG_HOME`).

### Reading memory hints

The Chat page shows where a launch's memory goes, refreshed every ten
seconds from available RAM and the free VRAM of the GPU chosen on **Settings**. The card
has a verdict, a **GPU** and a **RAM** bar and an **SSD** line. Each bar spans
the whole device: grey **Other programs** first (everything but the panel's
server, measured), then the launch by part, then what stays free, so the
number beside a bar is what a system monitor would show with the launch
running. A part has one colour on every bar; a faded part duplicates another
tier or is kept free. Hover a part for where its number comes from. When the
panel's own server is running, its memory counts as free, since applying the
change restarts it, and a tick marks what it uses **now**, measured (RAM
without the page cache, but with page-locked shared memory): a tick far from
the end of the parts means the estimate has drifted. The SSD line names files
that stay on the drive and data read back because RAM cannot hold it. Red
means memory that cannot be paged does not fit; amber means the launch works
but reads back from the SSD while it answers. Estimates are advisory.

- **Strata** (Qwen4 Q4-lite run configs) reads the run configuration and its
  files: the dense trunk, the experts (from the pack's `native_experts.txt`),
  the PLE table, the draft head, vision and the VRAM reserve. Constants follow
  Strata's `qwen4_fit.py`. With KV streaming (`KV in VRAM` below the context)
  the whole K/V lives in pinned RAM and only the resident window and the
  sparse indexer sit in VRAM. The expert cache takes the VRAM left over. By
  default every expert also has a pinned RAM copy, shown faded as **Experts ·
  copy of VRAM** for the experts the card holds too. `--resident-experts`
  keeps only the experts the card does not hold (none when all fit, at the
  same speed on Qwen4-35B-A3B), and `--mmap-experts` and `--resident-budget-gib`
  page the rest from the files. Add such a flag to the run config's
  `user_args`, which Strata keeps across setup runs. **Engine buffers** are the
  engine's transfer and staging buffers, measured on one machine, not derived
  from the config. The token embedding (read from the trunk GGUF's tensor
  table) sits in host memory the card reads directly, so it counts as RAM, not
  VRAM. **Runtime** adds the draft layer's head and verify buffers to it;
  **Reserve** is `--vram-reserve-mib` plus the 256 MiB `--expert-cache auto`
  keeps for what it allocates after the cache. At 512K context with all of it
  in VRAM the plan put 10.63 GiB of experts on a 24 GB card; the engine
  placed 10.76 GiB. The PLE table follows `--ple-io`: `direct` (the default)
  leaves it on the SSD and reads a few rows per token past the OS cache,
  `ram` locks it in RAM, and `mmap` caches it like paged experts, which use
  the page cache and are read back from the SSD when it is full.
- **Auto** (Strata) picks the largest context whose pinned RAM still leaves
  2 GiB plus 10% of free RAM, and 0.5 GiB plus 5% of free VRAM, while keeping at
  least 1 GiB of experts on the card. It keeps 32K KV tokens in VRAM (16K or 8K
  when VRAM is tight), because Strata measured that a larger resident window
  barely changes speed while VRAM spent on experts does. Contexts up to 32K
  keep the whole KV cache in VRAM. Auto fills the draft. Start or apply to use it.
- **llama.cpp** reads GGUF headers. For supported transformer architectures it
  places weights and KV by GPU layers (`auto` offloads what fits), adds 1.5
  GiB of runtime, keeps CPU layers' weights in the page cache and reports
  anything beyond RAM as SSD reads.
- Known Muse Glimmer 1.5 CUDA variants show their serving preset. Unknown
  limits and unsupported KV layouts are left unestimated.

## Image, 3D and voice services

**Image**, **3D** and **Voice** list loopback services from a registry, not
hardcoded models. Each service has a kind: `image`, `3d`, `conversation` or
`tts`. **Voice** separates live conversation from text-to-speech. **Set up**,
**Install** and **Upgrade** preview terminal commands. Review the source and
dependencies before running them. Setup uses Git and uv. Refresh once the
terminal finishes. Services run as `inference-panel-<id>.service` user units.

Built-in presets (in `media.py`):

- **ComfyUI** (image, port 8188) uses a sibling `ComfyUI` checkout with a `venv`
  or `.venv` (override with `COMFYUI_SOURCE`). Load a workflow with its required
  models. **Get models** downloads Hugging Face files into a chosen folder under
  `models/` (checkpoints, diffusion_models, loras, vae, text_encoders or
  upscale_models). **Check files** lists weight files with sizes. **Upgrade**
  fast-forwards the Git checkout and reinstalls its requirements.
- **[Haru 4B](https://github.com/higurashi-ai/Haru)** (conversation, port 8998)
  is a full-duplex spoken-dialogue model: it listens while it talks, like a
  phone call. It is not a text-to-speech or voice-over engine. It is a
  pretrained research base model, not an instruction-following assistant.
  Allow about 12 GB of GPU memory. First start downloads the checkpoint. Open
  the web UI and allow microphone access. Override the checkout with `HARU_SOURCE`.
- **[Kokoro](https://github.com/remsky/Kokoro-FastAPI)** (tts, port 8880) is
  Kokoro-FastAPI. Setup installs the GPU extra and downloads Kokoro-82M. The
  web player is at `/web/`. Clients use the OpenAI-compatible
  `http://127.0.0.1:8880/v1/audio/speech`. Override the checkout with `KOKORO_SOURCE`.
- **[Dust 9B](https://github.com/Sandflow-ai/comfyui-dust)** (3d) is an add-on
  that runs inside ComfyUI 0.47.0 or newer. Stop ComfyUI, upgrade if needed,
  refresh and select **Install**. This installs third-party nodes, dependencies
  and the default INT8 weights. The recipe checks for bubblewrap and uses curl.
  Plan for 32 GB RAM and 12 GB or more VRAM on RTX 30 or newer. Start ComfyUI
  and open Browse Templates → Extensions → comfyui_dust. Choose
  `dust_text_to_glb` or `dust_image_to_glb` and press Run. Sand3D executes
  generated Python in a separate process and downloads its own environment on
  first use. Find GLBs in `ComfyUI/output/3d/`.

### Adding your own services

**Add or edit services** opens `~/.config/inference-panel/services.json`
(respecting `XDG_CONFIG_HOME`) and creates it as `{}` if missing. Map an ID to
an object. Fields merge over a preset with the same ID; `null` hides a preset.

```json
{
  "piper": {
    "name": "Piper", "kind": "tts", "port": "5005",
    "source": "~/Tools/piper-server",
    "repo": "https://github.com/example/piper-server",
    "setup": [["uv", "pip", "install", "--python", "{python}", "-r", "{root}/requirements.txt"]],
    "launch": ["{python}", "-m", "server", "--host", "127.0.0.1", "--port", "{port}"],
    "environment": {"CUDA_VISIBLE_DEVICES": "0"},
    "web_path": "/", "vram": 2, "note": "Fast local voices."
  },
  "comfy": {"port": "8190"},
  "haru": null
}
```

| Field | Meaning |
| --- | --- |
| `name`, `kind` | Display name; `image`, `3d`, `conversation` or `tts` |
| `port` | Loopback port, 1024–65535, as a string. `launch` must pass `{port}` |
| `source`, `env` | Checkout folder (relative paths sit beside this repository) and an optional variable that overrides it |
| `repo` | `https://` Git URL cloned by **Set up** when the folder is missing |
| `python` | uv venv Python version, default 3.12 |
| `setup` | Commands run after clone and venv creation, as argument lists |
| `launch` | Server command as an argument list. It must not bind `0.0.0.0` |
| `environment` | Extra variables for the service unit |
| `marker` | Files that must exist to count as installed (default: the launch executable) |
| `web_path`, `note`, `vram` | Browser path, card text and expected VRAM in GiB |
| `version_file`, `upgrade` | File with `__version__`, and whether **Upgrade** may `git pull` |
| `models` | Folders under `models/` offered by **Get models** |
| `host`, `node`, `weights`, `min_host_version`, `tools` | Add-ons: host service ID, custom node folder, `[url, relative path]` downloads, minimum host version and required programs |

Placeholders: `{root}` (checkout), `{python}` (its venv interpreter), `{bin}`
(the venv `bin` folder) and `{port}`. The panel only sends service IDs. Commands
come from this file and the presets, and every setup command is shown before it
runs. An invalid file shows its error in the panel footer.

### Memory meter

The header shows the chosen GPU's memory and RAM use. Home splits GPU memory
by panel-managed service, matching each process to its service's cgroup:
`nvidia-smi` lists the processes on an NVIDIA card, and an AMD card's are read
from each service process's DRM file descriptors (`/proc/<pid>/fdinfo`).
When no GPU can be read, only RAM appears and Home says why.

## Apps and backend updates

### Activity and usage

Open **Apps → Monitoring** or **Settings → Monitoring → Configure**. Agent
hooks and account queries start off. Each integration shows its changes before
you apply them. Use the same switch to remove it, or **Repair** if a managed
entry has gone missing. The panel preserves unrelated hooks. Turn integrations
off before moving the checkout, since hook commands use its absolute path.

- **Codex sessions** adds [lifecycle hooks](https://learn.chatgpt.com/docs/hooks)
  in `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`). Start Codex,
  run `/hooks` and review and trust the panel commands. Configured means the
  entries exist. Only actual events establish that the hooks are running.
- **Claude Code sessions** adds [event hooks](https://code.claude.com/docs/en/hooks)
  in `$CLAUDE_CONFIG_DIR/settings.json` (default `~/.claude/settings.json`).
  Restart Claude Code after changes. Hooks work in sessions started outside
  the panel when they use the same home and runtime directories.
- **OpenCode sessions** writes a plugin to
  `$XDG_CONFIG_HOME/opencode/plugins/inference-panel-monitor.js` (or
  `$OPENCODE_CONFIG_DIR/plugins`). It subscribes to OpenCode v2's server
  events (session status, errors, permission and question requests, tool
  starts) and forwards each one, without its contents, to the monitor.
  Restart OpenCode, including any background server, after changes. The panel
  refuses to replace a file there that it did not write. A subagent's
  approvals and questions show on its parent session.
- **Antigravity CLI sessions** adds one named hook, `inference-panel-monitor`, to
  `~/.gemini/config/hooks.json` ([hooks](https://antigravity.google/docs/hooks)).
  Start a new `agy` session and check `/hooks`. Antigravity has no event for
  an approval prompt or a session's end: a tool that has not finished after
  20 seconds shows **May need approval**, and a session disappears when its
  `agy` process exits. Its questions (the `ask_question` tool) show as
  **Awaiting input**.
- **Codex account limits** uses the signed-in
  [Codex app server](https://learn.chatgpt.com/docs/app-server) to read
  account limits every five minutes while QuickShell runs. Failed checks
  back off to 30 minutes. Refresh in Apps retries immediately.
- **Claude Code status line** reads [usage windows](https://code.claude.com/docs/en/statusline)
  when Claude Code supplies them. The wrapper passes original input to any
  existing command and preserves its output. Otherwise it prints remaining
  capacity. Refresh rereads the last local sample. Start a turn in Claude
  Code to get new data. Limits depend on account type and client version.

Each session shows its app and project, a state, what it is doing and for how
long. **Awaiting approval**, **Awaiting input** and **Error** rows are
highlighted. The line under the name gives the activity from the tool name
(for example *Running a command*, *Editing files* or *Using github* for an
MCP tool), what an approval is for (*Run a command*), why a turn failed
(*Rate limited*, *Context full*), the number of tool calls in the turn and
how long a finished turn took. Working counts from the start of the turn;
other states count from when they began. Hover the bar button for the same
summary per session.

Home shows up to three sessions and each provider's lowest remaining
percentage. Apps shows all reported windows. Samples older than ten minutes
are marked stale, and expired windows disappear. Warnings default to 20%
remaining and become critical at 5%. These are source-specific limits, not
estimates of remaining desktop chat messages.

On Wayland, desktop shortcuts focus a matching open window when available.
Session **Focus** uses Hyprland process ancestry to locate a unique host
window. It cannot select a terminal tab or tmux pane. **New** launches a new
session when the original window cannot be identified. Resolve approvals in
the original app. Only explicit input or permission events count toward the
bar badge. A later tool, turn or end event clears the alert. Sessions with no
events for an hour become unknown. Completed turns disappear after ten minutes
or when the session exits.

Monitoring preferences and any wrapped status command live in
`$XDG_CONFIG_HOME/inference-panel/monitor.json`. Session metadata and usage
live under `$XDG_RUNTIME_DIR/inference-panel/activity` (fallback
`~/.cache/inference-panel/activity`). The monitor keeps tool names but
discards prompt, tool input and output and transcript contents. Disable **Show project names** to omit folder names.
Run `python3 monitor.py snapshot` for local diagnostics without an account
request. The embedded button updates while closed. No extra daemon is needed.

### Extensions: MCP servers and skills

**Extensions** lists, read-only, the MCP servers and skills each installed
agent app can use, as a grid with one column per app. A dash means the app
does not have it; a lettered badge means apps set it up differently (apps
with the same letter share a setup). **Differences only** keeps the rows that
some app lacks or sets up differently. Hover a cell for where it comes from.

| App | MCP servers | Skill folders, in the order the app reads them |
| --- | --- | --- |
| Claude Code | `~/.claude.json` (user scope) and enabled plugins' `.mcp.json` | `~/.claude/skills` |
| Codex | `$CODEX_HOME/config.toml` | `~/.agents/skills`, `$CODEX_HOME/skills` |
| OpenCode | `opencode.json` (`mcp.servers`) | `opencode/skills`, `opencode/skill`, `~/.claude/skills`, `~/.agents/skills` |
| Antigravity CLI | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/skills`, `~/.gemini/antigravity-cli/skills`, `~/.gemini/skills` |
| Claude Desktop | `claude_desktop_config.json` | none |

A server shows its transport and its program and package, or its host.
Arguments, environment values, headers and URL paths are never shown; a
digest of them only tells setups apart. Skills compare by their `SKILL.md`,
and a link icon marks a symlinked folder. Project files, claude.ai connectors
and JSONC configurations are not read. The buttons under the grid open each
file or folder. Change servers and skills in the apps, then refresh.

### Launchers and updates

**Apps** lists installed shortcuts with their desktop icons (or an initial when
none is found). Codex, Antigravity and OpenCode install no icon of their own, so
the panel falls back to logos in `panel/icons` (Codex and Antigravity from the
MIT-licensed [Lobe Icons](https://github.com/lobehub/lobe-icons), OpenCode from
opencode.ai) when the icon theme has none. When a chat engine is listening, OpenCode offers **With <engine>**:
it runs Set up OpenCode for that engine and then opens OpenCode. Codex,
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

- llama.cpp compares the commit of an AUR `-git` package or a source build
  against upstream master on GitHub, and a Homebrew install against the
  formula's version. Update rebuilds the package with paru or yay, pulls and
  rebuilds the source build, or runs `brew upgrade`. Other packages, such as
  `-bin` ones, are updated with your package manager.
- Strata compares the local commit against the official GitHub main branch.
  Update runs `setup.sh --update --no-start`. Commit counts include development
  changes between releases.
- Muse compares its uv tool version with PyPI using Python's `packaging`
  module (`python-packaging` on Arch). Update runs `uv tool upgrade muse-inference`.

GitHub receives the installed commit IDs for comparisons. Unrecognized
installations require manual checks. Stop the server, choose **Update**,
review the command and choose **Run in terminal**. Refresh once it finishes.
No update is installed automatically.

## Adding a model

**Add model** on the Chat page takes what Hugging Face lets you copy: a model
ID such as `meta-models/Muse-Glimmer-1.5-30B`, a link, or `org/repo:Q4_K_M`
for one quantization. A plain name searches Hugging Face. The panel reads only
metadata (through the `hf` CLI), never weights.

1. It finds the model's base: a quantized repository leads to the model it was
   made from, and a fine-tune is noted with its original.
2. It lists install options by backend, fastest first:
   - **Strata**, from Strata's own catalog. Builds of the same model family
     are listed with Strata's recommendation and fit for this PC. A selected
     build shows its parts (trunk, PLE table, vision, draft layer) and which are
     already in Strata's data folder; setup downloads only what is missing.
     **Drafter** and **PLE table** pass `--drafter` and `--ple` to setup; the
     rest takes Strata's recommended answers (`--yes`). Strata does not list
     fine-tunes it has not prepared; for those it shows the original's builds.
   - **Muse**, from `muse-inference pull --list`, for matching checkpoints.
   - **llama.cpp**, from the most downloaded GGUF repository made from the
     model (Hugging Face's `base_model:quantized:` link). Each complete
     quantization shows its size and fit. **Best fit** puts quality first: the
     largest 4-bit-or-better quant that stays in VRAM, else a Q4_K_M/XL that
     fits across VRAM and RAM, else the largest of 3 bits or more that fits.
     A quant Strata also offers says so. Other popular repositories follow;
     click one to see its files. Strata-format repositories are left to the
     Strata catalog.
3. Only popular options show at first: Strata's recommended, installed and
   first few builds, the quants next to the best fit, and the three most
   downloaded plain repositories. **Show all** reveals the rest. Uncensored,
   abliterated and other behavior-changing fine-tunes are tagged **Modified**.
4. **Review install** shows the exact command, which runs in a terminal after
   you confirm. **Enter manually** opens the older form for a repository and
   file pattern, or a Strata family and size.

With an empty box, **Browse Strata's catalog** lists every family.

## Models page

**Models** lists what is on disk, grouped by the model it comes from, with
the disk's free space on top. It reads:

- Strata run configs (`strata-*.json`) and the files they use in Strata's
  data folder: pack, prepared trunk, PLE table, vision projector, draft layer,
  and the downloaded shards the trunk was prepared from;
- GGUF quants and Muse checkpoints in the Hugging Face cache, one entry per
  complete quant (shards together) or per Muse variant, plus the repository's
  other files and unfinished downloads;
- GGUF quants under `<org>/<repo>` folders from `hf download --local-dir`: the
  AI home's `models/`, the older `~/Models`, and model folders you add on
  **Storage**;
- weights in the model folders of image and 3D hosts such as ComfyUI.

Hugging Face caches link one real file from several places, and Strata
configs share files, so each real file is counted once. An entry says how much
it shares and with which models. Each entry shows:

- **Selected in** / **Running**: the Chat profile that uses it.
- **Worked here**: it reached Listening under the panel, or its log shows
  answers. The speed is the median decode speed of recent answers, from
  Strata's log or llama-server's journal.
- **Old revision**, **Incomplete**, **Unfinished**, **Modified**.
- Where it came from: repository and revision, or Strata.

**Use** selects the model on the Chat page. **Delete** previews an `rm`
command that lists only paths no other entry uses, all inside the model
folders. It refuses a model a running server uses, and an unfinished
download written to in the last hour. **Check updates** compares the
SHA-256 of each downloaded file with the repository's current one (Strata
manages its own files). **Update** downloads the changed files; the old
revision stays listed until you delete it, and Chat keeps the old path until
you select the new one.

The panel keeps a small state file, `~/.config/inference-panel/models.json`:
the base model behind each download confirmed in **Add model** (used for
grouping) and when each model last reached Listening. Update results are
cached in `~/.cache/inference-panel/model-updates.json`.

## Storage page

**Storage** lists every place AI engines, models and caches live on this PC,
so scattered folders can be found and managed from one page. It is a catalog:
nothing is moved. Each location shows its size, when it was last measured and
whether it is **In AI home** or **Elsewhere**.

The **AI home** is chosen on **Settings** (by default the folder that holds
this checkout). New installs and downloads go there:
image, 3D and voice services into `<AI home>/<Service>`, Hugging Face
downloads into `<AI home>/models`, and a new Strata checkout into
`<AI home>/Strata`. Existing installs keep working where they are: the panel
still uses `~/dev/Strata` when that checkout exists, still scans
`~/Models`, and still finds what is in an earlier AI home. The Hugging Face cache stays in `~/.cache/huggingface`.

The page finds by itself:

- **Models & downloads**: the Hugging Face cache, model download folders,
  the llama.cpp cache, Strata's data folder and each service's `models/`.
- **Engines & apps**: Strata checkouts (the one in use and others beside
  it), image, 3D and voice services, Strata's engine components, Hermes, the
  Muse CLI, and any other folder directly inside the AI home.
- **Package caches**: pip, uv and Triton.

**Add location** lists another folder: paste an absolute path and choose a
kind. A *Models & downloads* folder is also scanned on the **Models** page.
A location cannot be your whole home folder or overlap one already listed.
The list is saved in `~/.config/inference-panel/locations.json`. Remove takes
a folder off the list and never touches its files.

**Scan** measures every location with `du` and looks for duplicate model
files. A scan takes about half a minute on a few hundred gigabytes. Sizes are
cached in `~/.cache/inference-panel/storage.json`, and file hashes in
`hashes.json` beside it, so files that have not changed are not read again.

**Cleanup** suggests what can go. Every action previews a command and runs it
in a terminal only after you confirm:

- **Unfinished downloads**: Hugging Face partial files (`.incomplete`,
  `.downloadInProgress`) and `.part` files from service weight downloads,
  untouched for an hour or more. *Leftover* means the finished file is
  already there.
- **Duplicates**: model files of 256 MiB or more with identical contents,
  stored more than once (found by size, then SHA-256; Strata's `.done` and
  Hugging Face's download metadata supply known hashes). A copy that is
  inside something a model, pack or saved profile uses is never deleted:
  **Store once** replaces it with a btrfs or XFS reflink of the kept copy, so
  both paths keep working and the data is stored once. A copy nothing uses
  can be deleted. Both commands compare the files byte for byte (`cmp`)
  first and change nothing if they differ. A running server that uses the
  file blocks the change. Reflinked copies still show their full size in
  `du`; the free space on the disk is what grows.
- **Package caches**: **Clean** runs `pip cache purge`, `uv cache prune`
  (removes only entries nothing uses) or removes Triton's kernel cache.

## Installing engines and models

The built-in setup recipes follow the GPU and the way of installing chosen on
**Settings**; Strata and Muse target NVIDIA CUDA. Review a command before
choosing **Run in terminal**. Click **Refresh** after it
finishes. The panel never downloads weights just to check fit.

- **llama.cpp** installs one of three ways:
  - **AUR** (Arch and derivatives, with paru or yay): `llama.cpp-cuda-git` for
    NVIDIA, `llama.cpp-hip-git` for AMD, `llama.cpp-vulkan-git` for Intel and
    `llama.cpp-git` without a GPU.
  - **Homebrew**: the `llama.cpp` formula.
  - **Build from source**: clones llama.cpp into `<AI home>/llama.cpp` and
    builds `llama-server` with CMake, using CUDA when `nvcc` is installed, ROCm
    when `hipconfig` is, and Vulkan otherwise. Install Git, CMake and a C++
    compiler first.

  The panel finds `llama-server` on PATH, in `~/.local/bin` or in a source
  build. Update and removal follow how the found one was installed: the owning
  package, Homebrew, or the source checkout, which removal moves aside with a
  `.disabled` suffix. In **Enter manually** (from **Add model**), use **Hugging Face**
  to find a GGUF repository. Enter `owner/repository` and click **Check files**
  to query `hf models ls`, group shards and fill the file pattern. Estimates
  compare weight sizes with 80% of available RAM and the free VRAM of the
  chosen GPU. They exclude context, runtime overhead and architecture
  checks. Existing services reduce the reported free memory. Downloads go
  under the model download folder chosen on **Settings**. Browse also
  scans `~/Models`, model folders added on **Storage**, and the llama.cpp and
  Hugging Face caches.
- **[Strata](https://github.com/Niko1221/Strata)** uses `<AI home>/Strata`,
  or `~/dev/Strata` when that checkout exists (override with
  `STRATA_SOURCE`). Install clones it. Refresh and run Setup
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
git clone https://github.com/mttstwrt/llama.cpp-tray-icon.git && cd llama.cpp-tray-icon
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
  its own `strata_mcp.py` from it — default `<AI home>/Strata` or
  `~/dev/Strata`, override with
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
- `STRATA_SOURCE` — where the Strata checkout is (default `<AI home>/Strata`,
  or `~/dev/Strata` when that exists).
- `INFERENCE_HOME`, `INFERENCE_MODELS`, `INFERENCE_TERMINAL` — override the
  AI home, model download folder and terminal chosen on **Settings**.
- `llama-start.sh` binds the router to `127.0.0.1`. Set `LLAMA_ARG_HOST=0.0.0.0`
  (for example in `~/.config/environment.d/`) to reach it from other machines;
  with no `--api-key`, limit the port with a firewall.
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
