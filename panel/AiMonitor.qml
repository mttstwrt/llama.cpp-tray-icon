pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland

Item {
    id: m
    required property var ui
    readonly property var base: ["python3", "-I", ui.script.replace(/inference\.py$/, "monitor.py")]
    property var settings: ({})
    property var health: ({})
    property var localRows: []
    readonly property var sessions: localRows.concat(ui.network.sessions)
    property var usage: []
    property string editError
    property string readError
    readonly property string error: editError || readError
    property string checked
    property var pending: null
    property string note
    property int now: Math.floor(Date.now()/1000)
    readonly property bool busy: editor.running
    readonly property bool refreshing: provider.running
    readonly property int attention: sessions.filter(s => s.state.startsWith("Needs")).length
    readonly property int working: sessions.filter(s => s.state === "Working").length
    function count(state) { return sessions.filter(s => s.state === state).length }
    readonly property string summary: {
        let parts = [[count("Needs approval"), "awaiting approval"], [count("Needs input"), "awaiting input"],
                     [count("Error"), "failed"], [working, "working"], [count("Completed"), "done"]]
            .filter(p => p[0] > 0).map(p => p[0] + " " + p[1])
        return parts.length ? parts.join(" · ") : sessions.length ? "All sessions idle" : "No sessions"
    }
    readonly property string tooltip: summary +
        sessions.filter(s => !["Idle", "Unknown"].includes(s.state)).slice(0, 5).map(s => "\n" + name(s.app) +
            (s.project ? " · " + s.project : "") + " — " + label(s.state) + (s.detail ? ": " + s.detail : "") +
            " (" + elapsed(now - (s.state === "Working" ? s.started : s.since)) + ")").join("") +
        usage.map(u => "\n" + name(u.app) + " · " +
        (u.stale ? "No current limits" : u.windows.map(w => w.label + " " + w.remaining + "% left").join(", "))).join("")
    readonly property bool hypr: !!Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE")
    readonly property var aliases: ({
        chatgpt: ["chatgpt", "com.openai.chat", "codex", "com.openai.codex"],
        claude: ["claude", "claude-desktop", "com.anthropic.claude"],
        "antigravity-desktop": ["antigravity", "antigravity.desktop"],
        t3: ["t3code", "t3-code", "t3code-nightly", "t3 code", "com.t3tools.t3code"]
    })
    readonly property var agents: ({codex: "Codex", claude: "Claude Code", opencode: "OpenCode", antigravity: "Antigravity CLI"})
    function name(app) { return agents[app] || app }
    // The Apps registry ID that launches each monitored agent.
    function appId(app) { return app === "claude" ? "claude-code" : app }
    function label(state) {
        return ({"Needs approval": "Awaiting approval", "Needs input": "Awaiting input", "Completed": "Done",
                 "Unknown": "No recent events"})[state] || state
    }
    function tone(state) {
        return state.startsWith("Needs") ? AiStyle.warn : state === "Error" ? AiStyle.danger
            : state === "Working" ? AiStyle.accent : state === "Completed" ? "#4ca678" : AiStyle.outline
    }
    function glyph(state) {
        return ({"Needs approval": "pan_tool", "Needs input": "question_answer", "Error": "error",
                 "Working": "autorenew", "Completed": "check_circle", "Idle": "pause_circle_outline"})[state] || "more_horiz"
    }
    // A line under the session name: what it is doing, how far it got, and the model.
    function describe(row, withModel) {
        let parts = []
        if (row.detail) parts.push(row.detail)
        if (row.hint) parts.push(row.hint)
        if (row.state === "Completed" && row.since > row.started) parts.push("took " + elapsed(row.since - row.started))
        if (row.tools && ["Working", "Completed"].includes(row.state))
            parts.push(row.tools + (row.tools === 1 ? " tool call" : " tool calls"))
        if (withModel && row.model) parts.push(row.model)
        let text = parts.join(" · ")
        return text.charAt(0).toUpperCase() + text.slice(1)
    }
    // Working counts from the start of the turn; every other state from when it began.
    function age(row) {
        let seconds = now - (row.state === "Working" ? row.started : row.since || row.updated)
        return ["Completed", "Idle", "Unknown", "Error"].includes(row.state) ? elapsed(seconds) + " ago" : elapsed(seconds)
    }
    function windowFor(id) {
        if (!settings.windows || !aliases[id]) return null
        return ToplevelManager.toplevels.values.find(w => aliases[id].includes(w.appId.toLowerCase())) || null
    }
    function sessionWindow(row) {
        if (!settings.windows || !hypr) return null
        for (let pid of row.pids) {
            const matches = Hyprland.toplevels.values.filter(w => w.wayland && w.lastIpcObject.pid === pid)
            if (matches.length) return matches.length === 1 ? matches[0].wayland : null
        }
        return null
    }
    function open(id, target) {
        if (target) { target.activate(); ui.dismissed() }
        else ui.request("launch-app", {id: id})
    }
    function elapsed(seconds) {
        let mins = Math.floor(Math.max(0, seconds)/60)
        return mins < 1 ? "<1m" : mins < 60 ? mins+"m" : Math.floor(mins/60)+"h "+mins%60+"m"
    }
    onSessionsChanged: if (hypr && settings.windows && sessions.length) Hyprland.refreshToplevels()
    function load() {
        now = Math.floor(Date.now()/1000)
        if (!reader.running) reader.running = true
    }
    function refresh(force) {
        checked = force ? "Checking…" : checked
        load()
        if (settings.codexUsage && !provider.running) {
            provider.command = base.concat(force ? ["refresh", "--force"] : ["refresh"])
            provider.running = true
        }
    }
    function review(key, value) {
        if (busy) return
        note = ""
        pending = {key: key, value: value}
        let display = ["windows", "projects", "badge", "home", "warning"].includes(key)
        editor.command = base.concat([display ? "display" : "preview", JSON.stringify(pending)])
        editor.running = true
    }
    function apply() {
        if (busy || !pending || !pending.revision) return
        editor.command = base.concat(["apply", JSON.stringify(pending)])
        editor.running = true
    }
    Timer {
        running: true; triggeredOnStart: true; repeat: true
        interval: m.ui.visible ? 3000 : 15000
        onTriggered: m.load()
    }
    Timer {
        running: !!m.settings.codexUsage
        repeat: true; triggeredOnStart: true; interval: 60000
        onTriggered: m.refresh(false)
    }
    FileView {
        path: m.settings.codex || m.settings.claude || m.settings.opencode || m.settings.antigravity || m.settings.claudeUsage
            ? (Quickshell.env("XDG_RUNTIME_DIR") || Quickshell.env("HOME") + "/.cache") + "/inference-panel/activity/changed" : ""
        watchChanges: true; printErrors: false
        onFileChanged: { reload(); debounce.restart() }
    }
    Timer { id: debounce; interval: 150; onTriggered: m.load() }
    Process {
        id: reader
        command: m.base.concat(["snapshot"])
        stdout: SplitParser {
            onRead: line => {
                let data = JSON.parse(line)
                m.readError = data.error || ""
                if (data.error) { m.localRows = []; m.usage = []; return }
                if (m.checked === "Checking…" && !m.refreshing)
                    m.checked = "Configuration checked at " + Qt.formatTime(new Date(), "h:mm:ss AP")
                for (let key of ["settings", "sessions", "health", "usage"])
                    if (JSON.stringify(m[key === "sessions" ? "localRows" : key]) !== JSON.stringify(data[key]))
                        m[key === "sessions" ? "localRows" : key] = data[key]
            }
        }
        onExited: (code, status) => {
            if (code !== 0 && !m.readError) {
                m.readError = "Activity monitor unavailable"
                m.localRows = []
                m.usage = []
            }
        }
    }
    Process {
        id: provider
        onExited: m.load()
    }
    Process {
        id: editor
        stdout: SplitParser {
            onRead: line => {
                let data = JSON.parse(line)
                m.editError = data.error || ""
                if (data.revision) {
                    m.pending = Object.assign({}, m.pending, {revision: data.revision})
                    m.note = data.note
                } else {
                    m.pending = null
                    m.note = ""
                    m.load()
                }
            }
        }
    }
}
