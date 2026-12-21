# Connect a homelab

The desktop polls services over HTTPS. Providers and agents keep working when
the desktop sleeps. Leaving Servers empty makes no remote requests.

## On the desktop

Open **Settings → Servers → Add API**. Give each API a unique ID such as
`research`, `dev` or `gpu`. Reuse an environment name for APIs that belong
together. Use the same host group on containers sharing a physical GPU.
The header selects a specific environment, this PC or all locations. Home
combines activity and status. Choose a remote environment for its Chat,
Models or Apps view. Settings and Backends manage the desktop.

| Type | Address to enter | What the panel can do |
| --- | --- | --- |
| hermes | Gateway API root, optionally ending in `/p/research` | Read health, recent session metadata and scheduled jobs. Open the separately configured Webapp. |
| inference | OpenAI-compatible base ending in `/v1` | Read models, offer this provider to local clients |
| router | llama.cpp router root | List models, explicitly load or unload when enabled |
| companion | Root of the API described below | Read activity and optional GPU metrics, control allowed services, inspect logs and configure allowed clients |

The optional web address opens in the desktop browser. Use an authenticated
Webapp URL without a sign-in token. The web interface and Hermes API use
different listeners and credentials. Register each named profile with its own
API key. See the [Hermes API guide](https://hermesagent.com/docs/user-guide/features/api-server)
and [Webapp authentication](https://hermesagent.com/docs/user-guide/features/webapp-auth).
Local Hermes profiles with a config file also appear in Hermes with an Open CLI
action. Register the local gateway API for health and jobs.

Install `secret-tool` from libsecret and unlock the desktop keyring for bearer
tokens. The panel saves metadata in `$XDG_CONFIG_HOME/inference-panel/servers.json`
and delegates credential storage to Secret Service. Blank tokens on edit retain
the stored credential. Remove and re-add to change an API address or ID.
Remote URLs require HTTPS. Loopback HTTP is allowed for local endpoints.
Use a trusted private CA file if needed. No redirects are followed.

Save, then use **Test**. Each connection refreshes independently every five
seconds while visible and 30 seconds while hidden, backing off to two minutes
on failure. Unreachable sources lose live controls and badges. Last seen is
kept in memory. Native Hermes session history alone does not prove an agent
is working. Use the observer below for activity and usage across channels.

## On each managed environment

The companion is optional. Run one instance as the agent's user in the same
network and filesystem environment as the clients it represents. Use a separate
instance on a model server for its own services. Start with a private JSON file
containing only the scopes needed, for example:

```json
{"tokens":{"PANEL_VIEW_TOKEN":["read"]},"hardware":true}
```

The [full example](companion.example.json) shows independent client and service
entries. Delete unused entries and replace sample paths, unit names, URLs and
keys. Token names are environment variable names. Supply unique random values
of at least 32 characters, for example from `openssl rand -hex 32`, using your
service's secret store. Keep policy, environment and backup files private.
Never put token values in command arguments or URLs.

Run from a checkout in the target environment with Python 3.9+.
Install PyYAML 6 for Hermes configuration. Neither QuickShell nor the tray is
required.

```sh
python3 companion.py ~/.config/inference-panel/companion.json
```

By default the listener is `127.0.0.1:9741`. Put it behind a trusted HTTPS
reverse proxy on the same machine that forwards Authorization, limits request
sizes and rates, and does not log bodies or credentials. Keep access on the
private network. For direct TLS configure `bind`, `cert` and `key` with the
host address, certificate chain file and private key file. The companion
refuses to listen outside IPv4 loopback without TLS.

* **Linux service** — [inference-companion.service](inference-companion.service)
  targets a checkout in `~/.local/share/inference-panel`. Adjust both paths for
  other locations. Put the unit in `~/.config/systemd/user/`, set the referenced
  environment file to mode 600 and run `systemctl --user daemon-reload` and
  `systemctl --user enable --now inference-companion`. Use a persistent user
  session for unattended operation.
* **Containers** — run the Python command as a separate supervised process
  inside the agent container for access to its runtime, hooks and supervisor.
  Alternatively build the [minimal client image](Containerfile) from the checkout
  root with `podman build -f deploy/Containerfile -t inference-companion .`.
  Share the client network namespace, credentials and relevant configuration
  directories. Mount the policy read-only at `/etc/panel/companion.json`.
  Match the client UID and home. Atomic updates require a writable parent
  directory. This minimal image has no systemd, s6 or inference binaries.
  It supports provider configuration and observer data. For process-based
  monitors use the same PID namespace, runtime path and monitoring configuration.
  Never mount the container engine socket.

### Permissions and services

Each bearer token requires `read`. Add `manage` for service actions, `logs`
for explicitly enabled service logs, and `configure` for client tests, previews,
apply and rollback. The desktop also requires opt-in for management and client
configuration. Native service keys may grant broader rights upstream.

Each entry in `services` names a trusted target. The following examples are
alternatives for the corresponding environment.

```json
{
  "gateway": {"kind":"hermes","s6":"/run/hermes-service/gateway-default","logs":true,"log_file":"/home/agent/.hermes/logs/gateway.log"},
  "image": {"kind":"image","unit":"comfy.service"},
  "chat": {"kind":"chat","backend":"llama","provider":"gpu","models":{"Qwen":"/srv/models/qwen.gguf"}}
}
```

Verify the actual supervised directory for s6. The companion must remain alive
during gateway restarts. A shared gateway affects all profiles it serves.
An explicit `unit` operates on a systemd user service. A `backend` uses the
existing panel controller, its saved settings and ownership checks in a full
checkout with a systemd user bus. Model aliases map to preinstalled files.
A switch may interrupt requests. Inspect the refreshed state and logs after
a change. A listening socket alone cannot establish model readiness.
Router loads may evict other models depending on the server's settings.

Logs are opt-in per service. The panel requests up to 100 recent lines and
filters common secret patterns. Enable only for logs safe for operators to
read. Filtering cannot catch every sensitive value.

### Connect clients

1. For local clients, register an inference or router API and check **Offer to
   local clients**. For remote clients, set `clients` and `providers` in the
   companion policy and enable **Allow client configuration** for that companion.
2. Use the same provider ID, such as `gpu`, across the panel and companion
   policies. Use the provider's client-visible base URL including `/v1` in
   each policy. An optional `ca` path applies to the companion's probe. Install
   appropriate trust roots for the client itself.
3. Set the named `key_env` in both the companion and the client runtime.
   Local probes inherit QuickShell's environment. These are separate from
   desktop monitoring credentials. Hermes needs a named key variable. If the
   server ignores authentication use a dedicated placeholder value.
4. Under **Connections → Change**, choose provider and model. **Test** reads
   the model list from that client environment. **Test inference** sends a
   short completion after confirmation and may incur charges. Load unavailable
   models separately. **Review** checks availability again and shows the
   client-specific address and proposed default.
5. **Confirm** writes OpenCode v2 JSON or Hermes YAML beside a private
   `.panel-backup` file. YAML formatting and comments are lost on rewrite.
   **Restore** reverts the last panel change if the file has not been edited
   since. Symlinks and OpenCode JSONC are refused. Restart the relevant gateway
   or start a new client session to pick up changes. Verify the active model
   in the client, since session and project overrides can take precedence.

Configured client warnings reflect panel-managed provider IDs reported by
available clients. They cannot detect every consumer or active request.
There is no automatic routing or cloud fallback.

### Optional Hermes observer

Copy [plugin.yaml](plugin.yaml) and [hermes_observer.py](../hermes_observer.py)
as `plugin.yaml` and `__init__.py` into the selected profile's
`plugins/inference-panel/` directory. Set `INFERENCE_OBSERVER` in the Hermes
runtime to an absolute SQLite file in a private directory. Set `observer` in
the companion JSON to the same file. Enable the plugin in that profile with
`hermes plugins enable inference-panel`, review its hooks and restart Hermes.
See [Hermes plugins](https://hermesagent.com/docs/user-guide/features/plugins).
Use the existing [agent monitoring setup](../README.md#activity-and-usage)
inside the dev environment for other agents.

The plugin records hashed session identifiers, profile, model, timestamps,
states and reported counters. The panel shows a rolling 24 hours of usage,
and costs only when reported for every counted request. Events older than a
day are purged on new writes. It does not record prompts, responses or tool
arguments. Disable the plugin and remove the observer setting to stop collection.
