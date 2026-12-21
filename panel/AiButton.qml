import QtQuick
import QtQuick.Controls
import qs.CustomTheme

Rectangle {
    id: button
    property bool focused: false
    property bool selected: false
    property var monitor: null
    ToolTip.visible: mouse.containsMouse && !!monitor
    ToolTip.delay: 450
    ToolTip.text: monitor ? monitor.tooltip : ""
    signal clicked()
    function activate(): void { clicked() }
    implicitWidth: 52
    implicitHeight: 30
    radius: 15
    readonly property bool highlight: selected || focused || mouse.containsMouse
    color: highlight ? Theme.primary : Theme.primary_container
    Accessible.name: "AI control panel"
    Accessible.role: Accessible.Button
    Accessible.onPressAction: activate()
    Row {
        anchors.centerIn: parent
        spacing: 5
        Row {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Repeater {
                model: [6, 12, 16, 9]
                Rectangle {
                    required property int modelData
                    y: (16-height)/2; width: 2; height: modelData; radius: 1
                    color: button.highlight ? Theme.on_primary : Theme.on_primary_container
                }
            }
        }
        Text {
            text: "AI"; font.family: Theme.fontFamily; font.pixelSize: 13
            color: button.highlight ? Theme.on_primary : Theme.on_primary_container
        }
    }
    Rectangle {
        readonly property int count: button.monitor ? button.monitor.attention : 0
        visible: !!button.monitor && !!button.monitor.settings.badge && (count > 0 || button.monitor.working > 0)
        anchors.right: parent.right; anchors.top: parent.top
        anchors.rightMargin: -2; anchors.topMargin: -2
        width: count ? Math.max(16, number.implicitWidth + 6) : 9
        height: count ? 16 : 9
        radius: height / 2
        color: count ? "#ffbf55" : Theme.primary
        border.color: Theme.on_primary
        Text {
            id: number
            anchors.centerIn: parent
            text: parent.count || ""
            font.pixelSize: 11; font.bold: true; color: "#352100"
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        hoverEnabled: true
        onClicked: button.activate()
    }
}
