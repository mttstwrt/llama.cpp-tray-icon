pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One-of-many choice shown as a pill track; emits picked(value).
Rectangle {
    id: track
    property var options: []
    property var labels: ({})
    property string value
    property string name
    signal picked(string value)
    implicitHeight: 38
    implicitWidth: row.implicitWidth + 6
    radius: height / 2
    color: AiStyle.fieldFill
    border.color: AiStyle.line
    Accessible.role: Accessible.Grouping
    Accessible.name: name
    RowLayout {
        id: row
        anchors.fill: parent
        anchors.margins: 3
        spacing: 2
        Repeater {
            model: track.options
            Button {
                id: option
                required property string modelData
                readonly property bool chosen: track.value === modelData
                Layout.fillWidth: true
                Layout.fillHeight: true
                implicitWidth: label.implicitWidth + 18
                hoverEnabled: true
                checkable: true
                checked: chosen
                Accessible.name: label.text
                onClicked: track.picked(modelData)
                contentItem: AiText {
                    id: label
                    text: track.labels[option.modelData] || option.modelData
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: option.chosen ? AiStyle.selectedInk : AiStyle.soft
                }
                background: Rectangle {
                    radius: height / 2
                    color: option.chosen ? AiStyle.selectedFill : option.hovered ? AiStyle.hover : "transparent"
                    border.color: option.visualFocus ? AiStyle.ink : "transparent"
                    border.width: 2
                }
            }
        }
    }
}
