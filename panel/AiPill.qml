import QtQuick

// Service state as a tinted pill with a dot.
Rectangle {
    id: pill
    property string status
    property string label: status
    readonly property color tone: AiStyle.stateColor(status)
    readonly property bool quiet: tone === AiStyle.outline
    implicitHeight: 24
    implicitWidth: row.implicitWidth + 18
    radius: height / 2
    color: AiStyle.tint(tone, quiet ? 0.12 : 0.18)
    Accessible.role: Accessible.StaticText
    Accessible.name: label
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: 7; height: 7; radius: 4
            color: pill.tone
        }
        AiText {
            anchors.verticalCenter: parent.verticalCenter
            text: pill.label
            font.pixelSize: 12
            font.weight: Font.DemiBold
            color: pill.quiet ? AiStyle.soft : AiStyle.ink
        }
    }
}
