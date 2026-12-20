pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Every model on disk, grouped by the model it comes from. Sizes count a
// shared file once; Delete removes only what no other model uses.
ColumnLayout {
    id: page
    required property var ui
    readonly property var lib: ui.library || ({})
    readonly property var disk: (lib.disks || [])[0] || null
    spacing: 10

    function gb(bytes) {
        let v = (bytes || 0) / 1e9
        return v >= 100 ? Math.round(v) + " GB" : v.toFixed(1) + " GB"
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            AiMeter {
                Layout.fillWidth: true
                visible: !!page.disk
                label: "Disk"
                thickness: 8
                used: page.disk ? page.disk.used / 1e9 : 0
                total: page.disk ? page.disk.total / 1e9 : 0
                segments: page.disk ? [{name: "Models", value: Math.min(page.lib.total || 0, page.disk.used) / 1e9}] : []
            }
            AiText {
                // Fill and elide: a layout item without fillWidth keeps its full text width as a
                // minimum, and a long disk path then widened every page of the panel.
                Layout.fillWidth: true
                elide: Text.ElideMiddle
                muted: true
                font.pixelSize: 12
                text: !page.lib.groups ? (page.ui.busy ? "Reading model folders…" : "")
                    : "Models use " + page.gb(page.lib.total) + (page.disk ? " · " + page.gb(page.disk.free) + " free on " + page.disk.path : "")
            }
        }
        AiAction { text: "Add model"; glyph: "add"; quiet: true; onClicked: page.ui.openFinder() }
        AiAction {
            text: "Check updates"
            glyph: "update"
            quiet: true
            tip: "Compare downloaded files with their Hugging Face repositories"
            onClicked: page.ui.checkModelUpdates()
        }
    }

    ListView {
        id: list
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        spacing: 6
        model: page.lib.groups || []
        ScrollBar.vertical: ScrollBar {}
        AiText {
            anchors.centerIn: parent
            visible: !list.count && !page.ui.busy
            muted: true
            text: "No models found. Use Add model to get one."
        }
        delegate: ColumnLayout {
            id: group
            required property var modelData
            width: list.width - 12
            spacing: 5
            RowLayout {
                Layout.topMargin: 6
                AiText { Layout.fillWidth: true; text: group.modelData.title; font.pixelSize: 15; font.weight: Font.Bold; elide: Text.ElideRight }
                AiText { muted: true; font.pixelSize: 12; text: page.gb(group.modelData.size) }
            }
            Repeater {
                model: group.modelData.entries
                AiModelEntry {
                    required property var modelData
                    Layout.fillWidth: true
                    entry: modelData
                    ui: page.ui
                }
            }
        }
    }
}
