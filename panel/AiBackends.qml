pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// Chat engine installation, removal and update checks.
ColumnLayout {
    id: page
    required property var ui
    spacing: 12
    RowLayout {
        AiText { Layout.fillWidth: true; muted: true; text: page.ui.lastCheck ? "Last checked " + page.ui.lastCheck : "Not checked yet" }
        AiAction {
            text: page.ui.checking ? "Checking…" : "Check for updates"
            glyph: "sync"; quiet: true
            enabled: !page.ui.checking && page.ui.hasEngines
            onClicked: page.ui.checkUpdates(true)
        }
    }
    Repeater {
        model: page.ui.db ? Object.keys(page.ui.db.names) : []
        Rectangle {
            id: row
            required property string modelData
            readonly property bool installed: page.ui.db.installed.includes(modelData)
            readonly property var update: page.ui.updates[modelData] || ({})
            readonly property var info: page.ui.serverStates[modelData] || ({})
            readonly property bool idle: info.state === "Stopped" || info.state === "Failed"
            Layout.fillWidth: true
            implicitHeight: body.implicitHeight + 28
            radius: 18
            color: AiStyle.fill
            border.color: AiStyle.line
            RowLayout {
                id: body
                anchors.fill: parent
                anchors.margins: 14
                spacing: 8
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    AiText { text: page.ui.db.names[row.modelData]; font.weight: Font.Bold; font.pixelSize: 16 }
                    AiText {
                        Layout.fillWidth: true
                        muted: true
                        wrapMode: Text.WordWrap
                        text: row.installed && row.update.version
                            ? "Installed · " + (row.modelData === "strata" ? row.update.version.slice(0, 10) : row.update.version)
                            : ({llama: "Arch CUDA package · paru", strata: "Source checkout · Git", muse: "CUDA · uv tool · Python 3.12"})[row.modelData]
                    }
                    AiText {
                        Layout.fillWidth: true
                        visible: row.installed
                        muted: true
                        font.pixelSize: 12
                        color: row.update.available ? AiStyle.accent : AiStyle.soft
                        text: row.update.message || (page.ui.checking ? "Checking…" : "Not checked")
                    }
                }
                AiAction {
                    visible: row.installed && !!row.update.available
                    active: true
                    enabled: row.idle && !page.ui.checking
                    text: "Update"
                    tip: row.idle ? "" : "Stop the server first"
                    onClicked: page.ui.review("update", row.modelData)
                }
                AiAction {
                    visible: row.modelData === "strata" && row.installed
                    text: "Setup"; quiet: true
                    onClicked: page.ui.review("install", row.modelData)
                }
                AiAction {
                    text: row.installed ? "Uninstall" : "Install"
                    destructive: row.installed
                    active: !row.installed
                    quiet: row.installed
                    onClicked: page.ui.review(row.installed ? "remove" : "install", row.modelData)
                }
            }
        }
    }
    Item { Layout.fillHeight: true }
}
