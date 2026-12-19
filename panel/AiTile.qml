import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A dashboard card. Clicking the card opens its page; child actions act in place.
Button {
    id: tile
    property string kind
    property string title
    property string detail
    property string status
    property string statusLabel: status
    default property alias actions: actionRow.data
    implicitHeight: Math.max(150, implicitContentHeight + topPadding + bottomPadding)
    padding: 14
    hoverEnabled: true
    Accessible.name: kind + " " + title + ", " + statusLabel
    contentItem: ColumnLayout {
        spacing: 4
        AiText {
            Layout.fillWidth: true
            text: tile.kind.toUpperCase()
            color: AiStyle.accent
            font.pixelSize: 11
            font.weight: Font.Bold
            font.letterSpacing: 0.8
        }
        AiText {
            Layout.fillWidth: true
            text: tile.title
            font.pixelSize: 17
            font.weight: Font.Bold
        }
        AiPill {
            visible: tile.statusLabel !== ""
            status: tile.status
            label: tile.statusLabel
        }
        AiText {
            Layout.fillWidth: true
            visible: text !== ""
            text: tile.detail
            muted: true
            font.pixelSize: 12
        }
        Item { Layout.fillHeight: true }
        RowLayout {
            id: actionRow
            spacing: 6
        }
    }
    background: Rectangle {
        radius: 18
        color: tile.hovered ? AiStyle.hover : AiStyle.fill
        border.color: tile.visualFocus ? AiStyle.accent : AiStyle.line
        border.width: tile.visualFocus ? 2 : 1
    }
}
