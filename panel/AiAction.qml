import QtQuick
import QtQuick.Controls

Button {
    id: button
    property bool active: false
    property bool destructive: false
    property bool quiet: false
    property bool compact: false
    property string glyph
    property string fallback
    property string tip
    readonly property color tint: active ? AiStyle.accentInk : destructive ? AiStyle.danger : AiStyle.ink
    implicitHeight: compact ? 32 : 38
    leftPadding: text ? (glyph ? 12 : 16) : 0
    rightPadding: text ? 16 : 0
    implicitWidth: Math.max(implicitHeight, row.implicitWidth + leftPadding + rightPadding)
    opacity: enabled ? 1 : 0.4
    hoverEnabled: true
    Accessible.name: text || tip
    ToolTip.visible: tip !== "" && hovered
    ToolTip.text: tip
    ToolTip.delay: 450
    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 6
            AiIcon {
                anchors.verticalCenter: parent.verticalCenter
                name: button.glyph; fallback: button.fallback
                size: button.compact ? 17 : 19
                color: button.tint
            }
            AiText {
                anchors.verticalCenter: parent.verticalCenter
                visible: text !== ""
                text: button.text
                color: button.tint
                font.weight: Font.DemiBold
                font.pixelSize: button.compact ? 13 : 14
            }
        }
    }
    background: Rectangle {
        radius: height / 2
        color: button.active ? (button.hovered ? Qt.lighter(AiStyle.accent, 1.08) : AiStyle.accent)
            : button.hovered || button.down ? AiStyle.hover : button.quiet ? "transparent" : AiStyle.fill
        border.color: button.visualFocus ? AiStyle.ink : button.active || button.quiet ? "transparent" : AiStyle.line
        border.width: button.visualFocus ? 2 : 1
        opacity: button.down ? 0.75 : 1
    }
}
