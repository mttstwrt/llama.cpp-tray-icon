pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// One model on disk: where it came from, what uses it, whether it ran here.
Rectangle {
    id: card
    required property var entry
    required property var ui
    readonly property bool chat: ["llama", "strata", "muse"].includes(entry.backend)
    readonly property string backendName: ({llama: "llama.cpp", strata: "Strata", muse: "Muse", files: "Files"})[entry.backend]
        || ui.serviceName(entry.backend)
    readonly property var chips: {
        let list = []
        if (entry.running) list.push({text: "Running", tone: AiStyle.accent})
        else if (entry.used_by.length) list.push({text: "Selected in " + entry.used_by.map(k => ui.serviceName(k)).join(", "), tone: AiStyle.accent})
        if (entry.worked) list.push({text: "Worked here" + (entry.worked.speed ? " · " + entry.worked.speed + " tok/s" : ""), tone: AiStyle.accent})
        if (entry.update && entry.update.available) list.push({text: "Update", tone: AiStyle.warn})
        if (entry.incomplete) list.push({text: "Incomplete", tone: AiStyle.danger})
        if (entry.kind === "partial") list.push({text: entry.active ? "Downloading?" : "Unfinished", tone: AiStyle.warn})
        if (entry.stale) list.push({text: "Old revision", tone: AiStyle.warn})
        if (entry.modified) list.push({text: "Modified", tone: AiStyle.warn})
        return list
    }
    readonly property string origin: {
        let parts = []
        if (entry.managed) parts.push(entry.source === "own files" ? "Strata, from your own GGUF files" : "Prepared by Strata")
        else if (entry.source) parts.push(entry.source + (entry.revision ? " @ " + entry.revision.slice(0, 7) : ""))
        else if (entry.folder) parts.push("models/" + entry.folder)
        if (entry.shared > 0) parts.push(ui.gb(entry.shared) + " shared with " + entry.shared_with.join(", "))
        if (entry.update && entry.update.available) parts.push("New: " + (entry.update.title || "changed files") + (entry.update.date ? " (" + entry.update.date + ")" : ""))
        return parts.join(" · ")
    }
    implicitHeight: body.implicitHeight + 18
    radius: 12
    color: AiStyle.fieldFill
    border.color: entry.running ? AiStyle.tint(AiStyle.accent, 0.6) : "transparent"

    RowLayout {
        id: body
        anchors.fill: parent
        anchors.margins: 9
        anchors.leftMargin: 12
        spacing: 10
        AiIcon {
            Layout.alignment: Qt.AlignTop
            name: ({strata: "bolt", llama: "memory", muse: "auto_awesome", files: "folder"})[card.entry.backend] || "image"
            size: 18
            color: card.entry.running ? AiStyle.accent : AiStyle.soft
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3
            RowLayout {
                spacing: 8
                AiText { Layout.fillWidth: true; text: card.entry.title; elide: Text.ElideMiddle; font.weight: Font.DemiBold }
                AiText { muted: true; font.pixelSize: 12; text: card.backendName + " · " + card.ui.gb(card.entry.size) }
            }
            Flow {
                visible: card.chips.length > 0
                Layout.fillWidth: true
                spacing: 5
                Repeater {
                    model: card.chips
                    Rectangle {
                        id: chip
                        required property var modelData
                        implicitHeight: 20
                        implicitWidth: chipText.implicitWidth + 14
                        radius: 10
                        color: AiStyle.tint(modelData.tone, 0.18)
                        AiText { id: chipText; anchors.centerIn: parent; text: chip.modelData.text; font.pixelSize: 11; font.weight: Font.DemiBold }
                    }
                }
            }
            AiText {
                visible: text !== ""
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                muted: true
                font.pixelSize: 12
                text: card.origin
            }
        }
        AiAction {
            visible: card.chat && !!card.entry.use && !card.entry.incomplete && !card.entry.used_by.includes(card.entry.backend)
            compact: true
            text: "Use"
            tip: "Select it for " + card.backendName + " on the Chat page"
            onClicked: card.ui.useModel(card.entry)
        }
        AiAction {
            visible: !!(card.entry.update && card.entry.update.available)
            compact: true
            text: "Update"
            glyph: "download"
            tip: "Download the changed files: " + (card.entry.update ? card.entry.update.files.join(", ") : "")
            onClicked: card.ui.reviewModel("model-update", card.entry)
        }
        AiAction {
            compact: true
            quiet: true
            destructive: true
            glyph: "delete"
            fallback: "✕"
            tip: card.entry.running ? "Stop the server first" : "Delete the files only this model uses"
            enabled: !card.entry.running
            Accessible.name: "Delete " + card.entry.title
            onClicked: card.ui.reviewModel("delete", card.entry)
        }
    }
}
