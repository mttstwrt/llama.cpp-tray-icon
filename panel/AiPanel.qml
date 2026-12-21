pragma ComponentBehavior: Bound
import Quickshell.Io
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The AI control panel card. Hosts supply `script` (absolute path to
// inference.py), optionally a `theme` color map, and handle dismissed().
Rectangle {
    id: win
    required property string script
    signal dismissed()
    // The bar supplies its live Theme singleton. Other hosts may pass a
    // Material color map or leave it empty to follow the Qt application palette.
    property var theme: ({})
    Binding { target: AiStyle; property: "theme"; value: win.theme }
    implicitWidth: 800
    implicitHeight: 660
    radius: 24
    color: AiStyle.background
    border.color: AiStyle.line

    readonly property var base: ["python3", script]
    readonly property var pages: [
        {id: "home", label: "Home", glyph: "space_dashboard"},
        {id: "chat", label: "Chat", glyph: "chat"},
        {id: "models", label: "Models", glyph: "inventory_2"},
        {id: "storage", label: "Storage", glyph: "storage"},
        {id: "image", label: "Image", glyph: "image", kinds: ["image"]},
        {id: "3d", label: "3D", glyph: "view_in_ar", kinds: ["3d"]},
        {id: "voice", label: "Voice", glyph: "graphic_eq", kinds: ["conversation", "tts"]},
        {id: "apps", label: "Apps", glyph: "apps"},
        {id: "extensions", label: "Extensions", glyph: "extension"},
        {id: "hermes", label: "Hermes", glyph: "smart_toy"},
        {id: "connections", label: "Connections", glyph: "cable"},
        {id: "servers", label: "Servers", glyph: "lan"}
    ]
    readonly property var footers: ({
        home: "Click a card for details. Start uses each service's saved settings.",
        chat: "Save keeps your edits. Start or restart applies them together.",
        models: "Sizes count each shared file once. Delete keeps files another model uses.",
        storage: "Nothing moves. Cleanups run in a terminal after you review the command.",
        image: "Services bind to 127.0.0.1. Refresh after a setup terminal finishes.",
        "3d": "Stop the host before installing add-ons. Refresh after setup.",
        voice: "Services bind to 127.0.0.1. Refresh after a setup terminal finishes.",
        apps: "Refresh to find newly installed apps.",
        extensions: "Read-only. Change servers and skills in each app, then refresh.",
        settings: "Environment variables override these. Saved changes apply to the next action."
    })
    property string page: "home"
    readonly property AiNetwork network: AiNetwork { ui: win }
    readonly property bool remotePage: ["servers","connections","hermes"].includes(page) ||
        (network.remote && !["settings","backends"].includes(page))
    function showServer(name, target) { network.location = name; go(target || "servers") }
    readonly property AiMonitor monitor: AiMonitor { ui: win }
    property var db: null
    property var serverStates: ({})
    property var usage: ({})
    property string key: "strata"
    property var draft: ({})
    readonly property var current: serverStates[key] || ({})
    property string message: ""
    property bool failed: false
    property var pending: null
    property string operation
    property var suggestions: ({rows: [], note: ""})
    property var found: ({})
    property var library: ({})
    property var storage: ({})
    property var extensions: ({})
    property string storageNote
    property var preferences: ({})
    property string preferencesNote
    property string afterJob
    property string confirmNote
    readonly property bool busy: job.running
    property string targetKey
    property var jobData: ({})
    property var drafts: ({})
    readonly property bool hasEngines: !!db && db.installed.length > 0
    property var updates: ({})
    property var hint: ({})
    readonly property bool checking: checker.running
    readonly property string activeChat: db ? db.installed.find(k => (serverStates[k] || {}).owned) || key : key
    readonly property string listeningChat: db ? db.installed.find(k => (serverStates[k] || {}).owned
                                                                   && serverStates[k].state === "Listening") || "" : ""
    readonly property string lastCheck: {
        let checked = Object.values(updates).map(item => item.checked || 0)
        let latest = Math.max(0, ...checked)
        return latest ? Qt.formatDateTime(new Date(latest * 1000), "ddd h:mm AP") : ""
    }
    readonly property int updateCount: Object.values(updates).filter(item => item.available).length
    readonly property string tokenSummary: hint.capacity ? hint.capacity : (key === "muse" ? "Serving preset " : "Model max ") + label(hint.maximum)
        + (hint.fit != null ? "  ·  Est. KV fit " + (hint.fit ? Math.floor(hint.fit / 1024) + "K" : "below 1K") : "")
        + (hint.gpu ? "  ·  " + hint.gpu + " GiB VRAM free" : "  ·  VRAM unknown")

    // Navigation
    function go(name) {
        if (["settings","backends"].includes(name)) network.location = "All locations"
        page = name
        message = ""
        remember.restart()
        if (remotePage) return
        if (name === "models") loadLibrary()
        if (name === "storage") loadStorage()
        if (name === "settings") loadPreferences()
        if (name === "extensions") loadExtensions()
    }
    function loadExtensions() {
        if (job.running) afterJob = "extensions"
        else request("extensions")
    }
    function showMonitoring() { go("settings"); settingsView.showMonitoring() }
    function loadPreferences() {
        if (job.running) afterJob = "preferences"
        else request("preferences")
    }
    function loadStorage() {
        if (job.running) afterJob = "storage"
        else request("storage")
    }
    function scanStorage() { request("storage-scan") }
    function openLocations() {
        locationPath.text = ""
        locationName.text = ""
        locations.kind = "models"
        locations.open()
    }
    function removeLocation(row) { request("location-remove", {id: row.id}) }
    function reviewCleanup(item) {
        confirmNote = item.detail + (item.size > 0 ? " Frees " + gb(item.size) + "." : "")
        pending = {kind: "cleanup", name: item.id, danger: item.action === "delete"}
        request("preview", pending, key)
    }
    function reviewClean(row) {
        confirmNote = row.name + ": " + row.note + (row.size ? " Uses " + gb(row.size) + " now." : "")
        pending = {kind: "clean", name: row.id, danger: true}
        request("preview", pending, key)
    }
    function loadLibrary() {
        if (job.running) afterJob = "library"
        else request("library")
    }
    function gb(bytes) {
        let v = (bytes || 0) / 1e9
        return v >= 100 ? Math.round(v) + " GB" : v.toFixed(1) + " GB"
    }
    function useModel(entry) {
        selectBackend(entry.backend)
        pickModel(entry.use)
        go("chat")
        message = "Selected " + entry.title + ". Save or Start to use it."
    }
    function reviewModel(kind, entry) {
        confirmNote = kind === "delete"
            ? "Deletes up to " + gb(entry.size - entry.shared) + " from " + entry.title
                + (entry.shared > 0 ? ". Files shared with " + entry.shared_with.join(", ") + " stay." : ".")
                + (entry.used_by.length ? " It is selected in " + entry.used_by.map(k => serviceName(k)).join(", ") + "." : "")
            : "Downloads the changed files of " + entry.title + ". The old revision stays until you delete it."
        pending = {kind: kind, name: entry.id}
        request("preview", pending, key)
    }
    function checkModelUpdates() {
        message = "Checking Hugging Face…"
        request("model-updates")
    }
    function pageFor(kind) {
        return pages.find(p => (p.kinds || []).includes(kind)).id
    }
    function pageStatus(name) {
        if (!db) return ""
        let spec = pages.find(p => p.id === name)
        let keys = name === "chat" ? db.installed
            : spec && spec.kinds ? services(spec.kinds).filter(s => !s.host).map(s => s.id) : []
        let states = keys.map(k => serverStates[k] || {})
        if (states.some(s => s.owned && s.state === "Listening")) return "Listening"
        if (states.some(s => s.owned)) return "Starting"
        if (states.some(s => s.state === "Failed")) return "Failed"
        return ""
    }
    function services(kinds) { return db ? db.services.filter(s => kinds.includes(s.kind)) : [] }
    function serviceName(id) {
        if (db && db.names[id]) return db.names[id]
        let spec = db ? db.services.find(s => s.id === id) : null
        return spec ? spec.name : id
    }
    function openUrl(url) {
        failed = !Qt.openUrlExternally(url)
        message = failed ? "Could not open the browser." : ""
    }

    // Updates
    function checkUpdates(force = false) {
        if (checker.running) return
        checker.command = base.concat(["updates", "strata", JSON.stringify({force: force})])
        checker.running = true
    }
    Timer {
        interval: 60 * 60 * 1000
        running: true; repeat: true; triggeredOnStart: true
        onTriggered: win.checkUpdates()
    }
    Process {
        id: checker
        stdout: SplitParser {
            onRead: line => {
                let reply = JSON.parse(line)
                if (reply.result) win.updates = reply.result
                else { win.failed = true; win.message = reply.error }
            }
        }
    }

    // Chat profile editing
    function label(n) {
        if (!n) return "Unknown"
        if (n === 1048576) return "1M"
        return n % 1024 === 0 ? (n / 1024) + "K" : Number(n).toLocaleString(Qt.locale(), "f", 0)
    }
    function measure() {
        if (!db || !visible || page !== "chat") return
        if (probe.running) { delay.restart(); return }
        probe.input = JSON.stringify(draft)
        probe.backend = key
        probe.command = base.concat(["guidance", key, probe.input])
        probe.running = true
    }
    // Keep the last plan on screen while a changed draft is measured again.
    onDraftChanged: delay.restart()
    onPageChanged: if (page === "chat") delay.restart()
    Timer { id: delay; interval: 220; onTriggered: win.measure() }
    Timer { interval: 10000; repeat: true; running: win.visible && win.page === "chat"; onTriggered: win.measure() }
    Process {
        id: probe
        property string input
        property string backend
        stdout: SplitParser {
            onRead: line => {
                if (probe.backend === win.key && probe.input === JSON.stringify(win.draft))
                    win.hint = JSON.parse(line).result || {}
            }
        }
    }
    function applyAuto() {
        if (!hint.auto) return
        draft = Object.assign({}, draft, {context: hint.auto.context, resident: hint.auto.resident})
        failed = false
        message = "Auto: " + hint.auto.note + " Start or apply to use it."
    }
    function pickModel(path) {
        hint = {}
        let inherited = key === "strata" ? {context: "", resident: "", reserve: ""} : {}
        draft = Object.assign({}, draft, inherited, {model: path})
    }
    function typedModel(path) {
        edit("model", path)
        if (key === "strata") draft = Object.assign({}, draft, {context: "", resident: "", reserve: ""})
    }
    function edit(field, value) {
        let next = Object.assign({}, draft)
        next[field] = value
        draft = next
        message = ""
    }
    function selectBackend(k) {
        if (draft.model !== undefined) drafts[key] = draft
        key = k
        hint = {}
        draft = Object.assign({}, drafts[k] || db.profiles[k])
        message = ""
    }
    function chooseTokens(field) { tokens.choose(field) }
    function openPicker() { picker.open() }
    function openFinder() {
        finderSheet.open()
        finderView.reset()
    }
    function closeFinder() { finderSheet.close() }
    function count(n) {
        n = n || 0
        return n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? Math.round(n / 1e3) + "K" : String(n)
    }
    function reviewInstall(row, options) {
        if (!row) return
        confirmNote = ""
        pending = {kind: "pull", name: row.name, variant: row.variant, folder: "",
                   base: found.model ? found.model.root : "",
                   ple: row.backend === "strata" ? options.ple : "", drafter: row.backend === "strata" ? options.drafter : ""}
        request("preview", pending, row.backend)
    }
    function openPull(target) {
        pull.target = target
        download.text = target === "muse" ? "glimmer_1_5" : ""
        variant.text = ""
        pull.folder = pull.spec && pull.spec.models ? pull.spec.models[0] : ""
        pull.open()
    }

    // Commands
    function request(op, data = {}, backend = key) {
        if (job.running) return
        operation = op
        targetKey = backend
        jobData = data
        message = ""
        job.command = base.concat([op, backend, JSON.stringify(data)])
        job.running = true
    }
    function review(kind, backend = key) {
        pending = {kind: kind, name: download.text.trim(), variant: variant.text.trim(), folder: pull.folder}
        confirmNote = ""
        request("preview", pending, backend)
    }
    function refresh() {
        if (!poll.running) poll.running = true
        if (!meter.running) meter.running = true
    }
    Component.onCompleted: if (visible) { request("catalog"); refresh() }
    onVisibleChanged: {
        if (visible) {
            monitor.load()
            if (network.rows.length) network.refresh()
            if (!db) request("catalog")
            refresh()
            delay.restart()
            forceActiveFocus()
        } else { remoteView.closeSheets(); tokens.close(); picker.close(); confirm.close(); choices.close(); pull.close(); finderSheet.close(); locations.close() }
    }
    Shortcut {
        sequence: "Escape"
        enabled: win.visible && !tokens.visible && !confirm.visible && !picker.visible && !choices.visible && !pull.visible
            && !finderSheet.visible && !locations.visible && !remoteView.sheetOpen
        onActivated: win.page === "home" ? win.dismissed() : win.go("home")
    }
    Timer { interval: 3500; running: win.visible; repeat: true; onTriggered: win.refresh() }
    Timer {
        id: remember
        interval: 600
        onTriggered: if (!saver.running) {
            saver.command = win.base.concat(["ui", "strata", JSON.stringify({page: win.page})])
            saver.running = true
        }
    }
    Process { id: saver }
    Process {
        id: meter
        command: win.base.concat(["usage"])
        stdout: SplitParser { onRead: line => { win.usage = JSON.parse(line).result || {} } }
    }
    Process {
        id: poll
        command: win.base.concat(["status"])
        stdout: SplitParser {
            onRead: line => {
                let data = JSON.parse(line)
                if (data.result) win.serverStates = data.result
                else { win.failed = true; win.message = data.error }
            }
        }
    }
    Process {
        id: job
        onRunningChanged: if (!running && win.afterJob !== "") {
            let next = win.afterJob
            win.afterJob = ""
            win.request(next)
        }
        stdout: SplitParser {
            onRead: line => {
                let reply = JSON.parse(line)
                win.failed = !!reply.error
                if (reply.error) { win.message = reply.error; return }
                let result = reply.result
                if (win.operation === "catalog") {
                    let first = !win.db
                    let selected = win.db && result.installed.includes(win.key) ? win.key : result.selected
                    win.db = result
                    win.selectBackend(selected)
                    if (first && win.pages.concat([{id: "backends"}, {id: "settings"}]).some(p => p.id === result.page)) win.page = result.page
                    win.checkUpdates()
                    if (first && win.page === "models") win.afterJob = "library"
                    if (first && win.page === "storage") win.afterJob = "storage"
                    if (first && win.page === "extensions") win.afterJob = "extensions"
                    if (first && win.page === "settings" || win.preferencesNote) win.afterJob = "preferences"
                } else if (win.operation === "preferences") {
                    win.preferences = result
                    if (win.preferencesNote) { win.message = win.preferencesNote; win.preferencesNote = "" }
                } else if (win.operation === "preferences-save") {
                    // Paths changed: reload the model lists, then the page, then show the note.
                    win.preferencesNote = result
                    win.library = ({})
                    win.storage = ({})
                    win.afterJob = "catalog"
                } else if (win.operation === "extensions") {
                    win.extensions = result
                } else if (win.operation === "resolve") {
                    win.found = result
                } else if (win.operation === "library") {
                    win.library = result
                } else if (win.operation === "storage") {
                    win.storage = result
                    if (win.storageNote) { win.message = win.storageNote; win.storageNote = "" }
                } else if (["storage-scan", "location-add", "location-remove"].includes(win.operation)) {
                    win.storageNote = result
                    win.afterJob = "storage"
                } else if (win.operation === "model-updates") {
                    win.message = result
                    win.afterJob = "library"
                } else if (win.operation === "discover") {
                    win.suggestions = result
                    if (win.visible) choices.open()
                } else if (win.operation === "preview") {
                    win.pending.confirmed = result
                    preview.text = result
                    if (win.visible) confirm.open()
                } else if (win.operation === "services-file") {
                    win.openUrl("file://" + result)
                    if (!win.failed) win.message = "Opened " + result + ". Refresh after saving."
                } else {
                    if (win.db && win.db.names[win.targetKey] && ["save", "start", "restart"].includes(win.operation))
                        win.db.profiles[win.targetKey] = Object.assign({}, win.jobData)
                    win.message = result
                    win.refresh()
                }
            }
        }
        stderr: SplitParser { onRead: line => { win.message = line; win.failed = true } }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 14

        RowLayout {
            spacing: 12
            Row {
                spacing: 3
                Repeater {
                    model: [10, 21, 30, 16, 23]
                    Rectangle {
                        required property int modelData
                        y: (30 - height) / 2; width: 4; radius: 2
                        height: modelData; color: AiStyle.accent
                    }
                }
            }
            AiText { text: "AI control panel"; font.pixelSize: 22; font.weight: Font.Bold }
            Item { Layout.fillWidth: true }
            ComboBox {
                visible: win.network.rows.length > 0
                Layout.preferredWidth: 166
                Accessible.name: "Environment"
                model: win.network.locations
                currentIndex: model.indexOf(win.network.location)
                onActivated: index => {
                    win.network.location = model[index]
                    win.go(["settings","backends"].includes(win.page) ? "home" : win.page)
                }
            }
            AiMeter {
                Layout.preferredWidth: 170
                Layout.fillWidth: false
                visible: !win.network.remote && !!win.usage.gpu
                label: "GPU"
                used: win.usage.gpu ? win.usage.gpu.used : 0
                total: win.usage.gpu ? win.usage.gpu.total : 0
            }
            AiMeter {
                Layout.preferredWidth: 170
                Layout.fillWidth: false
                visible: !win.network.rows.length && !!win.usage.ram
                label: "RAM"
                used: win.usage.ram ? win.usage.ram.used : 0
                total: win.usage.ram ? win.usage.ram.total : 0
            }
            AiAction {
                glyph: "refresh"; fallback: "⟳"; quiet: true; tip: "Refresh"
                enabled: !job.running
                onClicked: {
                    win.network.refresh(); win.request("catalog"); win.refresh()
                    if (win.remotePage) return
                    if (win.page === "models") win.afterJob = "library"
                    if (win.page === "storage") win.afterJob = "storage"
                    if (win.page === "extensions") win.afterJob = "extensions"
                }
            }
            AiAction { glyph: "close"; fallback: "×"; quiet: true; tip: "Hide panel"; onClicked: win.dismissed() }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 18

            ColumnLayout {
                Layout.preferredWidth: 156
                Layout.minimumWidth: 156
                Layout.maximumWidth: 156
                Layout.fillHeight: true
                spacing: 4
                Repeater {
                    model: win.pages
                    AiNavItem {
                        required property var modelData
                        visible: modelData.id === "hermes" ? win.network.hermes || selected :
                            modelData.id === "servers" ? win.network.rows.length > 0 || selected :
                            modelData.id === "connections" ? win.network.clients.some(c => c.providers.length || c.rollback) || selected : true
                        implicitHeight: win.network.rows.length || win.network.hermes ? 33 : 40
                        text: modelData.label
                        glyph: modelData.glyph
                        selected: win.page === modelData.id
                        status: win.network.remote ? "" : win.pageStatus(modelData.id)
                        badge: modelData.id === "apps" && win.monitor.attention ? String(win.monitor.attention) : ""
                        onClicked: win.go(modelData.id)
                    }
                }
                Item { Layout.fillHeight: true }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: AiStyle.line }
                AiNavItem {
                    text: "Backends"
                    glyph: "dns"
                    selected: win.page === "backends"
                    badge: win.updateCount ? String(win.updateCount) : ""
                    onClicked: win.go("backends")
                }
                AiNavItem {
                    text: "Settings"
                    glyph: "settings"
                    selected: win.page === "settings"
                    onClicked: win.go("settings")
                }
            }

            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 0
                readonly property var localPages: win.pages.map(p => p.id).filter(id => !["hermes","connections","servers"].includes(id)).concat(["backends", "settings"])
                currentIndex: win.remotePage ? localPages.length : localPages.indexOf(win.page)
                enabled: !!win.db && !job.running
                AiHome { ui: win }
                AiChat { ui: win }
                AiModels { ui: win }
                AiStorage { ui: win }
                AiServices { ui: win; kinds: ["image"] }
                AiServices { ui: win; kinds: ["3d"] }
                AiServices { ui: win; kinds: ["conversation", "tts"] }
                AiApps { ui: win }
                AiExtensions { ui: win }
                AiBackends { ui: win }
                AiSettings { id: settingsView; ui: win }
                AiRemote { id: remoteView; ui: win }
            }
        }

        RowLayout {
            spacing: 8
            AiIcon {
                visible: win.failed && !!win.message
                name: "error_outline"; size: 16; color: AiStyle.danger
            }
            AiText {
                Layout.fillWidth: true
                muted: true
                font.pixelSize: 12
                maximumLineCount: 1
                color: win.failed && win.message ? AiStyle.danger : AiStyle.soft
                text: job.running ? "Working…" : win.message || (win.page === "backends"
                    ? (win.lastCheck ? "Last check " + win.lastCheck + "  ·  " : "") + "Checks every 12 hours."
                    : win.remotePage ? "Only operations supported by this connection are available." : win.footers[win.page] || "")
            }
        }
    }

    component Sheet: Popup {
        parent: win
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 600)
        height: 360
        padding: 22
        modal: true; focus: true
        Overlay.modal: Rectangle { color: AiStyle.tint(AiStyle.scrim, 0.55) }
        background: Rectangle { color: AiStyle.raised; border.color: AiStyle.line; radius: 22 }
    }
    component Title: AiText { font.pixelSize: 20; font.weight: Font.Bold }

    Sheet {
        id: finderSheet
        width: Math.min(parent.width - 40, 720)
        height: Math.min(parent.height - 40, 600)
        AiModelFinder { id: finderView; anchors.fill: parent; ui: win }
    }
    Sheet {
        id: pull
        height: 400
        property string target
        readonly property var spec: win.db ? win.db.services.find(s => s.id === target) || null : null
        readonly property bool media: !!spec
        property string folder
        readonly property var hints: media ? ["Hugging Face repository", "org/model", "File pattern", "*.safetensors"]
            : win.db ? win.db.pull[target] || ["", "", "", ""] : ["", "", "", ""]
        ColumnLayout {
            anchors.fill: parent
            spacing: 8
            Title { text: "Get models · " + win.serviceName(pull.target) }
            AiText { muted: true; text: pull.hints[0] }
            AiField { id: download; placeholderText: pull.hints[1]; Accessible.name: pull.hints[0] }
            AiText { muted: true; text: pull.hints[2] }
            AiField { id: variant; placeholderText: pull.hints[3]; Accessible.name: pull.hints[2] }
            AiText { visible: pull.media; muted: true; text: "Model folder" }
            Flow {
                visible: pull.media
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: pull.spec && pull.spec.models ? pull.spec.models : []
                    AiAction {
                        required property string modelData
                        compact: true
                        text: modelData.replace(/_/g, " ")
                        active: pull.folder === modelData
                        onClicked: pull.folder = modelData
                    }
                }
            }
            AiText {
                Layout.fillWidth: true
                muted: true
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                text: pull.media ? "Files go to " + win.serviceName(pull.target) + "'s models/" + pull.folder + " folder."
                    : pull.target === "llama" ? "Use a pattern matching all shards. Downloads go to your model folder."
                    : pull.target === "muse" ? "Pull selects the checkpoint for the next default launch."
                    : "Strata setup will prepare the model without starting a server."
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                spacing: 6
                AiAction {
                    text: "Hugging Face"; glyph: "open_in_new"; quiet: true
                    onClicked: win.openUrl("https://huggingface.co/models?search=" + encodeURIComponent(
                        pull.media ? download.text.trim() : pull.target === "llama" ? "GGUF" : pull.target === "strata" ? "Strata" : "Muse Glimmer"))
                }
                AiAction {
                    text: pull.target === "llama" || pull.media ? "Check files" : "Catalog"
                    quiet: true
                    onClicked: win.request("discover", {name: download.text.trim()}, pull.target)
                }
                Item { Layout.fillWidth: true }
                AiAction { text: "Cancel"; quiet: true; onClicked: pull.close() }
                AiAction { text: "Review download"; active: true; onClicked: win.review("pull", pull.target) }
            }
        }
    }
    Sheet {
        id: tokens
        height: 460
        property string field: "context"
        readonly property bool kv: field === "resident"
        readonly property var inherited: win.db ? win.db.defaults[win.draft.model] || {} : {}
        readonly property int context: Number(win.draft.context || inherited.context || 0)
        readonly property int limit: kv && context ? Math.min(context, win.hint.maximum || context) : win.hint.maximum || 0
        readonly property int selected: Number(custom.text || inherited[field] || 0) || (kv ? context : win.key === "llama" ? limit : 0)
        readonly property int resident: kv ? selected : win.key === "strata" ? Number(win.draft.resident || inherited.resident || 0) || selected : selected
        function choose(name) {
            field = name
            custom.text = win.draft[name] || ""
            win.measure()
            open()
        }
        ColumnLayout {
            anchors.fill: parent; spacing: 10
            Title { text: tokens.kv ? "KV in VRAM" : "Context length" }
            AiText {
                Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                text: tokens.kv ? "Keep recent tokens on the GPU, up to the context length. A smaller cache leaves more room for weights. All (0) uses the full context."
                    : "Tokens shared by the prompt, chat history and reply. 8K suits short chats, 32K longer documents, 128K+ large projects."
            }
            AiText { text: win.tokenSummary; color: AiStyle.accent; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            AiText {
                Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                text: (win.hint.ram ? win.hint.ram + " GiB RAM free. " : "") + (win.hint.note || "Checking memory…")
                    + (win.hint.spill ? " RAM pressure may cause disk paging." : "")
                    + (win.hint.reclaimed ? " Counts the running server's memory as free, since applying restarts it." : "")
            }
            GridLayout {
                columns: 5; rowSpacing: 6; columnSpacing: 6
                Repeater {
                    model: {
                        let sizes = [2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576].filter(n => !tokens.limit || n <= tokens.limit)
                        if (tokens.limit && !sizes.includes(tokens.limit)) sizes.push(tokens.limit)
                        return sizes
                    }
                    AiAction {
                        required property int modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 1
                        compact: true
                        text: win.label(modelData)
                        active: tokens.selected === modelData
                        onClicked: custom.text = String(modelData)
                    }
                }
            }
            RowLayout {
                AiText { muted: true; text: "Exact tokens" }
                AiField {
                    id: custom
                    Accessible.name: "Exact tokens"
                    placeholderText: tokens.inherited[tokens.field] || "Default"
                    validator: IntValidator { bottom: 0; top: 2147483647 }
                }
                AiAction {
                    quiet: true
                    text: tokens.kv ? "All" : win.key === "llama" ? "Model" : win.key === "strata" ? "Inherit" : "Default"
                    onClicked: custom.text = tokens.kv || win.key === "llama" ? "0" : ""
                }
                AiAction { visible: tokens.kv; quiet: true; text: "Inherit"; onClicked: custom.text = "" }
            }
            AiText {
                Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                color: tokens.selected > tokens.limit && tokens.limit || win.hint.fit != null && tokens.resident > win.hint.fit
                    || !tokens.kv && win.hint.context_fit != null && tokens.selected > win.hint.context_fit && tokens.resident < tokens.selected
                    ? AiStyle.danger : AiStyle.soft
                text: tokens.limit && tokens.selected > tokens.limit ? "Above the " + (tokens.kv ? "context" : "reported model limit") + "."
                    : !tokens.kv && win.hint.context_fit != null && tokens.selected > win.hint.context_fit && tokens.resident < tokens.selected
                        ? "Above the ~" + win.label(win.hint.context_fit) + " context RAM can hold with KV streaming."
                    : !tokens.kv && tokens.selected && tokens.resident > tokens.selected ? "Applying will reduce resident KV to match the shorter context."
                    : win.hint.bytes && tokens.resident ? "Estimated KV " + (win.hint.bytes * tokens.resident / 1073741824).toFixed(2) + " GiB"
                        + (win.hint.fit != null && tokens.resident > win.hint.fit ? " · Above the current estimate. Try a smaller cache." : "")
                    : "Memory estimates are approximate."
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Item { Layout.fillWidth: true }
                AiAction { text: "Cancel"; quiet: true; onClicked: tokens.close() }
                AiAction {
                    active: true; text: "Apply"
                    enabled: (custom.text === "" ? win.key !== "llama" : /^[0-9]+$/.test(custom.text) && custom.acceptableInput && (tokens.kv || win.key === "llama" || Number(custom.text) > 0))
                        && !(tokens.kv && tokens.context && tokens.selected > tokens.context)
                    onClicked: {
                        if (!tokens.kv && tokens.selected && tokens.resident > tokens.selected) win.edit("resident", String(tokens.selected))
                        win.edit(tokens.field, custom.text)
                        tokens.close()
                    }
                }
            }
        }
    }
    Sheet {
        id: picker
        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            Title { text: "Local models" }
            ListView {
                id: files
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true; spacing: 6
                model: win.db ? win.db.models[win.key] || [] : []
                ScrollBar.vertical: ScrollBar {}
                AiText { visible: !files.count; muted: true; text: "No files found. Use Get models or enter a full path." }
                delegate: Button {
                    id: file
                    required property string modelData
                    width: files.width - 12
                    padding: 10
                    hoverEnabled: true
                    contentItem: ColumnLayout {
                        AiText { text: file.modelData.split("/").pop(); Layout.fillWidth: true; elide: Text.ElideMiddle; font.weight: Font.DemiBold }
                        AiText { text: file.modelData.slice(0, file.modelData.lastIndexOf("/")); muted: true; Layout.fillWidth: true; elide: Text.ElideMiddle }
                    }
                    background: Rectangle { color: file.hovered || file.visualFocus ? AiStyle.hover : AiStyle.fieldFill; radius: 12 }
                    onClicked: { win.pickModel(modelData); picker.close() }
                }
            }
            RowLayout { Item { Layout.fillWidth: true } AiAction { text: "Close"; quiet: true; onClicked: picker.close() } }
        }
    }
    Sheet {
        id: confirm
        ColumnLayout {
            anchors.fill: parent
            spacing: 10
            Title { text: "Review command" }
            AiText {
                visible: win.confirmNote !== ""
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: win.pending && (win.pending.kind === "delete" || win.pending.danger) ? AiStyle.danger : AiStyle.ink
                text: win.confirmNote
            }
            AiText { muted: true; text: "This runs in a terminal so you can watch it. Refresh when it finishes." }
            ScrollView {
                Layout.fillHeight: true; Layout.fillWidth: true
                TextArea {
                    id: preview
                    readOnly: true; selectByMouse: true; color: AiStyle.accent
                    selectionColor: AiStyle.accent; selectedTextColor: AiStyle.accentInk
                    font.family: "monospace"; wrapMode: TextEdit.WrapAnywhere
                    background: Rectangle { color: AiStyle.fieldFill; radius: 12 }
                }
            }
            RowLayout {
                Item { Layout.fillWidth: true }
                AiAction { text: "Cancel"; quiet: true; onClicked: confirm.close() }
                AiAction {
                    text: "Run in terminal"; glyph: "play_arrow"; active: true
                    onClicked: { confirm.close(); pull.close(); finderSheet.close(); win.request("run", win.pending, win.targetKey) }
                }
            }
        }
    }
    Sheet {
        id: locations
        height: 390
        property string kind: "models"
        ColumnLayout {
            anchors.fill: parent
            spacing: 8
            Title { text: "Add a location" }
            AiText {
                Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                text: "List a folder the panel does not find by itself. Nothing is moved; Remove takes it off the list again."
            }
            AiText { muted: true; text: "Folder" }
            AiField { id: locationPath; placeholderText: "/home/you/AI/something or ~/AI/something"; Accessible.name: "Folder" }
            AiText { muted: true; text: "Name (optional)" }
            AiField { id: locationName; placeholderText: "Defaults to the folder name"; Accessible.name: "Name" }
            AiSegmented {
                Layout.fillWidth: true
                name: "Kind"
                options: ["models", "engine", "cache"]
                labels: ({models: "Models & downloads", engine: "Engine or app", cache: "Cache"})
                value: locations.kind
                onPicked: value => locations.kind = value
            }
            AiText {
                Layout.fillWidth: true; muted: true; font.pixelSize: 12; wrapMode: Text.WordWrap
                text: locations.kind === "models" ? "GGUF files in <org>/<repo> folders inside it also appear on the Models page." : ""
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Item { Layout.fillWidth: true }
                AiAction { text: "Cancel"; quiet: true; onClicked: locations.close() }
                AiAction {
                    text: "Add"; active: true
                    enabled: locationPath.text.trim() !== ""
                    onClicked: {
                        locations.close()
                        win.request("location-add", {path: locationPath.text.trim(), name: locationName.text.trim(), kind: locations.kind})
                    }
                }
            }
        }
    }
    Sheet {
        id: choices
        height: 470
        ColumnLayout {
            anchors.fill: parent
            spacing: 8
            Title { text: "Model options" }
            AiText { Layout.fillWidth: true; muted: true; wrapMode: Text.Wrap; text: win.suggestions.note }
            ListView {
                id: options
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 5
                model: win.suggestions.rows
                ScrollBar.vertical: ScrollBar {}
                AiText { visible: !options.count; muted: true; text: "No compatible files found." }
                delegate: Button {
                    id: option
                    required property var modelData
                    width: options.width - 12; padding: 10
                    hoverEnabled: true
                    contentItem: ColumnLayout {
                        AiText { text: option.modelData.title; Layout.fillWidth: true; elide: Text.ElideMiddle }
                        AiText { text: option.modelData.detail; muted: true; color: AiStyle.accent; Layout.fillWidth: true; wrapMode: Text.Wrap }
                    }
                    background: Rectangle { color: option.hovered || option.visualFocus ? AiStyle.hover : AiStyle.fieldFill; radius: 12 }
                    onClicked: {
                        download.text = modelData.name
                        variant.text = modelData.variant
                        choices.close()
                    }
                }
            }
            RowLayout { Item { Layout.fillWidth: true } AiAction { text: "Close"; quiet: true; onClicked: choices.close() } }
        }
    }
}
