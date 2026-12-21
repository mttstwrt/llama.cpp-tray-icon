pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Installed AI apps. OpenCode can also be pointed at the running chat engine.
ScrollView {
    id: page
    required property var ui
    clip: true
    contentWidth: availableWidth
    ColumnLayout {
        width: page.availableWidth - 12
        spacing: 12
        AiActivity { ui: page.ui }
        AiText { text: "Installed applications"; font.weight: Font.Bold }
        GridLayout {
            Layout.fillWidth: true
            columns: 2
            columnSpacing: 12
            rowSpacing: 12
            Repeater {
                model: page.ui.db ? page.ui.db.apps : []
                Button {
                    id: launcher
                    required property var modelData
                    readonly property var target: page.ui.monitor.windowFor(modelData.id)
                    readonly property bool opencode: modelData.id === "opencode"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: 72
                    padding: 12
                    hoverEnabled: true
                    Accessible.name: (target ? "Focus " : "Open ") + modelData.name + ", " + modelData.mode
                    onClicked: page.ui.monitor.open(modelData.id, target)
                    contentItem: RowLayout {
                        spacing: 12
                        AiAppIcon {
                            app: launcher.modelData
                            size: 36
                            focusPolicy: Qt.NoFocus
                            Accessible.ignored: true
                            onActivated: launcher.clicked()
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            AiText { Layout.fillWidth: true; text: launcher.modelData.name; font.weight: Font.Bold; font.pixelSize: 15 }
                            AiText { Layout.fillWidth: true; muted: true; font.pixelSize: 12; text: launcher.target ? "Open · Focus window" : launcher.modelData.mode }
                        }
                        AiAction {
                            visible: launcher.opencode && page.ui.listeningChat !== ""
                            compact: true
                            text: "With " + page.ui.serviceName(page.ui.listeningChat)
                            tip: "Add the running model to OpenCode, then open it"
                            onClicked: page.ui.request("opencode-launch", {}, page.ui.listeningChat)
                        }
                        AiIcon { name: "open_in_new"; fallback: "↗"; size: 18; color: AiStyle.accent }
                    }
                    background: Rectangle {
                        radius: 16
                        color: launcher.hovered || launcher.down ? AiStyle.hover : AiStyle.fill
                        border.color: launcher.visualFocus ? AiStyle.accent : AiStyle.line
                        border.width: launcher.visualFocus ? 2 : 1
                    }
                }
            }
        }
        AiText { visible: !!page.ui.db && !page.ui.db.apps.length; muted: true; text: "No supported apps found on PATH." }
    }
}
