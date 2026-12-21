pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var monitor
    property bool expanded: false
    Layout.fillWidth: true
    spacing: 8
    RowLayout {
        AiText { text: "Monitoring"; font.pixelSize: 16; font.weight: Font.Bold; Layout.fillWidth: true }
        AiAction {
            compact: true
            text: page.expanded ? "Close" : "Configure"
            onClicked: page.expanded = !page.expanded
        }
    }
    AiText {
        visible: !!text
        Layout.fillWidth: true; wrapMode: Text.Wrap; muted: true
        text: page.monitor.error || (!page.expanded ? "Agent activity, provider limits and window tracking" : "")
    }
    ColumnLayout {
        visible: page.expanded; Layout.fillWidth: true; spacing: 8
        Repeater {
            model: [
                ["codex", "Codex sessions"], ["codexUsage", "Codex account limits"],
                ["claude", "Claude Code sessions"], ["claudeUsage", "Claude Code status line"],
                ["opencode", "OpenCode sessions"], ["antigravity", "Antigravity CLI sessions"],
                ["windows", "Track open windows"], ["projects", "Show project names"],
                ["home", "Activity on Home"], ["badge", "Status bar indicator"]
            ]
            ColumnLayout {
                id: option
                required property var modelData
                readonly property string key: modelData[0]
                readonly property bool checked: !!page.monitor.settings[key]
                readonly property string health: page.monitor.health[key] || ""
                readonly property bool reviewing: page.monitor.pending?.key === key && !!page.monitor.note
                Layout.fillWidth: true; spacing: 4
                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 1
                        AiText { Layout.fillWidth: true; text: option.modelData[1]; font.pixelSize: 14 }
                        AiText { Layout.fillWidth: true; muted: true; visible: !!text && text !== "Off"; text: option.health }
                    }
                    AiAction {
                        visible: option.checked && option.health.includes("repair")
                        compact: true; text: "Repair"; enabled: !page.monitor.busy
                        onClicked: page.monitor.review(option.key, true)
                    }
                    AiAction {
                        compact: true; active: option.checked
                        enabled: !page.monitor.busy && (option.checked || option.health !== "Executable missing")
                        text: option.checked ? "On" : "Off"
                        Accessible.name: option.modelData[1] + ", " + text
                        onClicked: page.monitor.review(option.key, !option.checked)
                    }
                }
                AiText {
                    visible: option.reviewing; Layout.fillWidth: true; muted: true
                    text: option.reviewing ? page.monitor.note : ""; wrapMode: Text.Wrap
                }
                RowLayout {
                    visible: option.reviewing; enabled: !page.monitor.busy
                    AiAction { compact: true; text: "Cancel"; onClicked: page.monitor.pending = null }
                    AiAction { compact: true; active: true; text: "Apply"; onClicked: page.monitor.apply() }
                }
            }
        }
        RowLayout {
            AiText { text: "Low usage warning"; font.pixelSize: 14; Layout.fillWidth: true }
            Repeater {
                model: [10, 20, 30]
                AiAction {
                    required property int modelData
                    text: modelData + "%"; compact: true; active: page.monitor.settings.warning === modelData
                    enabled: !page.monitor.busy
                    onClicked: page.monitor.review("warning", modelData)
                }
            }
        }
        AiText {
            Layout.fillWidth: true; muted: true; wrapMode: Text.WordWrap
            text: "Display changes save immediately. Session hooks record state, timing, tool names, model and optional folder name, never prompts, tool input or output. Approve requests in the original app."
        }
        RowLayout {
            AiAction {
                text: page.monitor.refreshing ? "Checking…" : "Check integrations"
                compact: true; enabled: !page.monitor.refreshing
                onClicked: page.monitor.refresh(true)
            }
            AiText { Layout.fillWidth: true; muted: true; text: page.monitor.checked }
        }
    }
}
