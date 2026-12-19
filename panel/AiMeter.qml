pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// A memory bar. Segments [{name, value}] are drawn first in distinct tones,
// then the rest of `used` as "other".
RowLayout {
    id: meter
    property string label
    property real used
    property real total
    property var segments: []
    property bool showValue: true
    property int thickness: 6
    readonly property real ratio: total > 0 ? Math.min(1, used / total) : 0
    readonly property var tones: [AiStyle.accent, AiStyle.warn, AiStyle.second, AiStyle.danger]
    readonly property real named: segments.reduce((sum, s) => sum + s.value, 0)
    spacing: 8
    Accessible.role: Accessible.ProgressBar
    Accessible.name: label + " " + used.toFixed(1) + " of " + total.toFixed(1) + " GiB"
    AiText {
        visible: meter.label !== ""
        text: meter.label
        muted: true
        font.pixelSize: 12
        font.weight: Font.DemiBold
    }
    Rectangle {
        id: bar
        Layout.fillWidth: true
        Layout.minimumWidth: 40
        implicitHeight: meter.thickness
        radius: height / 2
        color: AiStyle.fieldFill
        border.color: AiStyle.line
        clip: true
        Row {
            anchors.fill: parent
            Repeater {
                model: meter.segments
                Rectangle {
                    required property var modelData
                    required property int index
                    height: bar.height
                    width: meter.total > 0 ? bar.width * modelData.value / meter.total : 0
                    color: meter.tones[index % meter.tones.length]
                }
            }
            Rectangle {
                height: bar.height
                width: meter.total > 0 ? bar.width * Math.max(0, meter.used - meter.named) / meter.total : 0
                color: meter.segments.length ? AiStyle.outline
                    : meter.ratio > 0.95 ? AiStyle.danger : meter.ratio > 0.85 ? AiStyle.warn : AiStyle.accent
            }
        }
    }
    AiText {
        visible: meter.showValue
        text: meter.total > 0 ? meter.used.toFixed(1) + "/" + (meter.total < 100 ? meter.total.toFixed(1) : Math.round(meter.total)) + "G" : "n/a"
        muted: true
        color: meter.total > 0 && meter.used > meter.total + 0.05 ? AiStyle.danger : AiStyle.soft
        font.pixelSize: 12
        font.features: { "tnum": 1 }
    }
}
