pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Where a launch's memory goes: VRAM and RAM bars across the whole device
// (other programs, this launch by part, free, and what the running server
// uses now), what stays on or is read back from the SSD, a verdict, and
// (Strata) a one-click automatic fit. Every part explains itself on hover.
Rectangle {
    id: card
    required property var ui
    readonly property var hint: ui.hint
    readonly property var tiers: hint.tiers || []
    readonly property var verdict: hint.verdict || null
    readonly property color tone: !verdict ? AiStyle.accent : verdict.level === "danger" ? AiStyle.danger
        : verdict.level === "warn" ? AiStyle.warn : AiStyle.accent
    // One tone per kind of memory, the same on every bar: a RAM copy of the
    // experts reads as a faded version of the experts on the card.
    function toneOf(name) {
        if (/^(Experts|Paged experts)/.test(name)) return AiStyle.second
        if (/^KV/.test(name)) return AiStyle.warn
        if (/^(Runtime|Reserve|Engine)/.test(name)) return AiStyle.danger
        return AiStyle.accent
    }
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
                readonly property bool ssd: modelData.name === "SSD"
                readonly property real other: modelData.other || 0
                readonly property var parts: (other >= 0.05 ? [{
                        name: "Other programs", value: other, tone: AiStyle.outline,
                        tip: "Everything else using this memory now: the desktop, apps and other servers. "
                            + "Measured; the running server of this panel is not counted here."
                    }] : []).concat(modelData.parts.filter(p => p.value >= 0.05 && p.kind !== "stays")
                        .map(p => Object.assign({tone: card.toneOf(p.name)}, p)))
                readonly property var stays: modelData.parts.filter(p => p.value >= 0.05 && p.kind === "stays")
                readonly property var reads: modelData.parts.filter(p => p.value >= 0.05 && p.kind !== "stays")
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
                        used: tier.other + tier.modelData.used
                        total: tier.modelData.total
                        segments: tier.parts
                        marker: tier.modelData.now ? tier.other + tier.modelData.now : -1
                    }
                    AiText {
                        visible: tier.ssd
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        font.pixelSize: 12
                        muted: true
                        color: tier.modelData.used >= 0.05 ? AiStyle.warn : AiStyle.soft
                        text: [tier.modelData.used >= 0.05
                                ? "~" + tier.modelData.used.toFixed(1) + " GiB read on demand · " + tier.reads.map(p => p.name).join(", ") : ""]
                            .concat(tier.stays.map(p => p.name + " " + p.value.toFixed(1) + " GiB stays here · " + p.tip))
                            .filter(t => t !== "").join(" · ") || "Nothing read from the SSD"
                        ToolTip.visible: ssdTip.containsMouse && tier.reads.length > 0
                        ToolTip.text: tier.reads.map(p => p.name + ": " + p.tip).join("\n")
                        ToolTip.delay: 450
                        MouseArea { id: ssdTip; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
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
                            spacing: 4
                            ToolTip.visible: legendTip.containsMouse && !!legend.modelData.tip
                            ToolTip.text: legend.modelData.tip || ""
                            ToolTip.delay: 450
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 7; height: 7; radius: 4
                                color: legend.modelData.tone
                                opacity: legend.modelData.dim ? 0.55 : 1
                            }
                            AiText {
                                muted: true
                                font.pixelSize: 11
                                text: legend.modelData.name + " " + legend.modelData.value.toFixed(1)
                                MouseArea { id: legendTip; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                            }
                        }
                    }
                    Row {
                        visible: !!tier.modelData.now
                        spacing: 4
                        ToolTip.visible: nowTip.containsMouse
                        ToolTip.text: "What the running server uses now, measured (RAM without the page cache). "
                            + "The plan counts it as free, since applying restarts the server: compare it with the plan's parts."
                        ToolTip.delay: 450
                        Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 2; height: 9; color: AiStyle.ink }
                        AiText {
                            muted: true
                            font.pixelSize: 11
                            text: "Running now " + (tier.modelData.now || 0).toFixed(1)
                            MouseArea { id: nowTip; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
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
