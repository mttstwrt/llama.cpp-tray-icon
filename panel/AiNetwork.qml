pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io

Item {
    id: net
    required property var ui
    readonly property var base: ["python3", ui.script.replace(/inference\.py$/, "remote.py")]
    property var rows: []
    property var localClients: []
    property var status: ({})
    property string location: "All locations"
    readonly property var locations: ["All locations","This PC"].concat(rows.map(r => r.name).filter((n,i,a) => i === a.indexOf(n)))
    readonly property bool remote: !["All locations","This PC"].includes(location)
    readonly property var selected: rows.filter(r => location === "All locations" || r.name === location)
    readonly property var clients: {
        let result = localClients.map(c => Object.assign({}, c, {server:"local", name:"This PC"}))
        for (let row of rows)
            for (let c of (status[row.id] || {}).clients || [])
                result.push(Object.assign({}, c, {server:row.id, name:row.name}))
        return result
    }
    readonly property bool hermes: rows.some(r => r.kind === "hermes") || clients.some(c => c.kind === "hermes")
        || rows.some(r => ((status[r.id] || {}).services || []).some(s => s.kind === "hermes"))
    readonly property var sessions: {
        let result = []
        for (let r of rows) {
            let data = status[r.id] || {}
            if (data.error) continue
            for (let s of data.sessions || []) {
                if (r.kind === "hermes" && rows.some(other => other.name === r.name && other.kind === "companion"
                        && ((status[other.id] || {}).sessions || []).some(a => a.app === "Hermes"))) continue
                result.push(Object.assign({}, s, {remote:r.name, pids:[], project:r.name+" · "+(s.project || r.id),
                    since:s.since || s.updated, started:s.started || s.updated}))
            }
        }
        return result
    }
    function hardware(row) {
        let seen = new Set()
        for (let prev of selected) {
            let cards = (status[prev.id] || {}).hardware || []
            if (prev.id === row.id) return cards.filter(g => !seen.has(g.id))
            if ((prev.group || prev.name) === (row.group || row.name))
                for (let g of cards) seen.add(g.id)
        }
        return []
    }
    function consumers(id) {
        return clients.filter(c => c.model.startsWith("panel-"+id+"/")).map(c => c.name+" / "+c.id)
    }
    function refresh() {
        if (!registry.running) registry.running = true
        for (let i=0; i<workers.count; ++i) workers.itemAt(i)?.poll()
    }
    function record(key, data) {
        let last = status[key] || {}
        if (data.error) data.last = last.last || ""
        else data.last = Qt.formatDateTime(new Date(), "ddd h:mm:ss AP")
        status = Object.assign({}, status, {[key]:data})
    }
    Component.onCompleted: registry.running = true
    Process {
        id: registry
        command: net.base.concat(["list"])
        stdout: SplitParser {
            onRead: line => {
                let data = JSON.parse(line)
                if (data.error) { net.ui.failed=true; net.ui.message=data.error; return }
                if (JSON.stringify(net.rows) !== JSON.stringify(data.rows)) {
                    net.status = ({})
                    net.rows = data.rows
                    if (!net.locations.includes(net.location)) net.location="All locations"
                }
                net.localClients = data.clients
            }
        }
    }
    Repeater {
        id: workers
        model: net.rows
        Item {
            id: worker
            required property var modelData
            property int failures: 0
            property bool received: false
            function poll() {
                if (reader.running) return
                received = false
                reader.running = true
            }
            readonly property bool watch: net.ui.visible || !!net.ui.monitor.settings.badge
            onWatchChanged: if (watch) poll(); else delay.stop()
            Component.onCompleted: if (watch) poll()
            Timer {
                id: delay
                interval: Math.min(120000, (net.ui.visible ? 5000 : 30000)*Math.pow(2,worker.failures))
                onTriggered: worker.poll()
            }
            Process {
                id: reader
                command: net.base.concat(["snapshot",worker.modelData.id])
                stdout: SplitParser {
                    onRead: line => {
                        let data = JSON.parse(line)
                        worker.received = true
                        worker.failures = data.error ? Math.min(worker.failures+1,5) : 0
                        net.record(worker.modelData.id,data)
                    }
                }
                onExited: {
                    if (!worker.received) {
                        worker.failures = Math.min(worker.failures+1,5)
                        net.record(worker.modelData.id,{error:"No response"})
                    }
                    if (worker.watch) delay.restart()
                }
            }
        }
    }
}
