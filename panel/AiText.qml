import QtQuick

Text {
    property bool muted: false
    color: muted ? AiStyle.soft : AiStyle.ink
    font.family: AiStyle.font
    font.pixelSize: muted ? 13 : 15
    font.weight: muted ? Font.Medium : Font.Normal
    textFormat: Text.PlainText
    elide: Text.ElideRight
}
