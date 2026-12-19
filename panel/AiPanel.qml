pragma ComponentBehavior: Bound
import Quickshell.Io
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: win
    required property string script
    signal dismissed()
    radius: 20
    border.color: line
    implicitWidth: 586
    implicitHeight: 652
    // The bar supplies its live Theme singleton. Other hosts may pass a
    // Material color map or leave it empty to follow the Qt application palette.
    property var theme: ({})
    SystemPalette { id: systemColors }
    color: theme.background || systemColors.window
    readonly property color ink: theme.on_surface || systemColors.windowText
    readonly property color soft: theme.on_surface_variant || systemColors.windowText
    readonly property color accent: theme.primary || systemColors.highlight
    readonly property color accentInk: theme.on_primary || systemColors.highlightedText
    readonly property color selectedFill: theme.primary_container || systemColors.highlight
    readonly property color selectedInk: theme.on_primary_container || systemColors.highlightedText
    readonly property color line: theme.outline_variant || systemColors.mid
    readonly property color outline: theme.outline || systemColors.mid
    readonly property color fill: theme.surface_container || systemColors.button
    readonly property color hover: theme.surface_container_highest || systemColors.alternateBase
    readonly property color fieldFill: theme.surface_container_lowest || systemColors.base
    readonly property color danger: theme.error || systemColors.windowText
    readonly property color scrim: theme.scrim || systemColors.shadow
    property var db: null
    property var serverStates: ({})
    property string key: "strata"
    property int page: 0
    property var draft: ({})
    property var current: serverStates[key] || ({})
    property string message: ""
    property bool failed: false
    property var pending: null
    property string operation
    property var suggestions: ({rows: [], note: ""})
    property string targetKey
    property var drafts: ({})
    property bool hasEngines: !!db && db.installed.length > 0
    property var updates: ({})
    readonly property string lastCheck: {
        let checked = Object.values(updates).map(item => item.checked || 0)
        let latest = Math.max(0, ...checked)
        return latest ? Qt.formatDateTime(new Date(latest * 1000), "ddd h:mm AP") : ""
    }
    readonly property int updateCount: Object.values(updates).filter(item => item.available).length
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
    property var hint: ({})
    function label(n) {
        if (!n) return "Unknown"
        if (n === 1048576) return "1M"
        return n % 1024 === 0 ? (n / 1024) + "K" : Number(n).toLocaleString(Qt.locale(), "f", 0)
    }
    function measure() {
        if (!db || !visible || page !== 0) return
        if (probe.running) { delay.restart(); return }
        probe.input = JSON.stringify(draft)
        probe.backend = key
        probe.command = base.concat(["guidance", key, probe.input])
        probe.running = true
    }
    onDraftChanged: { hint = {}; delay.restart() }
    onPageChanged: if (page === 0) delay.restart()
    Timer { id: delay; interval: 220; onTriggered: win.measure() }
    Timer { interval: 10000; repeat: true; running: win.visible && win.page === 0; onTriggered: win.measure() }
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
    function pickModel(path) {
        let inherited = key === "strata" ? {context:"", resident:"", reserve:""} : {}
        draft = Object.assign({}, draft, inherited, {model:path})
        modelPath.cursorPosition = path.length
    }
    function cycle(field) {
        let options = field === "cache" ? ["f16","q8_0","q4_0"] : field === "dflash" ? ["auto","on","off"] : ["on","off"]
        let next = Object.assign({}, draft)
        next[field] = options[(options.indexOf(draft[field]) + 1) % options.length]
        draft = next
        message = ""
    }
    readonly property var base: ["python3", script]

    function edit(field, value) {
        let next = Object.assign({}, draft)
        next[field] = value
        draft = next
        message = ""
    }
    function selectBackend(k) {
        if (draft.model !== undefined) drafts[key] = draft
        key = k
        draft = Object.assign({}, drafts[k] || db.profiles[k])
        message = ""
        download.text = k === "muse" ? "glimmer_1_5" : ""
        variant.text = ""
    }
    function request(op, data = {}, backend = key) {
        if (job.running) return
        operation = op
        targetKey = backend
        message = ""
        job.command = base.concat([op, backend, JSON.stringify(data)])
        job.running = true
    }
    function review(kind, backend = key) {
        pending = {kind: kind, name: download.text.trim(), variant: variant.text.trim()}
        request("preview", pending, backend)
    }
    function refresh() {
        if (!poll.running) poll.running = true
    }
    Component.onCompleted: if (visible) { request("catalog"); refresh() }
    onVisibleChanged: {
        if (visible) {
            if (!db) request("catalog")
            refresh()
            delay.restart()
            forceActiveFocus()
        } else { tokens.close(); picker.close(); confirm.close(); choices.close() }
    }
    Shortcut {
        sequence: "Escape"
        enabled: win.visible && !tokens.visible && !confirm.visible && !picker.visible && !choices.visible
        onActivated: win.dismissed()
    }
    Timer { interval: 3500; running: win.visible; repeat: true; onTriggered: win.refresh() }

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
        stdout: SplitParser {
            onRead: line => {
                let reply = JSON.parse(line)
                win.failed = !!reply.error
                if (reply.error) { win.message = reply.error; return }
                let result = reply.result
                if (win.operation === "catalog") {
                    let selected = win.db && result.installed.includes(win.key) ? win.key : result.selected
                    win.db = result
                    win.selectBackend(selected)
                    if (!win.hasEngines && win.page < 2) win.page = 2
                    win.checkUpdates()
                } else if (win.operation === "discover") {
                    win.suggestions = result
                    if (win.visible) choices.open()
                } else if (win.operation === "preview") {
                    win.pending.confirmed = result
                    preview.text = result
                    if (win.visible) confirm.open()
                } else {
                    if (win.targetKey === win.key && ["save","start","restart"].includes(win.operation))
                        win.db.profiles[win.key] = Object.assign({}, win.draft)
                    win.message = result
                    win.refresh()
                }
            }
        }
        stderr: SplitParser { onRead: line => { win.message = line; win.failed = true } }
    }

    component Copy: Text {
        color: win.ink
        font.family: "Fira Sans"
        font.pixelSize: 15
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    component Caption: Copy {
        color: win.soft
        font.pixelSize: 13
        font.weight: Font.Medium
    }
    component Action: Button {
        id: button
        property bool active: false
        property bool destructive: false
        implicitHeight: 40
        implicitWidth: Math.max(72, contentItem.implicitWidth + 28)
        opacity: enabled ? 1 : 0.42
        contentItem: Copy {
            text: button.text
            font.weight: Font.DemiBold
            color: button.active ? win.accentInk : button.destructive ? win.danger : win.ink
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 10
            color: button.active ? win.accent : button.hovered ? win.hover : win.fill
            border.color: button.visualFocus ? win.ink : button.active ? win.accent : win.line
            border.width: button.visualFocus ? 2 : 1
            opacity: button.down ? 0.7 : 1
        }
    }
    component Field: TextField {
        id: input
        Layout.fillWidth: true
        implicitHeight: 43
        leftPadding: 12
        font.pixelSize: 14
        color: win.ink
        selectByMouse: true
        selectionColor: win.accent
        selectedTextColor: win.accentInk
        placeholderTextColor: win.soft
        background: Rectangle {
            color: win.fieldFill; radius: 9
            border.color: input.activeFocus ? win.accent : win.line
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 15
        RowLayout {
            spacing: 12
            Row {
                spacing: 3
                Repeater {
                    model: [10, 21, 30, 16, 23]
                    Rectangle {
                        required property int modelData
                        y: (30-height)/2; width: 4; radius: 2
                        height: modelData; color: win.accent
                    }
                }
            }
            Copy { text: "AI control panel"; font.pixelSize: 24; font.bold: true; Layout.fillWidth: true }
            Action { text: "Refresh"; enabled: !job.running; onClicked: { win.request("catalog"); win.refresh() } }
            Action { text: "×"; implicitWidth: 40; Accessible.name: "Hide panel"; onClicked: win.dismissed() }
        }
        RowLayout {
            spacing: 10
            visible: win.hasEngines && win.page < 2
            enabled: !job.running
            Repeater {
                model: win.db ? win.db.installed : []
                Button {
                    id: engine
                    required property string modelData
                    readonly property bool selected: win.key === modelData
                    readonly property var info: win.serverStates[modelData] || ({})
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: 78
                    leftPadding: 14
                    Accessible.name: titleText.text + " " + stateText.text
                    onClicked: win.selectBackend(modelData)
                    background: Rectangle {
                        color: engine.selected ? win.selectedFill : engine.hovered ? win.hover : win.fill
                        radius: 14
                        border.color: engine.visualFocus ? win.ink : engine.selected ? win.accent : win.line
                    }
                    contentItem: ColumnLayout {
                        spacing: 4
                        Copy {
                            id: titleText
                            text: win.db ? win.db.names[engine.modelData] : engine.modelData
                            font.bold: true; font.pixelSize: 17
                            color: engine.selected ? win.selectedInk : win.ink
                        }
                        RowLayout {
                            Rectangle {
                                implicitHeight: 7; implicitWidth: 7; radius: 4
                                color: engine.info.owned ? (engine.selected ? win.selectedInk : win.accent)
                                    : engine.info.state === "Port busy" ? (win.theme.tertiary || win.ink) : win.outline
                            }
                            Caption {
                                id: stateText
                                color: engine.selected ? win.selectedInk : win.soft
                                text: engine.info.installed === false ? "Not installed" : engine.info.state || "Checking…"
                                Layout.fillWidth: true
                            }
                        }
                    }
                }
            }
        }
        RowLayout {
            spacing: 16
            Repeater {
                model: ["Server", "Get models", "Backends" + (win.updateCount ? "  · " + win.updateCount : ""), "Apps", "Media"]
                Button {
                    id: tab
                    enabled: !job.running && (win.hasEngines || index >= 2)
                    opacity: enabled ? 1 : 0.45
                    required property int index
                    required property string modelData
                    readonly property bool selected: win.page === index
                    padding: 0
                    implicitHeight: 37
                    onClicked: { win.page = index; win.message = "" }
                    Accessible.name: modelData
                    contentItem: Copy {
                        text: tab.modelData; font.weight: Font.DemiBold
                        color: tab.selected || tab.hovered ? win.accent : win.soft
                    }
                    background: Item {
                        Rectangle {
                            anchors.bottom: parent.bottom; width: parent.width; height: 2
                            color: tab.visualFocus ? win.ink : tab.selected ? win.accent : "transparent"
                        }
                    }
                }
            }
            Item { Layout.fillWidth: true }
            Caption { visible: win.page < 2; text: "127.0.0.1:" + (win.current.port || "…"); font.family: "monospace" }
        }
        StackLayout {
            currentIndex: win.page
            Layout.minimumHeight: 0
            Layout.fillHeight: true
            Layout.fillWidth: true
            enabled: !!win.db && !job.running
            ColumnLayout {
                spacing: 10
                Caption { text: win.key === "strata" ? "Run configuration" : "Model file" }
                RowLayout {
                    Field {
                        id: modelPath
                        text: win.draft.model || ""
                        placeholderText: win.key === "muse" ? "Default pulled checkpoint" : "Choose a model or enter a full path"
                        onTextEdited: {
                            win.edit("model", text.trim())
                            if (win.key === "strata") win.draft = Object.assign({}, win.draft, {context:"", resident:"", reserve:""})
                        }
                        onEditingFinished: if (text.trim() === win.draft.model) win.draft = Object.assign({}, win.draft)
                    }
                    Action { text: "Browse"; onClicked: picker.open() }
                }
                GridLayout {
                    columns: 3; columnSpacing: 12; rowSpacing: 9
                    Repeater {
                        model: win.db ? Object.keys(win.db.profiles[win.key]).filter(f => f !== "model") : []
                        ColumnLayout {
                            required property string modelData
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            readonly property bool choice: ["dflash","kv","cache"].includes(modelData)
                            Caption { text: win.db.labels[parent.modelData] }
                            Action {
                                visible: parent.choice
                                Layout.fillWidth: true
                                active: win.draft[parent.modelData] === "on"
                                text: (win.draft[parent.modelData] || "") + "  ↻"
                                onClicked: win.cycle(parent.modelData)
                            }
                            Action {
                                visible: ["context", "resident"].includes(parent.modelData)
                                Layout.fillWidth: true
                                readonly property string value: win.draft[parent.modelData] || (win.db.defaults[win.draft.model] || {})[parent.modelData] || ""
                                text: (!value ? "Default" : value === "0" ? (parent.modelData === "resident" ? "All" : "Model") : win.label(Number(value))) + "  ▾"
                                Accessible.name: win.db.labels[parent.modelData] + " " + text
                                onClicked: tokens.choose(parent.modelData)
                            }
                            Field {
                                visible: !parent.choice && !["context", "resident"].includes(parent.modelData)
                                text: win.draft[parent.modelData] || ""
                                placeholderText: parent.modelData === "vision" ? "Optional .ptn"
                                    : (win.db.defaults[win.draft.model] || {})[parent.modelData] || "Default"
                                onTextEdited: win.edit(parent.modelData, text.trim())
                            }
                        }
                    }
                }
                Caption {
                    Layout.fillWidth: true
                    text: win.hint.note ? tokens.summary : "Select context to see presets and memory estimates."
                    wrapMode: Text.WordWrap
                }
                Item { Layout.fillHeight: true }
                RowLayout {
                    spacing: 8
                    Action {
                        text: "Set up OpenCode"
                        enabled: win.current.state === "Listening"
                        onClicked: win.request("opencode")
                    }
                    Action {
                        text: "Open Web UI ↗"
                        visible: win.key === "llama" || win.key === "strata"
                        enabled: !!win.current.web_url
                        onClicked: {
                            win.failed = !Qt.openUrlExternally(win.current.web_url)
                            win.message = win.failed ? "Could not open the browser." : ""
                        }
                    }
                    Caption {
                        Layout.fillWidth: true
                        visible: win.key === "muse" || win.current.state !== "Listening"
                        text: win.key === "muse" ? "Muse has no built-in Web UI."
                            : "Start the server to connect."
                        wrapMode: Text.WordWrap
                    }
                    Item { Layout.fillWidth: true; visible: win.key !== "muse" && win.current.state === "Listening" }
                }
                RowLayout {
                    Action { text: "Logs"; onClicked: win.request("logs") }
                    Item { Layout.fillWidth: true }
                    Action { text: "Save"; onClicked: win.request("save", win.draft) }
                    Action { text: "Stop"; destructive: true; enabled: !!win.current.owned; onClicked: win.request("stop") }
                    Action {
                        text: win.current.owned ? "Apply & restart" : "Start model"
                        active: true
                        enabled: !!win.current.installed
                        onClicked: win.request(win.current.owned ? "restart" : "start", win.draft)
                    }
                }
            }
            ColumnLayout {
                spacing: 9
                property var hints: win.db ? win.db.pull[win.key] : ["","","",""]
                Caption { text: parent.hints[0] }
                Field { id: download; placeholderText: parent.hints[1] }
                Caption { text: parent.hints[2] }
                Field { id: variant; placeholderText: parent.hints[3] }
                Caption {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: win.key === "llama" ? "Use a pattern matching all shards. Downloads go to your model folder."
                        : win.key === "muse" ? "Pull selects the checkpoint for the next default launch."
                        : "Strata setup will prepare the model without starting a server."
                }
                Item { Layout.fillHeight: true }
                RowLayout {
                    Action {
                        text: "Hugging Face"
                        onClicked: Qt.openUrlExternally("https://huggingface.co/models?search=" +
                            encodeURIComponent(win.key === "llama" ? "GGUF" : win.key === "strata" ? "Strata" : "Muse Glimmer"))
                    }
                    Action {
                        text: win.key === "llama" ? "Check files" : "Catalog"
                        onClicked: win.request("discover", {name:download.text.trim()})
                    }
                    Item { Layout.fillWidth: true }
                    Action { text: "Review download"; active: true; onClicked: win.review("pull") }
                }
            }
            ColumnLayout {
                spacing: 14
                RowLayout {
                    Copy { text: "Manage backends"; font.pixelSize: 20; font.bold: true; Layout.fillWidth: true }
                    Action {
                        text: checker.running ? "Checking…" : "Check for updates"
                        enabled: !checker.running && win.hasEngines
                        onClicked: win.checkUpdates(true)
                    }
                }
                Repeater {
                    model: win.db ? Object.keys(win.db.names) : []
                    Rectangle {
                        id: packageRow
                        required property string modelData
                        readonly property bool installed: win.db.installed.includes(modelData)
                        readonly property var update: win.updates[modelData] || ({})
                        readonly property string state: (win.serverStates[modelData] || {}).state || ""
                        readonly property bool canUpdate: state === "Stopped" || state === "Failed"
                        Layout.fillWidth: true; implicitHeight: 100
                        color: win.fill; radius: 12
                        RowLayout {
                            anchors.fill: parent; anchors.margins: 14
                            ColumnLayout {
                                Layout.fillWidth: true
                                Copy { text: win.db.names[packageRow.modelData]; font.bold: true }
                                Caption {
                                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                                    text: packageRow.installed && packageRow.update.version
                                        ? "Installed · " + (packageRow.modelData === "strata"
                                            ? packageRow.update.version.slice(0, 10) : packageRow.update.version)
                                        : ({llama:"Arch CUDA package · paru",strata:"Source checkout · Git",muse:"CUDA · uv tool · Python 3.12"})[packageRow.modelData]
                                }
                                Caption {
                                    Layout.fillWidth: true
                                    visible: packageRow.installed
                                    color: packageRow.update.available ? win.accent : win.soft
                                    text: packageRow.update.message || (checker.running ? "Checking…" : "Not checked")
                                }
                            }
                            Action {
                                visible: packageRow.installed && !!packageRow.update.available
                                active: true
                                enabled: packageRow.canUpdate && !checker.running
                                text: "Update"; onClicked: win.review("update", packageRow.modelData)
                            }
                            Action {
                                visible: packageRow.modelData === "strata" && packageRow.installed
                                text: "Setup"; onClicked: win.review("install", packageRow.modelData)
                            }
                            Action {
                                text: packageRow.installed ? "Uninstall" : "Install"
                                destructive: packageRow.installed; active: !packageRow.installed
                                onClicked: win.review(packageRow.installed ? "remove" : "install", packageRow.modelData)
                            }
                        }
                    }
                }
                Caption {
                    Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: "Stop a running server before updating. Refresh after the command finishes."
                }
                Item { Layout.fillHeight: true }
            }
            ColumnLayout {
                spacing: 14
                Copy { text: "Installed apps"; font.pixelSize: 20; font.bold: true }
                GridLayout {
                    Layout.fillWidth: true
                    columns: 2; columnSpacing: 12; rowSpacing: 12
                    Repeater {
                        model: win.db ? win.db.apps : []
                        Button {
                            id: launcher
                            required property var modelData
                            Layout.fillWidth: true; Layout.preferredWidth: 1
                            implicitHeight: 78
                            padding: 16
                            Accessible.name: "Open " + modelData.name + " · " + modelData.mode
                            onClicked: win.request("launch-app", {id: modelData.id})
                            contentItem: RowLayout {
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Copy { text: launcher.modelData.name; font.bold: true; font.pixelSize: 16 }
                                    Caption { text: launcher.modelData.mode }
                                }
                                Copy { text: "↗"; color: win.accent; font.pixelSize: 21 }
                            }
                            background: Rectangle {
                                radius: 12
                                color: launcher.hovered || launcher.down ? win.hover : win.fill
                                border.color: launcher.visualFocus ? win.accent : win.line
                                border.width: launcher.visualFocus ? 2 : 1
                            }
                        }
                    }
                }
                Caption { visible: !!win.db && !win.db.apps.length; text: "No supported apps found on PATH." }
                Item { Layout.fillHeight: true }
            }
            ColumnLayout {
                spacing: 10
                Repeater {
                    model: ["comfy", "haru", "dust"]
                    Rectangle {
                        id: media
                        required property string modelData
                        readonly property bool dust: modelData === "dust"
                        readonly property string backend: dust ? "comfy" : modelData
                        readonly property var info: win.serverStates[backend] || {}
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.preferredHeight: 1
                        color: win.fill; radius: 12
                        ColumnLayout {
                            anchors.fill: parent; anchors.margins: 13
                            RowLayout {
                                Copy {
                                    Layout.fillWidth: true; font.bold: true; font.pixelSize: 17
                                    text: media.dust ? "Dust 9B  ·  3D" : media.backend === "haru" ? "Haru-4B  ·  Voice" : "ComfyUI  ·  Images"
                                }
                                Caption {
                                    color: win.accent
                                    text: media.dust ? (media.info.dust ? "Files installed" : "ComfyUI extension")
                                        : !media.info.installed ? "Setup needed" : media.info.state + "  ·  :" + media.info.port
                                }
                            }
                            Caption {
                                Layout.fillWidth: true; wrapMode: Text.WordWrap
                                text: media.dust ? (media.info.upgrade ? "Requires ComfyUI 0.47.0 or newer. Upgrade first, then install the nodes and 9B weights."
                                    : "In ComfyUI, browse Templates → Extensions → comfyui_dust. Run dust_text_to_glb or dust_image_to_glb.")
                                    : media.backend === "haru" ? "First start downloads weights. Record or upload 3 seconds to 3 minutes of clean speech you have permission to use."
                                    : (media.info.version ? "Version " + media.info.version + "  ·  " : "") + "Load an image workflow and select its checkpoint."
                            }
                            RowLayout {
                                Action {
                                    visible: !media.dust
                                    text: "Logs"; onClicked: win.request("logs", {}, media.backend)
                                }
                                Action {
                                    visible: !media.dust && media.backend === "comfy" && !!media.info.installed && !!media.info.upgrade
                                    enabled: !media.info.owned
                                    text: "Upgrade"; onClicked: win.review("upgrade", "comfy")
                                }
                                Item { Layout.fillWidth: true }
                                Action {
                                    visible: !media.dust || !!media.info.dust
                                    enabled: !!media.info.web_url
                                    text: media.dust ? "Open ComfyUI ↗" : "Open Web UI ↗"
                                    onClicked: Qt.openUrlExternally(media.info.web_url)
                                }
                                Action {
                                    visible: !media.dust || !media.info.dust
                                    enabled: media.dust ? !!media.info.installed && !media.info.upgrade && !media.info.owned : !!media.info.state
                                    text: media.dust ? "Install Dust 9B" : !media.info.installed ? "Set up" : media.info.owned ? "Stop" : "Start"
                                    active: media.dust || !media.info.owned
                                    destructive: !active
                                    onClicked: {
                                        if (media.dust) win.review("dust", "comfy")
                                        else if (!media.info.installed) win.review("install", media.backend)
                                        else win.request(media.info.owned ? "stop" : "start", {}, media.backend)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        Caption {
            Layout.fillWidth: true
            Layout.preferredHeight: 34
            maximumLineCount: 2; wrapMode: Text.Wrap
            text: job.running ? "Working…" : win.message || (win.page === 4 ? "Stop ComfyUI before installing Dust. Refresh after setup, then start the service." : win.page === 3
                ? "Refresh to find newly installed apps."
                : win.page === 2 ? (win.lastCheck ? "Last check " + win.lastCheck + "  ·  " : "") + "Checks every 12 hours."
                : "Save keeps your edits. Start or restart applies them together.")
            color: win.failed && win.message ? win.danger : win.soft
        }
    }

    component Sheet: Popup {
        parent: win
        anchors.centerIn: parent
        width: parent.width - 48
        height: 340
        padding: 20
        modal: true; focus: true
        Overlay.modal: Rectangle { color: Qt.rgba(win.scrim.r, win.scrim.g, win.scrim.b, 0.6) }
        background: Rectangle { color: win.fill; border.color: win.line; radius: 16 }
    }
    Sheet {
        id: tokens
        height: 450
        property string field: "context"
        readonly property bool kv: field === "resident"
        readonly property var inherited: win.db ? win.db.defaults[win.draft.model] || {} : {}
        readonly property int context: Number(win.draft.context || inherited.context || 0)
        readonly property int limit: kv && context ? Math.min(context, win.hint.maximum || context) : win.hint.maximum || 0
        readonly property int selected: Number(custom.text || inherited[field] || 0) || (kv ? context : win.key === "llama" ? limit : 0)
        readonly property int resident: kv ? selected : win.key === "strata" ? Number(win.draft.resident || inherited.resident || 0) || selected : selected
        readonly property string summary: (win.key === "muse" ? "Serving preset " : "Model max ") + win.label(win.hint.maximum)
            + (win.hint.fit != null ? "  ·  Est. KV fit " + (win.hint.fit ? Math.floor(win.hint.fit / 1024) + "K" : "below 1K") : "")
            + (win.hint.gpu ? "  ·  " + win.hint.gpu + " GiB VRAM free" : "  ·  VRAM unknown")
        function choose(name) {
            field = name
            custom.text = win.draft[name] || ""
            win.measure()
            open()
        }
        ColumnLayout {
            anchors.fill: parent; spacing: 10
            Copy { text: tokens.kv ? "KV in VRAM" : "Context length"; font.bold: true; font.pixelSize: 21 }
            Caption {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: tokens.kv ? "Keep recent tokens on the GPU, up to the context length. A smaller cache leaves more room for weights. All (0) uses the full context."
                    : "Tokens shared by the prompt, chat history and reply. 8K suits short chats, 32K longer documents, 128K+ large projects."
            }
            Copy { text: tokens.summary; color: win.accent; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            Caption {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: (win.hint.ram ? win.hint.ram + " GiB RAM free. " : "") + (win.hint.note || "Checking memory…")
                    + (win.hint.spill ? " RAM pressure may cause disk paging." : "")
                    + (win.current.owned ? " Free memory excludes the running server." : "")
            }
            GridLayout {
                columns: 5; rowSpacing: 6; columnSpacing: 6
                Repeater {
                    model: {
                        let sizes = [2048,4096,8192,16384,32768,65536,131072,262144,524288,1048576].filter(n => !tokens.limit || n <= tokens.limit)
                        if (tokens.limit && !sizes.includes(tokens.limit)) sizes.push(tokens.limit)
                        return sizes
                    }
                    Action {
                        required property int modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 1
                        text: win.label(modelData)
                        active: tokens.selected === modelData
                        onClicked: custom.text = String(modelData)
                    }
                }
            }
            RowLayout {
                Caption { text: "Exact tokens" }
                Field {
                    id: custom
                    Accessible.name: "Exact tokens"
                    placeholderText: tokens.inherited[tokens.field] || "Default"
                    validator: IntValidator { bottom: 0; top: 2147483647 }
                }
                Action {
                    text: tokens.kv ? "All" : win.key === "llama" ? "Model" : win.key === "strata" ? "Inherit" : "Default"
                    onClicked: custom.text = tokens.kv || win.key === "llama" ? "0" : ""
                }
                Action { visible: tokens.kv; text: "Inherit"; onClicked: custom.text = "" }
            }
            Caption {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                color: tokens.selected > tokens.limit && tokens.limit || win.hint.fit != null && tokens.resident > win.hint.fit ? win.danger : win.soft
                text: tokens.limit && tokens.selected > tokens.limit ? "Above the " + (tokens.kv ? "context" : "reported model limit") + "."
                    : !tokens.kv && tokens.selected && tokens.resident > tokens.selected ? "Applying will reduce resident KV to match the shorter context."
                    : win.hint.bytes && tokens.resident ? "Estimated KV " + (win.hint.bytes * tokens.resident / 1073741824).toFixed(2) + " GiB"
                        + (win.hint.fit != null && tokens.resident > win.hint.fit ? " · Above the current estimate. Try a smaller cache." : "")
                    : "Memory estimates are approximate."
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Action { text: "Cancel"; onClicked: tokens.close() }
                Item { Layout.fillWidth: true }
                Action {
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
            Copy { text: "Local models"; font.bold: true; font.pixelSize: 20 }
            ListView {
                id: files
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true; spacing: 6
                model: win.db ? win.db.models[win.key] : []
                ScrollBar.vertical: ScrollBar {}
                Caption { visible: !files.count; text: "No files found. Use Get models or enter a full path." }
                delegate: Button {
                    id: file
                    required property string modelData
                    width: files.width - 12
                    padding: 10
                    contentItem: ColumnLayout {
                        Copy {
                            text: file.modelData.split("/").pop()
                            Layout.fillWidth: true; elide: Text.ElideMiddle
                            font.weight: Font.DemiBold
                        }
                        Caption {
                            text: file.modelData.slice(0, file.modelData.lastIndexOf("/"))
                            Layout.fillWidth: true; elide: Text.ElideMiddle
                        }
                    }
                    background: Rectangle { color: file.hovered || file.visualFocus ? win.hover : win.fieldFill; radius: 8 }
                    onClicked: { win.pickModel(modelData); picker.close() }
                }
            }
            Action { text: "Close"; onClicked: picker.close() }
        }
    }
    Sheet {
        id: confirm
        ColumnLayout {
            anchors.fill: parent
            Copy { text: "Review command"; font.pixelSize: 20; font.bold: true }
            ScrollView {
                Layout.fillHeight: true; Layout.fillWidth: true
                TextArea {
                    id: preview
                    readOnly: true; selectByMouse: true; color: win.accent
                    selectionColor: win.accent; selectedTextColor: win.accentInk
                    font.family: "monospace"; wrapMode: TextEdit.WrapAnywhere
                    background: Rectangle { color: win.fieldFill; radius: 8 }
                }
            }
            RowLayout {
                Action { text: "Cancel"; onClicked: confirm.close() }
                Item { Layout.fillWidth: true }
                Action { text: "Run in terminal"; active: true; onClicked: { confirm.close(); win.request("run", win.pending, win.targetKey) } }
            }
        }
    }
    Sheet {
        id: choices
        height: 470
        ColumnLayout {
            anchors.fill: parent
            Copy { text: "Model options"; font.bold: true; font.pixelSize: 20 }
            Caption { Layout.fillWidth: true; wrapMode: Text.Wrap; text: win.suggestions.note }
            ListView {
                id: options
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 5
                model: win.suggestions.rows
                ScrollBar.vertical: ScrollBar {}
                Caption { visible: !options.count; text: "No compatible files found." }
                delegate: Button {
                    id: option
                    required property var modelData
                    width: options.width - 12; padding: 10
                    contentItem: ColumnLayout {
                        Copy { text: option.modelData.title; Layout.fillWidth: true; elide: Text.ElideMiddle }
                        Caption { text: option.modelData.detail; color: win.accent; Layout.fillWidth: true; wrapMode: Text.Wrap }
                    }
                    background: Rectangle { color: option.hovered || option.visualFocus ? win.hover : win.fieldFill; radius: 8 }
                    onClicked: {
                        download.text = modelData.name
                        variant.text = modelData.variant
                        choices.close()
                    }
                }
            }
            Action { text: "Close"; onClicked: choices.close() }
        }
    }
}
