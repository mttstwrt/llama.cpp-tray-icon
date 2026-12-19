pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Media services of one or more kinds, from the registry in media.py and
// the user's services.json.
ColumnLayout {
    id: page
    required property var ui
    property var kinds: []
    readonly property var about: ({
        image: "Image generation servers. Hosts with model folders can download weights for you.",
        "3d": "3D generation. Add-ons install into a host service and share its port.",
        conversation: "Live, two-way speech. You talk and it answers while it listens.",
        tts: "Text to speech for scripts and apps. OpenAI-compatible servers work with most clients."
    })
    spacing: 12

    Flickable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentHeight: sections.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: sections.implicitHeight > parent.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
        ColumnLayout {
            id: sections
            width: parent.width - 8
            spacing: 10
            Repeater {
                model: page.kinds
                ColumnLayout {
                    id: section
                    required property string modelData
                    readonly property var rows: page.ui.services([modelData])
                    Layout.fillWidth: true
                    Layout.topMargin: page.kinds.indexOf(modelData) > 0 ? 8 : 0
                    spacing: 10
                    AiText {
                        text: (page.ui.db ? page.ui.db.kinds[section.modelData] : section.modelData).toUpperCase()
                        color: AiStyle.accent
                        font.pixelSize: 11
                        font.weight: Font.Bold
                        font.letterSpacing: 0.8
                    }
                    AiText {
                        Layout.fillWidth: true
                        Layout.topMargin: -6
                        muted: true
                        wrapMode: Text.WordWrap
                        text: page.about[section.modelData] || ""
                    }
                    AiText {
                        visible: !section.rows.length
                        muted: true
                        text: "No services of this kind yet. Add one in services.json."
                    }
                    Repeater {
                        model: section.rows
                        Rectangle {
                            id: card
                            required property var modelData
                            readonly property var info: page.ui.serverStates[modelData.id] || ({})
                            readonly property bool addon: !!modelData.host
                            readonly property real vram: (page.ui.usage.services || {})[modelData.id] || 0
                            readonly property string hostName: addon ? page.ui.serviceName(modelData.host) : ""
                            Layout.fillWidth: true
                            implicitHeight: body.implicitHeight + 28
                            radius: 18
                            color: AiStyle.fill
                            border.color: AiStyle.line
                            ColumnLayout {
                                id: body
                                anchors.fill: parent
                                anchors.margins: 14
                                spacing: 6
                                RowLayout {
                                    spacing: 8
                                    AiText { text: card.modelData.name; font.pixelSize: 17; font.weight: Font.Bold }
                                    Rectangle {
                                        visible: card.addon
                                        implicitHeight: 20
                                        implicitWidth: chip.implicitWidth + 14
                                        radius: 10
                                        color: "transparent"
                                        border.color: AiStyle.line
                                        AiText { id: chip; anchors.centerIn: parent; muted: true; font.pixelSize: 11; text: "in " + card.hostName }
                                    }
                                    Item { Layout.fillWidth: true }
                                    AiPill {
                                        status: card.addon ? (card.info.installed ? "Installed" : "")
                                            : card.info.installed ? card.info.state || "" : ""
                                        label: card.addon ? (card.info.installed ? "Installed" : "Not installed")
                                            : !card.info.installed ? "Not set up"
                                            : (card.info.state || "Checking…") + (card.info.port ? " · " + card.info.port : "")
                                    }
                                }
                                AiText {
                                    Layout.fillWidth: true
                                    visible: text !== ""
                                    muted: true
                                    wrapMode: Text.WordWrap
                                    text: card.modelData.note || ""
                                }
                                AiText {
                                    Layout.fillWidth: true
                                    muted: true
                                    font.pixelSize: 12
                                    wrapMode: Text.WordWrap
                                    color: card.info.blocker ? AiStyle.danger : AiStyle.soft
                                    text: card.info.blocker || [
                                        card.info.version ? "Version " + card.info.version : "",
                                        card.modelData.models && card.info.installed ? (card.info.models || 0) + " model files" : "",
                                        card.vram ? "Using " + card.vram.toFixed(1) + " GiB VRAM"
                                            : card.modelData.vram ? "Needs ~" + card.modelData.vram + " GiB VRAM" : ""
                                    ].filter(Boolean).join("  ·  ")
                                }
                                RowLayout {
                                    Layout.topMargin: 4
                                    spacing: 6
                                    AiAction {
                                        visible: !card.addon && !!card.info.installed
                                        glyph: "receipt_long"; fallback: "≡"; quiet: true; tip: "Logs"
                                        onClicked: page.ui.request("logs", {}, card.modelData.id)
                                    }
                                    AiAction {
                                        visible: !!card.modelData.models && !!card.info.installed
                                        text: "Get models"; glyph: "download"; quiet: true
                                        onClicked: page.ui.openPull(card.modelData.id)
                                    }
                                    AiAction {
                                        visible: !!card.info.upgrade
                                        enabled: !card.info.owned
                                        text: "Upgrade"; glyph: "upgrade"; quiet: true
                                        tip: card.info.owned ? "Stop the service first" : "Pull the latest source and dependencies"
                                        onClicked: page.ui.review("upgrade", card.modelData.id)
                                    }
                                    Item { Layout.fillWidth: true }
                                    AiAction {
                                        visible: !!card.info.web_url && (!card.addon || !!card.info.installed)
                                        text: card.addon ? "Open " + card.hostName : "Open"
                                        glyph: "open_in_new"; fallback: "↗"
                                        onClicked: page.ui.openUrl(card.info.web_url)
                                    }
                                    AiAction {
                                        visible: card.addon ? !card.info.installed : !card.info.installed
                                        enabled: !card.addon || !card.info.blocker
                                        text: card.addon ? "Install" : "Set up"
                                        glyph: "download"
                                        active: true
                                        onClicked: page.ui.review("install", card.modelData.id)
                                    }
                                    AiAction {
                                        visible: !card.addon && !!card.info.installed
                                        enabled: !!card.info.state
                                        text: card.info.owned ? "Stop" : "Start"
                                        glyph: card.info.owned ? "stop" : "play_arrow"
                                        fallback: card.info.owned ? "■" : "▶"
                                        active: !card.info.owned
                                        destructive: !!card.info.owned
                                        onClicked: page.ui.request(card.info.owned ? "stop" : "start", {}, card.modelData.id)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    RowLayout {
        spacing: 8
        AiAction {
            text: "Add or edit services"; glyph: "edit"; quiet: true
            onClicked: page.ui.request("services-file")
        }
        AiText {
            Layout.fillWidth: true
            muted: true
            font.pixelSize: 12
            text: "Presets plus your own entries in services.json"
        }
    }
}
