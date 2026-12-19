import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

TextField {
    id: input
    Layout.fillWidth: true
    implicitHeight: 38
    leftPadding: 12
    font.family: AiStyle.font
    font.pixelSize: 14
    color: AiStyle.ink
    selectByMouse: true
    selectionColor: AiStyle.accent
    selectedTextColor: AiStyle.accentInk
    placeholderTextColor: AiStyle.soft
    background: Rectangle {
        color: AiStyle.fieldFill; radius: 10
        border.color: input.activeFocus ? AiStyle.accent : AiStyle.line
        border.width: input.activeFocus ? 2 : 1
    }
}
