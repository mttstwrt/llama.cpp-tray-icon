pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Dashboard: GPU memory by service, then one tile per chat engine group,
// media service and the app launcher.
ColumnLayout {
    id: home
    required property var ui
    readonly property var usage: ui.usage
    readonly property var gpu: usage.gpu || null
    readonly property var held: Object.keys(usage.services || {}).map(k => ({name: ui.serviceName(k), value: usage.services[k]}))
    spacing: 14

    AiActivity { ui: home.ui; compact: true }

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: memory.implicitHeight + 28
        radius: 18
        color: AiStyle.fill
        border.color: AiStyle.line
        ColumnLayout {
            id: memory
            anchors.fill: parent
            anchors.margins: 14
            spacing: 8
            RowLayout {
                AiIcon { name: "memory"; size: 18; color: AiStyle.soft }
                AiText { text: "GPU memory"; font.weight: Font.Bold }
                Item { Layout.fillWidth: true }
                AiText {
                    muted: true
                    text: home.gpu ? home.gpu.used.toFixed(1) + " of " + home.gpu.total.toFixed(1) + " GiB in use"
                        : home.usage.gpu_note || "Unavailable"
                }
            }
            AiMeter {
                Layout.fillWidth: true
                visible: !!home.gpu
                thickness: 12
                showValue: false
                used: home.gpu ? home.gpu.used : 0
                total: home.gpu ? home.gpu.total : 0
                segments: home.held
            }
            Flow {
                Layout.fillWidth: true
                spacing: 14
                Repeater {
                    model: home.held
                    Row {
                        id: entry
                        required property var modelData
                        required property int index
                        spacing: 6
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 8; height: 8; radius: 4
                            color: [AiStyle.accent, AiStyle.warn, AiStyle.second, AiStyle.danger][entry.index % 4]
                        }
                        AiText { muted: true; font.pixelSize: 12; text: entry.modelData.name + " " + entry.modelData.value.toFixed(1) + "G" }
                    }
                }
                Row {
                    visible: !!home.gpu
                    spacing: 6
                    Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 8; height: 8; radius: 4; color: AiStyle.outline }
                    AiText {
                        muted: true; font.pixelSize: 12
                        text: home.gpu ? "Other " + Math.max(0, home.gpu.used - home.held.reduce((s, h) => s + h.value, 0)).toFixed(1)
                            + "G · Free " + (home.gpu.total - home.gpu.used).toFixed(1) + "G" : ""
                    }
                }
                AiText {
                    muted: true; font.pixelSize: 12
                    text: home.usage.ram ? "RAM " + home.usage.ram.used.toFixed(1) + " of " + home.usage.ram.total.toFixed(1) + " GiB" : ""
                }
            }
        }
    }

    Flickable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentHeight: tiles.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: tiles.implicitHeight > parent.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
        GridLayout {
            id: tiles
            width: parent.width
            columns: 3
            rowSpacing: 12
            columnSpacing: 12

            Repeater {
                model: home.ui.network.selected
                Button {
                    id: host
                    required property var modelData
                    readonly property var info: home.ui.network.status[modelData.id] || {}
                    readonly property int failures: (info.jobs || []).filter(j => ["failed","error","blocked_config"].includes(j.state)).length
                    readonly property var clients: home.ui.network.consumers(modelData.id)
                    readonly property string summary: {
                        let parts = []
                        if (failures) parts.push(failures+" failed job"+(failures === 1 ? "" : "s"))
                        else if (info.jobs) parts.push(info.jobs.length+" scheduled jobs")
                        for (let gpu of home.ui.network.hardware(modelData))
                            parts.push(gpu.name+" "+(gpu.used/1024).toFixed(1)+"/"+(gpu.total/1024).toFixed(1)+" GiB")
                        for (let s of info.services || []) parts.push(s.id+" · "+s.state)
                        if (info.models?.length) parts.push(info.models.length+" models")
                        if (clients.length) parts.push(clients.length+" configured")
                        if (info.error && info.last) parts.push("Last seen "+info.last)
                        return parts.join("   ·   ") || modelData.kind
                    }
                    Layout.columnSpan: 3
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 58
                    horizontalPadding: 14
                    Accessible.name: modelData.name+" "+modelData.id+" "+summary
                    onClicked: home.ui.showServer(modelData.name,modelData.kind === "hermes" ? "hermes" : "servers")
                    background: Rectangle {
                        color: host.hovered ? AiStyle.hover : AiStyle.fill
                        radius: 14; border.color: host.visualFocus ? AiStyle.accent : AiStyle.line
                    }
                    contentItem: RowLayout {
                        AiIcon { name: host.modelData.kind === "hermes" ? "smart_toy" : "dns"; size: 20; color: AiStyle.soft }
                        ColumnLayout {
                            spacing: 1
                            AiText { Layout.fillWidth: true; text: host.modelData.name+" / "+host.modelData.id; font.weight: Font.DemiBold }
                            AiText { Layout.fillWidth: true; text: host.summary; muted: true; color: host.failures ? AiStyle.warn : AiStyle.soft }
                        }
                        AiText {
                            Layout.maximumWidth: 180
                            text: host.info.error || host.info.state || "Checking…"
                            muted: true; color: host.info.error ? AiStyle.danger : AiStyle.accent
                        }
                    }
                }
            }
            AiTile {
                id: chat
                readonly property string engine: home.ui.activeChat
                readonly property var info: home.ui.serverStates[engine] || ({})
                readonly property string model: ((home.ui.db && home.ui.db.profiles[engine]) || {}).model || ""
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                kind: "Chat"
                title: home.ui.hasEngines ? home.ui.serviceName(engine) : "No engine"
                status: info.state || ""
                statusLabel: home.ui.hasEngines ? (info.state || "Checking…") + (info.owned ? " · " + info.port : "") : "Not installed"
                detail: !home.ui.hasEngines ? "Install one under Backends" : model ? model.split("/").pop() : "Default model"
                onClicked: {
                    if (home.ui.hasEngines) home.ui.selectBackend(engine)
                    home.ui.go(home.ui.hasEngines ? "chat" : "backends")
                }
                AiAction {
                    visible: home.ui.hasEngines
                    compact: true
                    glyph: chat.info.owned ? "stop" : "play_arrow"
                    fallback: chat.info.owned ? "■" : "▶"
                    tip: chat.info.owned ? "Stop" : "Start with saved settings"
                    active: !chat.info.owned
                    enabled: !!chat.info.installed
                    onClicked: home.ui.request(chat.info.owned ? "stop" : "start",
                                               chat.info.owned ? {} : home.ui.db.profiles[chat.engine], chat.engine)
                }
                AiAction {
                    visible: !!chat.info.web_url
                    compact: true; glyph: "open_in_new"; fallback: "↗"; tip: "Open web UI"
                    onClicked: Qt.openUrlExternally(chat.info.web_url)
                }
            }

            Repeater {
                model: home.ui.db ? home.ui.db.services : []
                AiTile {
                    id: card
                    required property var modelData
                    readonly property var info: home.ui.serverStates[modelData.id] || ({})
                    readonly property bool addon: !!modelData.host
                    readonly property real vram: (home.usage.services || {})[modelData.id] || 0
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    kind: (home.ui.db.kinds[modelData.kind] || modelData.kind)
                    title: modelData.name
                    status: addon ? (info.installed ? "Installed" : "") : info.installed ? info.state || "" : ""
                    statusLabel: addon ? (info.installed ? "Installed" : "Not installed")
                        : !info.installed ? "Not set up" : (info.state || "Checking…") + (info.owned ? " · " + info.port : "")
                    detail: addon ? "Runs inside " + home.ui.serviceName(modelData.host)
                        : vram ? vram.toFixed(1) + " GiB VRAM" : modelData.vram ? "Needs ~" + modelData.vram + " GiB VRAM" : ""
                    onClicked: home.ui.go(home.ui.pageFor(modelData.kind))
                    AiAction {
                        visible: !card.addon && !!card.info.installed
                        compact: true
                        active: !card.info.owned
                        glyph: card.info.owned ? "stop" : "play_arrow"
                        fallback: card.info.owned ? "■" : "▶"
                        tip: card.info.owned ? "Stop" : "Start"
                        onClicked: home.ui.request(card.info.owned ? "stop" : "start", {}, card.modelData.id)
                    }
                    AiAction {
                        visible: !card.info.installed && !card.addon
                        compact: true; text: "Set up"
                        onClicked: home.ui.go(home.ui.pageFor(card.modelData.kind))
                    }
                    AiAction {
                        visible: !!card.info.web_url && (!card.addon || !!card.info.installed)
                        compact: true; glyph: "open_in_new"; fallback: "↗"
                        tip: card.addon ? "Open " + home.ui.serviceName(card.modelData.host) : "Open web UI"
                        onClicked: Qt.openUrlExternally(card.info.web_url)
                    }
                }
            }

            AiTile {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                kind: "Apps"
                title: home.ui.db ? home.ui.db.apps.length + " installed" : "Apps"
                statusLabel: ""
                onClicked: home.ui.go("apps")
                Repeater {
                    model: home.ui.db ? home.ui.db.apps.slice(0, 4) : []
                    AiAppIcon {
                        required property var modelData
                        app: modelData
                        size: 30
                        onActivated: home.ui.monitor.open(modelData.id, home.ui.monitor.windowFor(modelData.id))
                    }
                }
            }
        }
    }
}
