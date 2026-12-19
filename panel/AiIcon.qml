import QtQuick

// A Material Icons ligature, or a short text fallback without the font.
Text {
    property string name
    property string fallback
    property int size: 20
    text: AiStyle.icons ? name : fallback
    visible: text !== ""
    color: AiStyle.ink
    font.family: AiStyle.icons ? "Material Icons" : AiStyle.font
    font.pixelSize: size
    textFormat: Text.PlainText
    horizontalAlignment: Text.AlignHCenter
    verticalAlignment: Text.AlignVCenter
    Accessible.ignored: true
}
