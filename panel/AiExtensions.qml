pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Read-only: the MCP servers and skills each agent app can use, and where they differ.
ScrollView {
    id: page
    required property var ui
    property string tab: "mcp"
    property bool differencesOnly: false
    readonly property var info: ui.extensions || ({})
    readonly property var apps: (info.apps || []).filter(a => tab === "mcp" || a.skills)
    readonly property var all: (tab === "mcp" ? info.mcp : info.skills) || []
    readonly property var rows: differencesOnly ? all.filter(r => differs(r)) : all
    readonly property int cell: 58
    clip: true
    contentWidth: availableWidth

    function differs(row) { return row.variants > 1 || apps.some(a => a.installed && !row.apps[a.id]) }
    function appFor(id) {
        let found = ui.db ? ui.db.apps.find(a => a.id === id) : null
        return found || {name: (info.apps || []).find(a => a.id === id)?.name || id}
    }
    function letter(variant) { return String.fromCharCode(64 + variant) }
    function subtitle(row) {
        if (tab === "skills") return row.description || ""
        let seen = []
        for (let id in row.apps) {
            let e = row.apps[id]
            let text = e.transport + " · " + e.target
            if (!seen.includes(text)) seen.push(text)
        }
        return seen.join("  |  ")
    }
    function explain(row, app) {
        let e = row.apps[app.id]
        if (!e) return app.name + ": " + (app.installed ? "not configured" : "app not installed")
        let parts = tab === "mcp"
            ? [e.origin, e.transport + " " + e.target, e.enabled ? "" : "disabled"]
            : [e.root + (e.linked ? " (linked)" : "")]
        if (e.variant) parts.push("setup " + letter(e.variant) + " of " + row.variants)
        return app.name + ": " + parts.filter(p => p).join(" · ")
    }

    ColumnLayout {
        width: page.availableWidth - 12
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            AiSegmented {
                name: "Inventory"
                options: ["mcp", "skills"]
                labels: ({mcp: "MCP servers · " + (page.info.mcp || []).length,
                          skills: "Skills · " + (page.info.skills || []).length})
                value: page.tab
                onPicked: value => page.tab = value
            }
            Item { Layout.fillWidth: true }
            AiAction {
                compact: true; text: "Differences only"; active: page.differencesOnly
                tip: "Show only items some apps lack or set up differently"
                onClicked: page.differencesOnly = !page.differencesOnly
            }
            AiAction {
                compact: true; quiet: true; glyph: "refresh"; fallback: "⟳"
                tip: "Read the configuration files again"
                onClicked: page.ui.loadExtensions()
            }
        }
        AiText {
            Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
            text: page.tab === "mcp"
                ? "User-level servers, including those of enabled Claude Code plugins. Project files and claude.ai connectors are not listed. Arguments, keys and URL paths are never shown."
                : "The skill folders each app reads, in its order: the first copy of a name wins. Project skills are not listed."
        }
        Repeater {
            model: page.apps.filter(a => a.error)
            AiText {
                required property var modelData
                Layout.fillWidth: true; wrapMode: Text.WordWrap; color: AiStyle.danger; font.pixelSize: 13
                text: modelData.name + " · " + modelData.error
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: table.implicitHeight + 20
            radius: 18; color: AiStyle.fill; border.color: AiStyle.line
            ColumnLayout {
                id: table
                anchors.fill: parent; anchors.margins: 10
                spacing: 0
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    AiText {
                        Layout.fillWidth: true; leftPadding: 6; muted: true; font.pixelSize: 12
                        text: page.tab === "mcp" ? "Server" : "Skill"
                    }
                    Repeater {
                        model: page.apps
                        ColumnLayout {
                            id: head
                            required property var modelData
                            Layout.preferredWidth: page.cell
                            Layout.maximumWidth: page.cell
                            spacing: 0
                            AiAppIcon {
                                Layout.alignment: Qt.AlignHCenter
                                app: page.appFor(head.modelData.id); size: 22
                                opacity: head.modelData.installed ? 1 : 0.45
                                onActivated: page.ui.monitor.open(head.modelData.id, page.ui.monitor.windowFor(head.modelData.id))
                            }
                            AiText {
                                Layout.preferredWidth: page.cell; horizontalAlignment: Text.AlignHCenter
                                muted: true; font.pixelSize: 10
                                text: head.modelData.name.replace(" CLI", "").replace("Claude ", "")
                            }
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.topMargin: 6; implicitHeight: 1; color: AiStyle.line }
                AiText {
                    visible: !page.rows.length
                    Layout.fillWidth: true; Layout.margins: 10; muted: true; wrapMode: Text.WordWrap
                    text: !page.info.apps ? "Reading configuration…"
                        : page.differencesOnly && page.all.length ? "Every app has the same " + (page.tab === "mcp" ? "servers." : "skills.")
                        : page.tab === "mcp" ? "No MCP servers configured." : "No skills found."
                }
                Repeater {
                    model: page.rows
                    Rectangle {
                        id: item
                        required property var modelData
                        required property int index
                        readonly property var row: modelData
                        Layout.fillWidth: true
                        implicitHeight: line.implicitHeight + 12
                        radius: 10
                        color: index % 2 ? "transparent" : AiStyle.tint(AiStyle.ink, 0.03)
                        RowLayout {
                            id: line
                            anchors.fill: parent; anchors.leftMargin: 6
                            spacing: 0
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 1
                                RowLayout {
                                    spacing: 6
                                    AiText { text: item.row.name; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.maximumWidth: 240 }
                                    Rectangle {
                                        visible: item.row.variants > 1
                                        implicitHeight: 18; implicitWidth: setups.implicitWidth + 12; radius: 9
                                        color: AiStyle.tint(AiStyle.warn, 0.2)
                                        AiText {
                                            id: setups
                                            anchors.centerIn: parent
                                            text: item.row.variants + " setups"; font.pixelSize: 11; font.weight: Font.DemiBold
                                        }
                                    }
                                }
                                AiText {
                                    Layout.fillWidth: true; visible: !!text; muted: true; font.pixelSize: 12
                                    text: page.subtitle(item.row)
                                }
                            }
                            Repeater {
                                model: page.apps
                                Item {
                                    id: slot
                                    required property var modelData
                                    readonly property var entry: item.row.apps[modelData.id] || null
                                    readonly property string tip: page.explain(item.row, modelData)
                                    Layout.preferredWidth: page.cell
                                    Layout.maximumWidth: page.cell
                                    implicitHeight: 28
                                    Accessible.role: Accessible.Cell
                                    Accessible.name: tip
                                    HoverHandler { id: hover }
                                    ToolTip.visible: hover.hovered
                                    ToolTip.text: tip
                                    ToolTip.delay: 300
                                    AiIcon {
                                        anchors.centerIn: parent
                                        visible: !slot.entry || !slot.entry.variant
                                        name: !slot.entry ? "remove" : slot.entry.enabled === false ? "block" : "check_circle"
                                        fallback: !slot.entry ? "–" : slot.entry.enabled === false ? "⊘" : "✓"
                                        size: 18
                                        color: !slot.entry ? AiStyle.line : slot.entry.enabled === false ? AiStyle.outline : AiStyle.accent
                                    }
                                    // Apps that share a setup share a letter.
                                    Rectangle {
                                        visible: !!slot.entry && !!slot.entry.variant
                                        anchors.centerIn: parent
                                        width: 20; height: 20; radius: 10
                                        color: slot.entry && slot.entry.variant === 1 ? AiStyle.tint(AiStyle.accent, 0.25) : AiStyle.tint(AiStyle.warn, 0.3)
                                        border.color: slot.entry && slot.entry.variant === 1 ? AiStyle.accent : AiStyle.warn
                                        opacity: slot.entry && slot.entry.enabled === false ? 0.5 : 1
                                        AiText {
                                            anchors.centerIn: parent
                                            text: slot.entry && slot.entry.variant ? page.letter(slot.entry.variant) : ""
                                            font.pixelSize: 11; font.weight: Font.Bold
                                        }
                                    }
                                    AiIcon {
                                        visible: !!slot.entry && !!slot.entry.linked
                                        anchors.right: parent.right; anchors.rightMargin: 8; anchors.top: parent.top
                                        name: "link"; fallback: ""; size: 11; color: AiStyle.soft
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        AiText { text: "Where these come from"; font.weight: Font.Bold; font.pixelSize: 14; Layout.topMargin: 4 }
        Repeater {
            model: page.info.apps || []
            ColumnLayout {
                id: origin
                required property var modelData
                Layout.fillWidth: true
                spacing: 2
                AiText { text: origin.modelData.name; font.pixelSize: 13; font.weight: Font.DemiBold }
                Flow {
                    Layout.fillWidth: true
                    spacing: 4
                    Repeater {
                        model: origin.modelData.sources
                        AiAction {
                            required property var modelData
                            compact: true; quiet: true
                            text: modelData.label
                            enabled: modelData.exists
                            tip: modelData.exists ? "Open " + modelData.path : "Not created yet"
                            onClicked: page.ui.openUrl("file://" + modelData.path)
                        }
                    }
                }
            }
        }
    }
}
