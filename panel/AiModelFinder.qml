pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Paste a Hugging Face model; pick from what each backend can install for it,
// Strata first. Review install hands the choice to the panel's preview flow.
ColumnLayout {
    id: finder
    required property var ui
    readonly property var found: ui.found || ({})
    readonly property bool busy: ui.busy && ui.operation === "resolve"
    property bool showAll: false
    property string selectedId
    property string ple
    property string drafter
    readonly property var selected: {
        for (const s of found.sections || [])
            for (const r of s.rows) if (r.id === selectedId) return r
        return null
    }
    readonly property var items: {
        let list = []
        for (const s of found.sections || []) {
            let rows = s.rows.filter(r => showAll || r.popular || r.id === selectedId)
            if (!rows.length) continue
            list.push({header: true, id: "h:" + s.id, title: s.title, subtitle: s.subtitle})
            for (const r of rows) list.push(r)
        }
        return list
    }
    spacing: 8

    function find(text) {
        if (text !== undefined) query.text = text
        selectedId = ""
        ui.request("resolve", {query: query.text.trim()}, ui.key)
    }
    function pick(row) {
        if (row.kind === "repo") { find(row.name); return }
        selectedId = row.id
        ple = ""
        drafter = ""
    }
    function reset() {
        query.text = ""
        selectedId = ""
        showAll = false
        query.forceActiveFocus()
    }
    // Preselect the best row when new results arrive.
    onFoundChanged: {
        selectedId = found.preselect || ""
        ple = ""
        drafter = ""
    }

    AiText { text: "Add a model"; font.pixelSize: 20; font.weight: Font.Bold }
    RowLayout {
        spacing: 8
        AiField {
            id: query
            Layout.fillWidth: true
            placeholderText: "Paste a Hugging Face model, e.g. Qwen/Qwen4-35B-A3B"
            Accessible.name: "Model to find"
            onAccepted: finder.find()
        }
        AiAction {
            text: finder.busy ? "Looking…" : "Find"
            glyph: "search"
            active: true
            enabled: !finder.ui.busy
            onClicked: finder.find()
        }
    }
    AiText {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        muted: true
        font.pixelSize: 12
        color: finder.ui.failed && finder.ui.operation === "resolve" ? AiStyle.danger : AiStyle.soft
        text: finder.ui.failed && finder.ui.operation === "resolve" ? finder.ui.message
            : finder.busy ? "Checking Hugging Face and the backends' catalogs…"
            : finder.found.model ? finder.found.model.id + " · " + finder.ui.count(finder.found.model.downloads) + " downloads"
                + (finder.found.model.modified ? " · fine-tune of " + finder.found.model.root : "")
                + (finder.found.memory ? " · " + finder.found.memory : "")
            : finder.found.sections ? (finder.found.memory || "")
            : "Org/repo, a link, or org/repo:Q4_K_M. Base models work best: the panel finds their popular builds."
    }
    Repeater {
        model: finder.found.notes || []
        AiText {
            required property string modelData
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            font.pixelSize: 12
            color: AiStyle.warn
            text: modelData
        }
    }

    ListView {
        id: list
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        spacing: 5
        model: finder.items
        ScrollBar.vertical: ScrollBar {}
        Column {
            visible: !list.count && !finder.busy
            anchors.centerIn: parent
            spacing: 10
            AiText { anchors.horizontalCenter: parent.horizontalCenter; muted: true; text: "Nothing to show yet." }
            AiAction {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: !finder.found.sections
                text: "Browse Strata's catalog"
                glyph: "menu_book"
                quiet: true
                onClicked: finder.find("")
            }
        }
        delegate: Loader {
            id: slot
            required property var modelData
            width: list.width - 12
            sourceComponent: modelData.header ? header : row
            Component {
                id: header
                ColumnLayout {
                    spacing: 0
                    AiText { Layout.topMargin: 6; text: slot.modelData.title; font.pixelSize: 14; font.weight: Font.Bold }
                    AiText { Layout.fillWidth: true; muted: true; font.pixelSize: 12; wrapMode: Text.WordWrap; text: slot.modelData.subtitle }
                }
            }
            Component {
                id: row
                AiModelRow {
                    row: slot.modelData
                    chosen: finder.selectedId === slot.modelData.id
                    ple: finder.ple
                    drafter: finder.drafter
                    onPicked: finder.pick(slot.modelData)
                    onPlePicked: value => finder.ple = value
                    onDrafterPicked: value => finder.drafter = value
                }
            }
        }
    }

    RowLayout {
        spacing: 6
        AiAction {
            visible: (finder.found.hidden || 0) > 0
            text: finder.showAll ? "Popular only" : "Show all · " + finder.found.hidden + " more"
            quiet: true
            compact: true
            onClicked: finder.showAll = !finder.showAll
        }
        AiAction {
            text: "Enter manually"
            quiet: true
            compact: true
            tip: "Type a repository and file pattern, or a Strata family and size"
            onClicked: finder.ui.openPull(finder.selected ? finder.selected.backend : finder.ui.key)
        }
        Item { Layout.fillWidth: true }
        AiAction { text: "Close"; quiet: true; onClicked: finder.ui.closeFinder() }
        AiAction {
            text: "Review install"
            glyph: "download"
            active: true
            enabled: !!finder.selected && !finder.ui.busy
            tip: finder.selected ? "Download " + finder.selected.title + " with " + finder.ui.serviceName(finder.selected.backend) : ""
            onClicked: finder.ui.reviewInstall(finder.selected, {ple: finder.ple, drafter: finder.drafter})
        }
    }
}
