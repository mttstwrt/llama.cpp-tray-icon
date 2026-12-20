pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Chat engines: pick a backend, edit its launch profile, run it.
ColumnLayout {
    id: page
    required property var ui
    readonly property var current: ui.current
    readonly property var choices: ({
        cache: {options: ["f16", "q8_0", "q4_0"], labels: {}},
        kv: {options: ["on", "off"], labels: {on: "On", off: "Off"}},
        dflash: {options: ["auto", "on", "off"], labels: {auto: "Auto", on: "On", off: "Off"}}
    })
    spacing: 12

    ColumnLayout {
        visible: !page.ui.hasEngines
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 10
        Item { Layout.fillHeight: true }
        AiIcon { Layout.alignment: Qt.AlignHCenter; name: "chat"; size: 40; color: AiStyle.soft }
        AiText { Layout.alignment: Qt.AlignHCenter; text: "No chat engine installed"; font.weight: Font.Bold }
        AiText { Layout.alignment: Qt.AlignHCenter; muted: true; text: "Install llama.cpp, Strata or Muse first." }
        AiAction { Layout.alignment: Qt.AlignHCenter; text: "Open Backends"; active: true; onClicked: page.ui.go("backends") }
        Item { Layout.fillHeight: true }
    }

    RowLayout {
        visible: page.ui.hasEngines
        spacing: 8
        Repeater {
            model: page.ui.db ? page.ui.db.installed : []
            Button {
                id: engine
                required property string modelData
                readonly property bool selected: page.ui.key === modelData
                readonly property var info: page.ui.serverStates[modelData] || ({})
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: 62
                leftPadding: 14
                hoverEnabled: true
                Accessible.name: name.text + ", " + (info.state || "checking")
                onClicked: page.ui.selectBackend(modelData)
                background: Rectangle {
                    radius: 16
                    color: engine.selected ? AiStyle.selectedFill : engine.hovered ? AiStyle.hover : AiStyle.fill
                    border.color: engine.visualFocus ? AiStyle.ink : engine.selected ? AiStyle.accent : AiStyle.line
                    border.width: engine.visualFocus ? 2 : 1
                }
                contentItem: ColumnLayout {
                    spacing: 3
                    AiText {
                        id: name
                        Layout.fillWidth: true
                        text: page.ui.serviceName(engine.modelData)
                        font.weight: Font.Bold
                        font.pixelSize: 16
                        color: engine.selected ? AiStyle.selectedInk : AiStyle.ink
                    }
                    RowLayout {
                        spacing: 6
                        Rectangle {
                            implicitWidth: 7; implicitHeight: 7; radius: 4
                            color: AiStyle.stateColor(engine.info.state)
                        }
                        AiText {
                            Layout.fillWidth: true
                            muted: true
                            font.pixelSize: 12
                            color: engine.selected ? AiStyle.selectedInk : AiStyle.soft
                            text: (engine.info.state || "Checking…") + "  ·  " + (engine.info.port || "…")
                                + (engine.info.lan_url ? "  ·  LAN " + engine.info.lan_url.split("/")[2].split(":")[0]
                                   : engine.info.lan ? "  ·  LAN" : "")
                        }
                    }
                }
            }
        }
    }

    ColumnLayout {
        visible: page.ui.hasEngines
        Layout.fillWidth: true
        spacing: 6
        AiText { muted: true; text: page.ui.key === "strata" ? "Run configuration" : "Model file" }
        RowLayout {
            spacing: 8
            AiField {
                text: page.ui.draft.model || ""
                placeholderText: page.ui.key === "muse" ? "Default pulled checkpoint" : "Choose a model or enter a full path"
                Accessible.name: "Model path"
                onTextEdited: page.ui.typedModel(text.trim())
                onEditingFinished: if (text.trim() === page.ui.draft.model) page.ui.draft = Object.assign({}, page.ui.draft)
            }
            AiAction { text: "Browse"; glyph: "folder_open"; onClicked: page.ui.openPicker() }
        }
    }

    GridLayout {
        visible: page.ui.hasEngines
        Layout.fillWidth: true
        columns: 3
        columnSpacing: 12
        rowSpacing: 10
        Repeater {
            model: page.ui.db && page.ui.hasEngines ? Object.keys(page.ui.db.profiles[page.ui.key]).filter(f => f !== "model" && f !== "lan") : []
            ColumnLayout {
                id: setting
                required property string modelData
                readonly property var choice: page.choices[modelData] || null
                readonly property bool tokens: ["context", "resident"].includes(modelData)
                readonly property string inherited: (page.ui.db.defaults[page.ui.draft.model] || {})[modelData] || ""
                // Strata's LAN switch shares the port's cell: both say where the server listens.
                readonly property bool lan: modelData === "port" && "lan" in page.ui.db.profiles[page.ui.key]
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                spacing: 5
                AiText {
                    muted: true; font.pixelSize: 12
                    text: setting.lan ? "Port · reachable from" : page.ui.db.labels[setting.modelData]
                }
                AiSegmented {
                    visible: !!setting.choice
                    Layout.fillWidth: true
                    name: page.ui.db.labels[setting.modelData]
                    options: setting.choice ? setting.choice.options : []
                    labels: setting.choice ? setting.choice.labels : ({})
                    value: page.ui.draft[setting.modelData] || (setting.modelData === "dflash" ? "auto" : "")
                    onPicked: value => page.ui.edit(setting.modelData, value)
                }
                AiAction {
                    visible: setting.tokens
                    Layout.fillWidth: true
                    readonly property string value: page.ui.draft[setting.modelData] || setting.inherited
                    text: (!value ? "Default" : value === "0" ? (setting.modelData === "resident" ? "All" : "Model") : page.ui.label(Number(value))) + "  ▾"
                    Accessible.name: page.ui.db.labels[setting.modelData] + " " + text
                    onClicked: page.ui.chooseTokens(setting.modelData)
                }
                RowLayout {
                    visible: !setting.choice && !setting.tokens
                    spacing: 6
                    AiField {
                        text: page.ui.draft[setting.modelData] || ""
                        Accessible.name: page.ui.db.labels[setting.modelData]
                        placeholderText: setting.modelData === "vision" ? "Optional .ptn" : setting.inherited || "Default"
                        onTextEdited: page.ui.edit(setting.modelData, text.trim())
                    }
                    AiSegmented {
                        visible: setting.lan
                        name: page.ui.db.labels.lan
                        options: ["off", "on"]
                        labels: ({off: "This PC", on: "LAN"})
                        value: page.ui.draft.lan || "off"
                        onPicked: value => page.ui.edit("lan", value)
                    }
                }
            }
        }
    }

    AiPlan {
        visible: page.ui.hasEngines
        Layout.fillWidth: true
        ui: page.ui
    }

    Item { Layout.fillHeight: true; visible: page.ui.hasEngines }

    RowLayout {
        visible: page.ui.hasEngines
        spacing: 6
        AiAction { text: "Add model"; glyph: "download"; quiet: true; onClicked: page.ui.openFinder() }
        AiAction { glyph: "receipt_long"; fallback: "≡"; quiet: true; tip: "Logs"; onClicked: page.ui.request("logs") }
        AiAction {
            glyph: "code"; fallback: "</>"; quiet: true
            tip: page.current.state === "Listening" ? "Set up OpenCode" : "Set up OpenCode · start the server first"
            enabled: page.current.state === "Listening"
            onClicked: page.ui.request("opencode")
        }
        AiAction {
            visible: page.ui.key !== "muse"
            glyph: "open_in_new"; fallback: "↗"; quiet: true
            tip: page.current.web_url ? "Open web UI" : "Web UI · start the server first"
            enabled: !!page.current.web_url
            onClicked: page.ui.openUrl(page.current.web_url)
        }
        Item { Layout.fillWidth: true }
        AiAction { text: "Save"; quiet: true; onClicked: page.ui.request("save", page.ui.draft) }
        AiAction { text: "Stop"; destructive: true; visible: !!page.current.owned; onClicked: page.ui.request("stop") }
        AiAction {
            text: page.current.owned ? "Apply & restart" : "Start"
            glyph: page.current.owned ? "restart_alt" : "play_arrow"
            fallback: "▶"
            active: true
            enabled: !!page.current.installed
            onClicked: page.ui.request(page.current.owned ? "restart" : "start", page.ui.draft)
        }
    }
}
