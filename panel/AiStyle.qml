pragma Singleton
import QtQuick

// Shared palette for the AI panel components. AiPanel binds `theme` to the
// bar's live Theme or to a Material color map; empty values follow Qt.
QtObject {
    property var theme: ({})
    readonly property SystemPalette system: SystemPalette {}
    readonly property color background: theme.background || system.window
    readonly property color ink: theme.on_surface || system.windowText
    readonly property color soft: theme.on_surface_variant || system.windowText
    readonly property color accent: theme.primary || system.highlight
    readonly property color accentInk: theme.on_primary || system.highlightedText
    readonly property color selectedFill: theme.primary_container || system.highlight
    readonly property color selectedInk: theme.on_primary_container || system.highlightedText
    readonly property color line: theme.outline_variant || system.mid
    readonly property color outline: theme.outline || system.mid
    readonly property color fill: theme.surface_container || system.button
    readonly property color raised: theme.surface_container_high || fill
    readonly property color hover: theme.surface_container_highest || system.alternateBase
    readonly property color fieldFill: theme.surface_container_lowest || system.base
    readonly property color danger: theme.error || system.windowText
    readonly property color warn: theme.tertiary || accent
    readonly property color second: theme.secondary || outline
    readonly property color scrim: theme.scrim || system.shadow
    readonly property string font: "Fira Sans"
    readonly property bool icons: Qt.fontFamilies().indexOf("Material Icons") >= 0

    function stateColor(state) {
        if (state === "Listening" || state === "Installed") return accent
        if (state === "Starting" || state === "Stopping") return warn
        if (state === "Failed" || state === "Port busy" || state === "Unit busy") return danger
        return outline
    }
    function tint(c, alpha) { return Qt.rgba(c.r, c.g, c.b, alpha) }
}
