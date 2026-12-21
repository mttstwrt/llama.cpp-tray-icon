import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Button {
    id: item
    property string glyph
    property bool selected: false
    property string status
    property string badge
    Layout.fillWidth: true
    implicitHeight: 40
    leftPadding: 12
    rightPadding: 12
    hoverEnabled: true
    Accessible.name: text + (badge ? ", " + badge + (text === "Apps" ? " need attention" : " updates") : "") + (status ? ", " + status : "")
    contentItem: RowLayout {
        spacing: 10
        AiIcon {
            name: item.glyph
            size: 20
            color: item.selected ? AiStyle.selectedInk : AiStyle.soft
        }
        AiText {
            Layout.fillWidth: true
            text: item.text
            font.weight: Font.DemiBold
            font.pixelSize: 14
            color: item.selected ? AiStyle.selectedInk : AiStyle.ink
        }
        Rectangle {
            visible: item.status !== "" && !item.badge
            implicitWidth: 8; implicitHeight: 8; radius: 4
            color: AiStyle.stateColor(item.status)
        }
        Rectangle {
            visible: item.badge !== ""
            implicitHeight: 20
            implicitWidth: Math.max(20, count.implicitWidth + 10)
            radius: 10
            color: AiStyle.accent
            AiText {
                id: count
                anchors.centerIn: parent
                text: item.badge
                color: AiStyle.accentInk
                font.pixelSize: 11
                font.weight: Font.Bold
            }
        }
    }
    background: Rectangle {
        radius: height / 2
        color: item.selected ? AiStyle.selectedFill : item.hovered ? AiStyle.hover : "transparent"
        border.color: item.visualFocus ? AiStyle.ink : "transparent"
        border.width: 2
    }
}
