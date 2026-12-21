#!/usr/bin/env python3
"""Install the AI overlay into the calendar-enabled ML4W QuickShell statusbar."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

HERE = Path(__file__).resolve().parent
HOME = Path.home()
BAR = HOME / '.config/quickshell/StatusbarApp'
CUSTOM = HOME / '.config/hypr/custom.lua'
DESKTOP = HOME / '.local/share/applications/ai-control-panel.desktop'
BACKUP = HOME / '.local/state/inference-panel/ml4w-backup'
BINDING = '''hl.bind("SUPER + I", hl.dsp.exec_cmd("qs ipc call inference toggle"), { description = "Toggle AI control panel" })'''
THEME = '        theme: Theme\n        Component.onCompleted: Theme.reloadTheme()\n'
BLOCK = '''
    property bool aiOpen: false
    property var aiButton: null
    onAiOpenChanged: {
        if (aiOpen) {
            calendarOpen = false
            barExpanded = false
            aiCard.forceActiveFocus()
        }
    }
    onCalendarOpenChanged: if (calendarOpen) aiOpen = false
    Component {
        id: cAi
        AiButton {
            id: control
            monitor: aiCard.monitor
            selected: root.aiOpen
            onClicked: root.aiOpen = !root.aiOpen
            Component.onCompleted: root.aiButton = control
            Component.onDestruction: if (root.aiButton === control) root.aiButton = null
        }
    }
    IpcHandler {
        target: "inference"
        function toggle(): void { root.aiOpen = !root.aiOpen }
        function open(): void { root.aiOpen = true }
        function hide(): void { root.aiOpen = false }
        function isOpen(): bool { return root.aiOpen }
    }
    AiPanel {
        id: aiCard
''' + THEME + '''        script: SCRIPT_PATH
        visible: root.aiOpen
        onDismissed: root.aiOpen = false
        width: Math.min(implicitWidth, root.width - 16)
        height: implicitHeight
        y: Math.round(root.reservedHeight/2 + pill.height/2 + 10)
        x: {
            let holder = root.aiButton ? root.aiButton.parent : null
            let center = holder ? pill.x + rightArea.x + holder.x + holder.width / 2 : root.width / 2
            return Math.round(Math.max(8, Math.min(root.width - width - 8, center - width / 2)))
        }
    }
'''


def patch_bar(text):
    if 'id: aiCard' in text:
        if json.dumps(str(HERE / 'inference.py')) not in text:
            raise ValueError('AI panel already points to a different checkout')
        anchor = '        id: aiCard\n'
        if anchor not in text:
            raise ValueError('Unexpected AI panel layout')
        if anchor + '        theme: Theme\n' not in text:
            text = text.replace(anchor, anchor + THEME, 1)
        button = '            selected: root.aiOpen'
        if 'AiButton {' in text and 'monitor: aiCard.monitor' not in text:
            if text.count(button) != 1:
                raise ValueError('Unexpected AI button layout')
            text = text.replace(button, '            monitor: aiCard.monitor\n' + button)
        return text
    changes = [
        ('active: root.barExpanded || root.calendarOpen', 'active: root.barExpanded || root.calendarOpen || root.aiOpen'),
        ('onCleared: {', 'onCleared: {\n            root.aiOpen = false'),
        ('(barEnabled || calendarPanel.showPanel)', '(barEnabled || calendarPanel.showPanel || aiOpen)'),
        ('|| root.trayMenuOpen || root.calendarOpen', '|| root.trayMenuOpen || root.calendarOpen || root.aiOpen'),
        ('|| root.alwaysExpanded || root.trayMenuOpen', '|| root.alwaysExpanded || root.trayMenuOpen || root.aiOpen'),
        ('            focusIndex = 0', '            aiOpen = false\n            focusIndex = 0'),
        ('"strata":       cStrata', '"inference":    cAi,\n        "strata":       cStrata'),
        ('model: root.settings.modules.right\n', 'model: ["inference"].concat(root.settings.modules.right.filter(m => m !== "inference"))\n'),
        ('implicitHeight: bandHeight + calendarReserve', 'implicitHeight: bandHeight + Math.max(calendarReserve, aiCard.implicitHeight + 20)'),
        ('mask: Region {', '''mask: Region {
        Region {
            x: aiCard.x; y: aiCard.y
            width: root.aiOpen ? aiCard.width : 0
            height: root.aiOpen ? aiCard.height : 0
        }'''),
    ]
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError(f'Unexpected ML4W layout at {old!r}. No files changed.')
        text = text.replace(old, new)
    return text.rstrip()[:-1] + BLOCK.replace('SCRIPT_PATH', json.dumps(str(HERE / 'inference.py'))) + '}\n'


def planned():
    window = BAR / 'StatusbarWindow.qml'
    custom = CUSTOM.read_text()
    if BINDING not in custom:
        if '"SUPER + I"' in custom:
            raise ValueError('Super+I is already bound')
        custom = custom.rstrip() + '\n\n' + BINDING + '\n'
    desktop = f'''[Desktop Entry]
Type=Application
Name=AI Control Panel
Comment=Choose models and manage local inference servers
Exec="{HERE}/inference.py" panel
Icon=applications-science
Keywords=llama;Strata;Muse;inference;
Terminal=false
Categories=Utility;
'''
    # AiPanel and its components (all Ai*.qml) share the bar's directory module.
    files = {BAR / path.name: path.read_text() for path in sorted((HERE / 'panel').glob('Ai*.qml'))}
    files.update({window: patch_bar(window.read_text()), CUSTOM: custom, DESKTOP: desktop})
    return {path: content for path, content in files.items() if not path.exists() or path.read_text() != content}


def install(files):
    """Write files. Returns True when QuickShell must restart to load them."""
    if not files:
        return False
    # A running QuickShell picks up changed components on reload, but not
    # files newly added to the module; those need a restart.
    added = any(path.parent == BAR and not path.exists() for path in files)
    BACKUP.mkdir(parents=True, exist_ok=True)
    for path in files:
        if path.is_symlink():
            raise ValueError(f'Refusing to replace a symlink: {path}')
        backup = BACKUP / path.name
        if path.exists() and not backup.exists():
            shutil.copy2(path, backup)
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as out:
            out.write(content)
        Path(out.name).chmod(path.stat().st_mode & 0o777 if path.exists() else 0o644)
        Path(out.name).replace(path)
    # Atomic replacement of an imported component can escape QuickShell's
    # file watcher. Notify it once, after all components are in place.
    shell = BAR.parent / 'shell.qml'
    if any(path.parent == BAR for path in files) and shell.is_file() and not shell.is_symlink():
        shell.touch()
    return added


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='back up originals and install')
    options = parser.parse_args()
    changes = planned()
    for path in changes:
        print(path)
    if options.apply:
        restart = install(changes)
        print(f'Original files backed up under {BACKUP}')
        if restart:
            print('New panel components were added. Restart QuickShell to load them:\n'
                  '  qs kill && qs -d')
