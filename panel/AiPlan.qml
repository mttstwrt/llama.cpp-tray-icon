pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// Where a launch's memory goes: VRAM and RAM bars by part, what is read back
// from the SSD, a verdict, and (Strata) a one-click automatic fit.
Rectangle {
    id: card
    required property var ui
    readonly property var hint: ui.hint
    readonly property var tiers: hint.tiers || []
    readonly property var verdict: hint.verdict || null
    readonly property color tone: !verdict ? AiStyle.accent : verdict.level === "danger" ? AiStyle.danger
        : verdict.level === "warn" ? AiStyle.warn : AiStyle.accent
    implicitHeight: body.implicitHeight + 24
    radius: 14
    color: AiStyle.tint(tone, 0.08)
    border.color: AiStyle.tint(tone, 0.35)

    ColumnLayout {
        id: body
        anchors.fill: parent
        anchors.margins: 12
        spacing: 7

        RowLayout {
            spacing: 8
            AiIcon {
                name: !card.verdict ? "insights" : card.verdict.level === "ok" ? "check_circle" : "warning_amber"
                size: 18
                color: card.tone
            }
            AiText {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                font.pixelSize: 13
                font.weight: Font.DemiBold
                color: card.verdict ? AiStyle.ink : AiStyle.soft
                text: card.verdict ? card.verdict.text
                    : card.hint.note ? card.ui.tokenSummary : "Select a model to see where its memory goes."
            }
            AiAction {
                visible: !!card.hint.auto
                compact: true
                active: true
                text: "Auto"
                glyph: "auto_fix_high"
                tip: card.hint.auto ? "Set " + card.hint.auto.note : ""
                onClicked: card.ui.applyAuto()
            }
        }

        Repeater {
            model: card.tiers
            ColumnLayout {
                id: tier
                required property var modelData
                readonly property var parts: modelData.parts.filter(p => p.value >= 0.05)
                readonly property bool ssd: modelData.name === "SSD"
                Layout.fillWidth: true
                spacing: 3
                RowLayout {
                    spacing: 8
                    AiText {
                        Layout.preferredWidth: 34
                        text: tier.modelData.name
                        muted: true
                        font.pixelSize: 12
                        font.weight: Font.Bold
                    }
                    AiMeter {
                        visible: !tier.ssd
                        Layout.fillWidth: true
                        thickness: 8
                        used: tier.modelData.used
                        total: tier.modelData.total
                        segments: tier.parts
                    }
                    AiText {
                        visible: tier.ssd
                        Layout.fillWidth: true
                        font.pixelSize: 12
                        muted: true
                        color: tier.modelData.used >= 0.05 ? AiStyle.warn : AiStyle.soft
                        text: tier.modelData.used >= 0.05
                            ? "~" + tier.modelData.used.toFixed(1) + " GiB read on demand · " + tier.parts.map(p => p.name).join(", ")
                            : "Nothing read from the SSD"
                    }
                }
                Flow {
                    visible: !tier.ssd
                    Layout.fillWidth: true
                    Layout.leftMargin: 42
                    spacing: 10
                    Repeater {
                        model: tier.parts
                        Row {
                            id: legend
                            required property var modelData
                            required property int index
                            spacing: 4
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 7; height: 7; radius: 4
                                color: [AiStyle.accent, AiStyle.warn, AiStyle.second, AiStyle.danger][legend.index % 4]
                            }
                            AiText {
                                muted: true
                                font.pixelSize: 11
                                text: legend.modelData.name + " " + legend.modelData.value.toFixed(1)
                            }
                        }
                    }
                }
            }
        }

        AiText {
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            muted: true
            font.pixelSize: 11
            text: card.tiers.length ? card.hint.capacity || card.hint.note || "" : ""
        }
    }
}
