import QtQuick
import qs.CustomTheme

Rectangle {
    id: button
    property bool focused: false
    property bool selected: false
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
    MouseArea {
        id: mouse
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        hoverEnabled: true
        onClicked: button.activate()
    }
}
