pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Every place AI engines, models and caches live, and what can be cleaned up.
// A catalog only: nothing moves. Cleanups run after a reviewed command.
ColumnLayout {
    id: page
    required property var ui
    readonly property var info: ui.storage || ({})
    readonly property var disk: (info.disks || [])[0] || null
    readonly property var tips: info.suggestions || []
    spacing: 10

    function short(path) { return (path || "").replace(/^\/home\/[^\/]+/, "~") }
    function size(row) { return row.size === null || row.size === undefined ? "Not measured" : ui.gb(row.size) }
    function ago(when) {
        if (!when) return ""
        let minutes = Math.round((Date.now() / 1000 - when) / 60)
        return minutes < 60 ? (minutes <= 1 ? "just now" : minutes + " min ago")
            : minutes < 2880 ? Math.round(minutes / 60) + " h ago" : Math.round(minutes / 1440) + " days ago"
    }

    component Chip: Rectangle {
        id: chip
        property string text
        property color tone: AiStyle.accent
        implicitHeight: 20
        implicitWidth: chipText.implicitWidth + 14
        radius: 10
        color: AiStyle.tint(tone, 0.18)
        AiText { id: chipText; anchors.centerIn: parent; text: chip.text; font.pixelSize: 11; font.weight: Font.DemiBold }
    }
    component Heading: AiText { Layout.topMargin: 8; font.pixelSize: 15; font.weight: Font.Bold }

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
                segments: page.disk && page.info.total ? [{name: "AI", value: Math.min(page.info.total, page.disk.used) / 1e9}] : []
            }
            AiText {
                Layout.fillWidth: true
                muted: true
                font.pixelSize: 12
                elide: Text.ElideMiddle
                text: !page.info.home ? (page.ui.busy ? "Reading locations…" : "")
                    : "AI home " + page.short(page.info.home)
                        + (page.info.total ? " · AI uses " + page.ui.gb(page.info.total) : "")
                        + (page.disk ? " · " + page.ui.gb(page.disk.free) + " free" : "")
            }
        }
        AiAction {
            glyph: "folder_open"; quiet: true; tip: "Open the AI home"
            enabled: !!page.info.home
            onClicked: page.ui.openUrl("file://" + page.info.home)
        }
        AiAction { text: "Add location"; glyph: "create_new_folder"; quiet: true; onClicked: page.ui.openLocations() }
        AiAction {
            text: "Scan"
            glyph: "data_usage"
            quiet: true
            tip: "Measure every location and look for duplicate model files. Takes a minute on large folders."
            onClicked: page.ui.scanStorage()
        }
    }

    ScrollView {
        id: scroll
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: scroll.availableWidth - 12
            spacing: 6

            Heading {
                text: "Cleanup" + (page.info.reclaimable ? " · " + page.ui.gb(page.info.reclaimable) + " can be freed" : "")
            }
            AiText {
                visible: !page.tips.length
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                muted: true
                font.pixelSize: 12
                text: page.info.scanned ? "Nothing to clean up. Last scan " + page.ago(page.info.scanned) + "."
                    : "Scan to measure sizes and find duplicate model files. Unfinished downloads show up here right away."
            }
            Repeater {
                model: page.tips
                Rectangle {
                    id: item
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: itemBody.implicitHeight + 18
                    radius: 12
                    color: AiStyle.fieldFill
                    RowLayout {
                        id: itemBody
                        anchors.fill: parent
                        anchors.margins: 9
                        anchors.leftMargin: 12
                        spacing: 10
                        AiIcon {
                            Layout.alignment: Qt.AlignTop
                            name: item.modelData.kind === "partial" ? "file_download_off" : "content_copy"
                            fallback: "•"
                            size: 18
                            color: AiStyle.soft
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 3
                            RowLayout {
                                AiText { Layout.fillWidth: true; text: item.modelData.title; elide: Text.ElideMiddle; font.weight: Font.DemiBold }
                                AiText { muted: true; font.pixelSize: 12; visible: item.modelData.size > 0; text: page.ui.gb(item.modelData.size) }
                            }
                            AiText {
                                Layout.fillWidth: true
                                wrapMode: Text.WrapAnywhere
                                muted: true
                                font.pixelSize: 12
                                text: item.modelData.detail
                            }
                        }
                        AiAction {
                            visible: !!item.modelData.action
                            compact: true
                            destructive: item.modelData.action === "delete"
                            text: item.modelData.action === "reflink" ? "Store once" : "Delete"
                            enabled: !item.modelData.running
                            tip: item.modelData.running ? "Stop the server that uses this file first"
                                : item.modelData.action === "reflink" ? "Keep both paths and store the data once"
                                : "Delete after you review the command"
                            onClicked: page.ui.reviewCleanup(item.modelData)
                        }
                    }
                }
            }

            Repeater {
                model: page.info.kinds || []
                ColumnLayout {
                    id: group
                    required property var modelData
                    readonly property var rows: (page.info.locations || []).filter(r => r.kind === modelData.id)
                    Layout.fillWidth: true
                    visible: rows.length > 0
                    spacing: 6
                    Heading { text: group.modelData.label }
                    Repeater {
                        model: group.rows
                        Rectangle {
                            id: place
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: placeBody.implicitHeight + 18
                            radius: 12
                            color: AiStyle.fieldFill
                            RowLayout {
                                id: placeBody
                                anchors.fill: parent
                                anchors.margins: 9
                                anchors.leftMargin: 12
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 3
                                    RowLayout {
                                        spacing: 8
                                        AiText { Layout.fillWidth: true; text: place.modelData.name; elide: Text.ElideRight; font.weight: Font.DemiBold }
                                        AiText {
                                            muted: true
                                            font.pixelSize: 12
                                            text: page.size(place.modelData) + (place.modelData.measured ? " · " + page.ago(place.modelData.measured) : "")
                                        }
                                    }
                                    Flow {
                                        Layout.fillWidth: true
                                        spacing: 5
                                        Chip {
                                            text: place.modelData.in_home ? "In AI home" : "Elsewhere"
                                            tone: place.modelData.in_home ? AiStyle.accent : AiStyle.soft
                                        }
                                        Chip { visible: !!place.modelData.missing; text: "Missing"; tone: AiStyle.danger }
                                    }
                                    AiText { Layout.fillWidth: true; muted: true; font.pixelSize: 12; elide: Text.ElideMiddle; text: page.short(place.modelData.path) }
                                    AiText {
                                        visible: text !== ""
                                        Layout.fillWidth: true
                                        wrapMode: Text.WordWrap
                                        muted: true
                                        font.pixelSize: 12
                                        text: place.modelData.note
                                    }
                                }
                                AiAction {
                                    visible: !!place.modelData.clean
                                    compact: true
                                    text: "Clean"
                                    glyph: "cleaning_services"
                                    tip: "Review the clean command"
                                    onClicked: page.ui.reviewClean(place.modelData)
                                }
                                AiAction {
                                    compact: true
                                    quiet: true
                                    glyph: "folder_open"
                                    fallback: "↗"
                                    tip: "Open folder"
                                    enabled: !place.modelData.missing
                                    Accessible.name: "Open " + place.modelData.name
                                    onClicked: page.ui.openUrl("file://" + place.modelData.path)
                                }
                                AiAction {
                                    visible: !place.modelData.builtin
                                    compact: true
                                    quiet: true
                                    glyph: "remove_circle_outline"
                                    fallback: "✕"
                                    tip: "Remove from the catalog. The folder stays."
                                    Accessible.name: "Remove " + place.modelData.name + " from the catalog"
                                    onClicked: page.ui.removeLocation(place.modelData)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
