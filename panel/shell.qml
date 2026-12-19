//@ pragma UseQApplication
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import QtQuick

ShellRoot {
    IpcHandler {
        target: "inference"
        function toggle(): void { panelSurface.visible = !panelSurface.visible }
        function open(): void { panelSurface.visible = true }
        function hide(): void { panelSurface.visible = false }
    }
    FileView {
        id: wallpaperColors
        path: Quickshell.env("HOME") + "/.config/ml4w/colors/colors.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try {
                let colors = JSON.parse(text())
                if (colors && colors.background && colors.primary) card.theme = colors
            } catch (error) {
                // Keep the last complete palette during a wallpaper update.
            }
        }
    }
    PanelWindow {
        id: panelSurface
        anchors.top: true
        margins.top: 12
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "ai-control-panel"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
        color: "transparent"
        implicitWidth: card.implicitWidth
        implicitHeight: card.implicitHeight
        HyprlandFocusGrab {
            windows: [panelSurface]
            active: panelSurface.visible && Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE") !== ""
            onCleared: panelSurface.visible = false
        }
        AiPanel {
            id: card
            anchors.fill: parent
            visible: panelSurface.visible
            script: Quickshell.shellDir + "/../inference.py"
            onDismissed: panelSurface.visible = false
        }
    }
}
