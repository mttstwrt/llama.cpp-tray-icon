pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One install option. Selected Strata builds show their parts and choices.
Button {
    id: card
    required property var row
    property bool chosen
    property string ple
    property string drafter
    signal picked()
    signal plePicked(string value)
    signal drafterPicked(string value)
    readonly property bool repo: row.kind === "repo"
    readonly property color tone: row.fit.level === "danger" ? AiStyle.danger : row.fit.level === "warn" ? AiStyle.warn : AiStyle.accent
    readonly property var tags: [
        row.recommended ? (row.backend === "llama" ? "Best fit" : "Recommended") : "",
        row.installed ? "Installed" : "", row.modified ? "Modified" : "", row.experimental ? "Experimental" : ""
    ].filter(t => t)
    padding: 10
    hoverEnabled: true
    Accessible.name: row.title + ". " + row.fit.text
    onClicked: picked()
    background: Rectangle {
        radius: 12
        color: card.chosen ? AiStyle.tint(AiStyle.accent, 0.12) : card.hovered || card.visualFocus ? AiStyle.hover : AiStyle.fieldFill
        border.color: card.chosen ? AiStyle.tint(AiStyle.accent, 0.6) : "transparent"
    }
    contentItem: ColumnLayout {
        spacing: 4
        RowLayout {
            spacing: 8
            AiIcon {
                name: card.repo ? "folder_open" : card.chosen ? "radio_button_checked" : "radio_button_unchecked"
                size: 18
                color: card.chosen ? AiStyle.accent : AiStyle.soft
            }
            AiText { Layout.fillWidth: true; text: card.row.title; elide: Text.ElideMiddle; font.weight: Font.DemiBold }
            Repeater {
                model: card.tags
                Rectangle {
                    id: chip
                    required property string modelData
                    implicitHeight: 20
                    implicitWidth: chipText.implicitWidth + 14
                    radius: 10
                    color: AiStyle.tint(modelData === "Modified" || modelData === "Experimental" ? AiStyle.warn : AiStyle.accent, 0.18)
                    AiText { id: chipText; anchors.centerIn: parent; text: chip.modelData; font.pixelSize: 11; font.weight: Font.DemiBold }
                }
            }
            AiText {
                visible: card.row.size > 0
                muted: true
                font.pixelSize: 12
                font.features: { "tnum": 1 }
                text: card.row.size.toFixed(1) + " GB"
            }
            AiIcon { visible: card.repo; name: "chevron_right"; size: 18; color: AiStyle.soft }
        }
        AiText {
            Layout.fillWidth: true
            Layout.leftMargin: 26
            wrapMode: Text.WordWrap
            font.pixelSize: 12
            color: card.repo ? AiStyle.soft : card.tone
            text: card.row.fit.text + (card.repo ? " · show its files" : "")
        }
        AiText {
            visible: card.chosen && !!card.row.about
            Layout.fillWidth: true
            Layout.leftMargin: 26
            wrapMode: Text.WordWrap
            muted: true
            font.pixelSize: 12
            text: card.row.about
        }

        // Strata parts: what is on disk and what will be downloaded.
        Flow {
            visible: card.chosen && (card.row.parts || []).length > 0
            Layout.fillWidth: true
            Layout.leftMargin: 26
            spacing: 12
            Repeater {
                model: card.row.parts || []
                Row {
                    id: part
                    required property var modelData
                    spacing: 4
                    AiIcon {
                        anchors.verticalCenter: parent.verticalCenter
                        name: part.modelData.have ? "check_circle" : "download"
                        size: 14
                        color: part.modelData.have ? AiStyle.accent : AiStyle.soft
                    }
                    AiText {
                        font.pixelSize: 12
                        muted: true
                        text: part.modelData.name + (part.modelData.have ? " · on disk" : "")
                        ToolTip.visible: tipArea.containsMouse
                        ToolTip.text: part.modelData.file
                        MouseArea { id: tipArea; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                    }
                }
            }
        }
        RowLayout {
            visible: card.chosen && (card.row.drafters || []).length > 0
            Layout.leftMargin: 26
            spacing: 8
            AiText { muted: true; font.pixelSize: 12; text: "Drafter" }
            AiSegmented {
                name: "Drafter"
                implicitHeight: 30
                options: [""].concat(card.row.drafters || [])
                labels: ({"": "Strata's choice", "mtp": "MTP", "dflash2": "DFlash2", "off": "Off"})
                value: card.drafter
                onPicked: value => card.drafterPicked(value)
            }
        }
        RowLayout {
            visible: card.chosen && (card.row.ple || []).length > 0
            Layout.leftMargin: 26
            spacing: 8
            AiText { muted: true; font.pixelSize: 12; text: "PLE table" }
            AiSegmented {
                name: "PLE table"
                implicitHeight: 30
                options: (card.row.ple || []).map(o => o.id)
                labels: {
                    let map = {}
                    for (const o of card.row.ple || []) map[o.id] = o.label
                    return map
                }
                value: card.ple || "default"
                onPicked: value => card.plePicked(value === "default" ? "" : value)
            }
        }
        AiText {
            visible: card.chosen && (card.row.warnings || []).length > 0
            Layout.fillWidth: true
            Layout.leftMargin: 26
            wrapMode: Text.WordWrap
            font.pixelSize: 12
            color: AiStyle.warn
            text: (card.row.warnings || []).join(" ")
        }
    }
}
