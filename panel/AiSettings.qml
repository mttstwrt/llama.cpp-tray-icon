pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Choices about this PC: where new installs and downloads go, and which
// terminal runs reviewed commands. An environment variable overrides each.
ColumnLayout {
    id: page
    required property var ui
    readonly property var info: ui.preferences || ({})
    readonly property bool loaded: !!info.home
    readonly property var term: info.terminal || ({})
    readonly property var presets: (term.choices || []).map(c => c.id)
    // "" is Automatic, otherwise an installed terminal's id or "custom".
    property string termMode: ""
    readonly property string termValue: termMode === "custom" ? customTerm.text.trim() : termMode
    readonly property var edits: {
        if (!loaded) return {}
        let found = {}
        if (homeField.text.trim() !== info.home.stored) found.home = homeField.text.trim()
        if (modelsField.text.trim() !== info.models.stored) found.models = modelsField.text.trim()
        if (termValue !== term.stored) found.terminal = termValue
        return found
    }
    readonly property bool changed: Object.keys(edits).length > 0
    spacing: 10

    function short(path) { return (path || "").replace(/^\/home\/[^\/]+/, "~") }
    function reset() {
        if (!loaded) return
        homeField.text = info.home.stored
        modelsField.text = info.models.stored
        let stored = term.stored || ""
        termMode = stored === "" || presets.includes(stored) ? stored : "custom"
        customTerm.text = termMode === "custom" ? stored : ""
    }
    onInfoChanged: reset()

    component Card: Rectangle {
        default property alias content: body.data
        Layout.fillWidth: true
        implicitHeight: body.implicitHeight + 28
        radius: 18
        color: AiStyle.fill
        border.color: AiStyle.line
        ColumnLayout { id: body; anchors.fill: parent; anchors.margins: 14; spacing: 6 }
    }
    component Heading: AiText { font.pixelSize: 16; font.weight: Font.Bold }
    component Note: AiText { Layout.fillWidth: true; muted: true; font.pixelSize: 12; wrapMode: Text.WordWrap }

    AiText {
        visible: !page.loaded
        muted: true
        text: page.ui.busy ? "Reading settings…" : ""
    }

    ScrollView {
        id: scroll
        visible: page.loaded
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: scroll.availableWidth - 12
            spacing: 10

            Card {
                Heading { text: "AI home" }
                AiText {
                    Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                    text: "New image, 3D and voice services, a new Strata checkout and model downloads go here. "
                        + "Nothing moves: earlier installs keep working where they are."
                }
                RowLayout {
                    Layout.fillWidth: true
                    AiField {
                        id: homeField
                        enabled: page.loaded && !page.info.home.env
                        placeholderText: page.loaded ? page.info.home.default : ""
                        Accessible.name: "AI home"
                    }
                    AiAction {
                        glyph: "folder_open"; fallback: "↗"; quiet: true; tip: "Open the AI home"
                        onClicked: page.ui.openUrl("file://" + page.info.home.value)
                    }
                }
                Note {
                    text: !page.loaded ? ""
                        : page.info.home.env ? "Set by " + page.info.home.env + " to " + page.short(page.info.home.value) + ". Unset it to choose here."
                        : "Blank uses " + page.short(page.info.home.default) + ", the folder that holds the panel."
                }
                Note {
                    visible: page.loaded && page.info.former.length > 0
                    text: page.loaded ? "Also checked for earlier installs: " + page.info.former.map(p => page.short(p)).join(", ") : ""
                }
            }

            Card {
                Heading { text: "Model downloads" }
                AiText {
                    Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                    text: "Hugging Face files from Add model, in <org>/<repo> folders. Earlier download folders are still scanned."
                }
                AiField {
                    id: modelsField
                    enabled: page.loaded && !page.info.models.env
                    placeholderText: !page.loaded ? ""
                        : homeField.text.trim() && !page.info.home.env ? homeField.text.trim().replace(/\/+$/, "") + "/models"
                        : page.info.models.default
                    Accessible.name: "Model downloads folder"
                }
                Note {
                    text: !page.loaded ? ""
                        : page.info.models.env ? "Set by " + page.info.models.env + " to " + page.short(page.info.models.value) + ". Unset it to choose here."
                        : "Blank follows the AI home."
                }
            }

            Card {
                Heading { text: "Terminal" }
                AiText {
                    Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
                    text: "Setup, downloads, updates and logs open here after you review the command."
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    enabled: page.loaded && !page.term.env
                    AiAction {
                        compact: true
                        text: "Automatic · " + (page.term.default || "")
                        active: page.termMode === ""
                        onClicked: page.termMode = ""
                    }
                    Repeater {
                        model: page.term.choices || []
                        AiAction {
                            required property var modelData
                            compact: true
                            text: modelData.name
                            active: page.termMode === modelData.id
                            onClicked: page.termMode = modelData.id
                        }
                    }
                    AiAction {
                        compact: true
                        text: "Custom"
                        active: page.termMode === "custom"
                        onClicked: page.termMode = "custom"
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: page.termMode === "custom" && !page.term.env
                    AiField {
                        id: customTerm
                        placeholderText: "foot --hold"
                        Accessible.name: "Terminal command"
                    }
                }
                Note {
                    text: page.termMode === "custom" && !page.term.env
                        ? "The command to review is added after this. Keep the window open when it ends, e.g. with --hold."
                        : ""
                    visible: text !== ""
                }
                RowLayout {
                    Layout.fillWidth: true
                    Note {
                        color: page.term.problem ? AiStyle.danger : AiStyle.soft
                        text: page.term.problem ? page.term.problem
                            : page.term.env ? "Set by " + page.term.env + ": " + page.term.command
                            : page.term.command ? "Saved: " + page.term.command + " <command>" : ""
                    }
                    AiAction {
                        text: "Try"; glyph: "terminal"; fallback: ">"; quiet: true
                        tip: "Open a terminal with the choice above, saved or not"
                        enabled: page.termMode !== "custom" || customTerm.text.trim() !== ""
                        onClicked: page.ui.request("terminal-test", {terminal: page.termValue})
                    }
                }
            }
        }
    }

    RowLayout {
        visible: page.loaded
        Layout.fillWidth: true
        AiText {
            Layout.fillWidth: true
            muted: true
            font.pixelSize: 12
            text: page.changed ? "Unsaved changes" : ""
        }
        AiAction { text: "Revert"; quiet: true; enabled: page.changed; onClicked: page.reset() }
        AiAction {
            text: "Save"; active: true
            enabled: page.changed && (page.termMode !== "custom" || customTerm.text.trim() !== "")
            onClicked: page.ui.request("preferences-save", page.edits)
        }
    }
}
