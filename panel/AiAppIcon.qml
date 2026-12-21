import QtQuick
import QtQuick.Controls
import Quickshell

// An application's desktop icon, or its initial when no icon is found.
Button {
    id: button
    property var app: ({})
    property int size: 36
    signal activated()
    readonly property string source: resolve(app.icons || [])
    function resolve(names) {
        for (const name of names) {
            const entry = DesktopEntries.byId(name)
            for (const candidate of [entry ? entry.icon : "", name]) {
                const path = candidate ? Quickshell.iconPath(candidate, true) : ""
                if (path) return path
            }
        }
        // A logo the backend ships for apps without a desktop entry or theme icon.
        return app.logo ? "file://" + app.logo : ""
    }
    implicitWidth: size + 8
    implicitHeight: size + 8
    padding: 4
    hoverEnabled: true
    Accessible.name: "Open " + (app.name || "")
    ToolTip.visible: hovered
    ToolTip.text: "Open " + (app.name || "")
    ToolTip.delay: 450
    onClicked: activated()
    contentItem: Item {
        Image {
            id: image
            anchors.fill: parent
            source: button.source
            sourceSize: Qt.size(button.size * 2, button.size * 2)
            fillMode: Image.PreserveAspectFit
            smooth: true
            visible: status === Image.Ready
        }
        Rectangle {
            anchors.fill: parent
            visible: !image.visible
            radius: width / 2
            color: AiStyle.selectedFill
            AiText {
                anchors.centerIn: parent
                text: (button.app.name || "?").charAt(0)
                color: AiStyle.selectedInk
                font.weight: Font.Bold
                font.pixelSize: button.size * 0.45
            }
        }
    }
    background: Rectangle {
        radius: 12
        color: button.hovered ? AiStyle.hover : "transparent"
        border.color: button.visualFocus ? AiStyle.accent : "transparent"
        border.width: 2
    }
}
