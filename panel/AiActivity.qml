pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: card
    required property var ui
    property bool compact: false
    property bool collapsed: false
    readonly property var monitor: ui.monitor
    readonly property var scoped: monitor.sessions.filter(r => ui.network.location === "All locations" || (r.remote || "This PC") === ui.network.location)
    readonly property var rows: compact ? scoped.filter(r => !["Idle", "Unknown"].includes(r.state)).slice(0, 3) : scoped
    readonly property var providers: ui.network.remote ? [] : compact ? monitor.usage.filter(u => u.windows.length && !u.stale) : monitor.usage
    readonly property bool populated: rows.length > 0 || providers.length > 0
    visible: !compact || (!!monitor.settings.home && populated)
    Layout.fillWidth: true
    implicitHeight: body.implicitHeight + 24
    radius: 18; color: AiStyle.fill; border.color: AiStyle.line

    component Heading: AiText { font.weight: Font.Bold; font.pixelSize: 15 }
    component Note: AiText { muted: true; font.pixelSize: 12 }
    ColumnLayout {
        id: body
        anchors.fill: parent; anchors.margins: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            AiAction {
                visible: card.compact; quiet: true; compact: true
                glyph: card.collapsed ? "expand_more" : "expand_less"
                fallback: card.collapsed ? "+" : "−"
                tip: card.collapsed ? "Expand activity" : "Collapse activity"
                onClicked: card.collapsed = !card.collapsed
            }
            Heading { text: "AI activity" }
            Note {
                Layout.fillWidth: true
                text: card.ui.network.location === "All locations" ? (card.monitor.sessions.length ? card.monitor.summary : "") : card.ui.network.location
                color: card.monitor.attention ? AiStyle.warn : AiStyle.soft
            }
            AiAction {
                compact: true
                text: card.compact ? "View all" : "Monitoring"
                onClicked: card.compact ? card.ui.go("apps") : card.ui.showMonitoring()
            }
        }
        Note {
            Layout.fillWidth: true
            visible: !card.compact && !card.rows.length
            wrapMode: Text.WordWrap
            text: card.monitor.error || (["codex", "claude", "opencode", "antigravity"].some(k => card.monitor.settings[k])
                ? "No session events yet. Start a new session after enabling hooks."
                : "Enable session hooks in Monitoring to see work and approval requests here.")
        }
        Repeater {
            model: card.collapsed ? [] : card.rows
            Rectangle {
                id: session
                required property var modelData
                readonly property var row: modelData
                readonly property string key: card.monitor.appId(row.app)
                readonly property var app: (card.ui.db ? card.ui.db.apps.find(a => a.id === key) : null) || {name: card.monitor.name(row.app)}
                readonly property var target: card.monitor.sessionWindow(row)
                readonly property color tone: card.monitor.tone(row.state)
                readonly property bool waiting: row.state.startsWith("Needs") || row.state === "Error"
                readonly property string line: card.monitor.describe(row, !card.compact)
                Layout.fillWidth: true
                implicitHeight: content.implicitHeight + 10
                radius: 12
                // A session that waits on you stands out from the ones that are busy or done.
                color: waiting ? AiStyle.tint(tone, 0.12) : "transparent"
                border.color: waiting ? AiStyle.tint(tone, 0.45) : "transparent"
                Accessible.role: Accessible.ListItem
                Accessible.name: app.name + (row.project ? ", " + row.project : "") + ", " +
                    card.monitor.label(row.state) + (line ? ", " + line : "") + ", " + card.monitor.age(row)
                RowLayout {
                    id: content
                    anchors.fill: parent
                    anchors.leftMargin: 6
                    anchors.rightMargin: 5
                    spacing: 8
                    AiAppIcon {
                        app: session.app; size: 24
                        onActivated: session.row.remote ? card.ui.showServer(session.row.remote) : card.monitor.open(session.key, session.target)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 1
                        AiText {
                            Layout.fillWidth: true; font.weight: Font.DemiBold; font.pixelSize: 14
                            elide: Text.ElideRight
                            text: session.app.name + (session.row.project ? " · " + session.row.project : "")
                        }
                        Note {
                            Layout.fillWidth: true; visible: !!text; elide: Text.ElideRight
                            text: session.line
                            color: session.row.hint ? AiStyle.warn : AiStyle.soft
                        }
                    }
                    Rectangle {
                        implicitHeight: 24
                        implicitWidth: status.implicitWidth + 18
                        radius: height / 2
                        color: AiStyle.tint(session.tone, 0.18)
                        Row {
                            id: status
                            anchors.centerIn: parent
                            spacing: 5
                            AiIcon {
                                id: glyph
                                anchors.verticalCenter: parent.verticalCenter
                                name: card.monitor.glyph(session.row.state)
                                fallback: "●"; size: 14; color: session.tone
                                RotationAnimation on rotation {
                                    running: session.visible && session.row.state === "Working" && AiStyle.icons
                                    from: 0; to: 360; duration: 2400; loops: Animation.Infinite
                                    onRunningChanged: if (!running) glyph.rotation = 0
                                }
                            }
                            AiText {
                                anchors.verticalCenter: parent.verticalCenter
                                text: card.monitor.label(session.row.state)
                                font.pixelSize: 12; font.weight: Font.DemiBold
                            }
                        }
                    }
                    Note {
                        Layout.preferredWidth: card.compact ? 52 : 64
                        horizontalAlignment: Text.AlignRight
                        text: card.monitor.age(session.row)
                    }
                    AiAction {
                        compact: true; enabled: !!session.row.remote || !!session.target || !!session.app.id
                        text: session.row.remote ? "View" : session.target ? "Focus" : "New"
                        tip: session.row.remote ? "View server" : session.target ? "Focus the host window" : "Open a new terminal session"
                        onClicked: session.row.remote ? card.ui.showServer(session.row.remote) : card.monitor.open(session.key, session.target)
                    }
                }
            }
        }
        RowLayout {
            visible: !card.collapsed && card.providers.length > 0
            Layout.fillWidth: true
            Heading { text: "Usage remaining"; Layout.fillWidth: true }
            AiAction {
                visible: !card.compact; compact: true; quiet: true
                glyph: "refresh"; fallback: "⟳"; tip: "Refresh Codex and reread local Claude usage"
                enabled: !card.monitor.refreshing
                onClicked: card.monitor.refresh(true)
            }
        }
        Repeater {
            model: card.collapsed ? [] : card.providers
            ColumnLayout {
                id: provider
                required property var modelData
                readonly property string name: card.monitor.name(modelData.app)
                Layout.fillWidth: true; spacing: 5
                RowLayout {
                    visible: !card.compact
                    AiText {
                        font.weight: Font.DemiBold; font.pixelSize: 14; Layout.fillWidth: true
                        text: (provider.modelData.app === "codex" ? "OpenAI" : "Anthropic") + " · " + provider.name
                    }
                    Note {
                        text: provider.modelData.updated ? (provider.modelData.stale ? "Stale · " : "Updated ") +
                            card.monitor.elapsed(card.monitor.now - provider.modelData.updated) + " ago" : ""
                    }
                }
                Note {
                    visible: !!text; Layout.fillWidth: true; wrapMode: Text.WordWrap
                    text: provider.modelData.error
                }
                Repeater {
                    model: card.compact ? provider.modelData.windows.slice().sort((a,b) => a.remaining-b.remaining).slice(0,1) : provider.modelData.windows
                    RowLayout {
                        id: limit
                        required property var modelData
                        readonly property real remaining: modelData.remaining
                        readonly property int untilReset: modelData.reset - card.monitor.now
                        Layout.fillWidth: true
                        Note {
                            Layout.preferredWidth: card.compact ? 145 : 72
                            text: (card.compact ? provider.name + " · " : "") + limit.modelData.label
                        }
                        Rectangle {
                            Layout.fillWidth: true; implicitHeight: 7; radius: 4
                            color: AiStyle.tint(AiStyle.ink, 0.12)
                            Rectangle {
                                width: parent.width * limit.remaining/100; height: parent.height; radius: 4
                                color: provider.modelData.stale ? AiStyle.outline : limit.remaining <= 5 ? AiStyle.danger
                                    : limit.remaining <= card.monitor.settings.warning ? AiStyle.warn : AiStyle.accent
                            }
                        }
                        AiText {
                            Layout.preferredWidth: 61; horizontalAlignment: Text.AlignRight
                            font.pixelSize: 13; font.weight: Font.DemiBold
                            text: limit.remaining === 0 && !provider.modelData.stale ? "Limited" : limit.remaining + "%"
                        }
                        Note {
                            Layout.preferredWidth: 123; horizontalAlignment: Text.AlignRight
                            text: !limit.modelData.reset ? "Reset unknown" : limit.untilReset < 86400
                                ? "Resets in " + card.monitor.elapsed(limit.untilReset)
                                : Qt.formatDateTime(new Date(limit.modelData.reset*1000), "ddd h:mm AP")
                        }
                    }
                }
            }
        }
    }
}
