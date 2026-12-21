pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Io

ColumnLayout {
    id: view
    required property var ui
    readonly property var net: ui.network
    readonly property string page: ui.page
    readonly property bool servers: page === "servers"
    readonly property bool overview: servers || page === "home"
    readonly property bool hermes: page === "hermes"
    readonly property var clients: net.clients.filter(c => (net.location === "All locations" || c.name === net.location)
        && (page === "connections" || hermes && c.kind === "hermes"))
    readonly property var sources: page === "connections" ? [] : net.selected.filter(r => {
        let data = net.status[r.id] || {}
        if (overview) return true
        if (hermes) return r.kind === "hermes" || (data.services || []).some(s => s.kind === "hermes") || !!data.hermesUsage
        if (page === "apps") return r.kind !== "inference" && r.kind !== "router"
        if (page === "models") return !!data.models || !!data.error
        return (page === "chat" && ["router","inference"].includes(r.kind)) || services(data).length > 0
    })
    readonly property bool sheetOpen: editor.visible || route.visible || confirm.visible || logs.visible
    function closeSheets() {
        editor.close()
        confirm.close()
        route.close()
        logs.close()
        logText.text = ""
    }
    function services(data) {
        return (data.services || []).filter(s => overview || s.kind === page)
    }
    function providerNote(client) {
        let parts = client.model.split("/")
        if (!parts[0].startsWith("panel-")) return ""
        let provider = parts.shift().slice(6)
        let info = net.status[provider]
        if (!info) return "Provider has no current desktop status"
        if (info.error) return "Desktop probe · "+info.error
        if (!info.models) return ""
        let match = info.models.find(m => m.id === parts.join("/"))
        return !match ? "Assigned model missing from server inventory" :
            match.state && !["loaded","sleeping"].includes(match.state) ? "Assigned model · "+match.state : ""
    }
    property var choices: ({})
    property string operation
    property string target
    property var payload: ({})
    property string password
    property var pending
    property var client: ({})
    property var inventory: []
    property string endpoint
    property string notice
    property bool error: false
    function run(op, key, body, token) {
        if (job.running) return
        operation = op
        target = key
        payload = body || {}
        notice = ""
        error = false
        password = token || ""
        job.command = net.base.concat([op,key,JSON.stringify(payload)])
        job.running = true
    }
    function review(note, op, key, body) {
        pending = {op:op, key:key, body:body}
        prompt.text = note
        confirm.open()
    }
    function manage(r,s,action,model) {
        let dependents = net.consumers(s.provider || r.id)
        review(r.name+" / "+r.id+" / "+s.id+"\n"+action.toUpperCase()+(model ? " · "+model : "")
            +"\nThis may interrupt active requests and shared profiles."
            +"\nKnown configured clients · "+(dependents.join(", ") || "None reported"),
            "actions",r.id,{service:s.id,action:action,model:model || ""})
    }
    function edit(r) {
        serverKey.text = r.id || ""
        serverKey.enabled = !r.id
        kind.currentIndex = Math.max(0,kind.model.indexOf(r.kind))
        kind.enabled = !r.id
        group.text = r.group || ""
        envName.text = r.name || (net.remote ? net.location : "")
        address.text = r.url || ""
        address.enabled = !r.id
        web.text = r.web || ""
        ca.text = r.ca || ""
        token.text = ""
        envKey.text = r.key_env || ""
        allowManage.checked = !!r.manage
        configure.checked = !!r.configure
        notice = ""
        editor.open()
    }
    function choose(c) {
        client = c
        notice = ""
        provider.currentIndex = 0
        route.open()
        discover()
    }
    function discover() {
        inventory = []
        endpoint = ""
        run("models",client.server,{client:client.id,provider:provider.currentText})
    }
    function routeBody() {
        return {client:client.id,provider:provider.currentText,model:modelChoice.currentText}
    }
    Process {
        id: job
        stdinEnabled: true
        onStarted: {
            if (view.operation === "save") write(view.password+"\n")
            view.password = ""
        }
        stdout: SplitParser {
            onRead: line => {
                let result = JSON.parse(line)
                view.error = !!result.error
                view.notice = result.error || result.note || ""
                if (result.error) {
                    if (view.operation === "snapshot") view.net.record(view.target,result)
                    return
                }
                if (!view.visible && ["models","preview","logs"].includes(view.operation)) return
                if (view.operation === "models") {
                    view.inventory = result.models
                    view.endpoint = result.url
                    modelChoice.currentIndex = 0
                    if (!result.models.length) view.notice="No models advertised"
                } else if (view.operation === "preview") {
                    view.review(view.client.name+" / "+view.client.id+"\n"+result.note, "apply",view.target,
                        Object.assign({},view.payload,{revision:result.revision}))
                } else if (view.operation === "logs") {
                    logText.text = result.logs || "No recent entries"
                    logs.open()
                } else if (view.operation === "snapshot") {
                    view.net.record(view.target,result)
                    view.notice = view.target+" · "+result.state+" · "+(result.permissions || result.features || []).join(", ")
                } else {
                    if (view.operation === "save") {
                        editor.close()
                        view.net.location = "All locations"
                    }
                    if (view.operation === "apply") route.close()
                    view.net.refresh()
                }
            }
        }
        onExited: (code,status) => {
            if (code !== 0) { view.error=true; view.notice="Operation interrupted. Refresh to verify the current state." }
        }
    }
    component Title: AiText { font.weight: Font.Bold; font.pixelSize: 16; Layout.fillWidth: true }
    component Note: AiText { muted: true; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 13 }
    component Action: AiAction { compact: true }
    component Status: Note {
        text: job.running ? "Working…" : view.notice
        visible: !!text
        color: view.error ? AiStyle.danger : AiStyle.soft
        maximumLineCount: 3
    }
    component Card: Rectangle {
        default property alias childrenHere: inner.data
        Layout.fillWidth: true
        implicitHeight: inner.implicitHeight+24
        radius: 16
        border.color: AiStyle.line
        color: AiStyle.fill
        ColumnLayout { id: inner; anchors.fill: parent; anchors.margins: 12; spacing: 8 }
    }
    component Sheet: Popup {
        parent: view.ui
        anchors.centerIn: parent
        width: Math.min(550,parent.width-40)
        padding: 20
        modal: true
        focus: true
        Overlay.modal: Rectangle { color: AiStyle.tint(AiStyle.scrim,0.55) }
        background: Rectangle { color: AiStyle.raised; radius: 18; border.color: AiStyle.line }
    }
    RowLayout {
        Title { text: (view.ui.pages.find(p => p.id === view.page)?.label || "")+"   ·   "+view.net.location }
        Action {
            visible: view.servers || view.hermes || view.page === "connections"
            text: view.servers ? "Add API" : "Servers"
            enabled: !job.running
            onClicked: view.servers ? view.edit({}) : view.ui.go("servers")
        }
    }
    Status {}
    ScrollView {
        id: scroll
        Layout.fillHeight: true; Layout.fillWidth: true
        clip: true
        contentWidth: availableWidth
        ColumnLayout {
            width: scroll.availableWidth-12
            enabled: !job.running
            spacing: 10
            AiActivity { ui: view.ui; visible: view.net.remote && ["home","apps"].includes(view.page) }
            Note {
                visible: !view.sources.length && !view.clients.length
                text: view.servers ? "Add a Hermes, inference or companion API. Use the same environment name to group services."
                    : view.page === "connections" ? "Register a client companion or enable a provider for a local client in Servers."
                    : "No compatible integration in this environment."
            }
            Repeater {
                model: view.clients
                Card {
                    id: owner
                    required property var modelData
                    readonly property var c: modelData
                    RowLayout {
                        Title { text: owner.c.name+" / "+owner.c.id }
                        Action {
                            visible: owner.c.kind === "hermes" && owner.c.server === "local"
                            text: "Open CLI"
                            onClicked: view.run("cli","local",{client:owner.c.id})
                        }
                        Action {
                            visible: !!owner.c.rollback
                            text: "Restore"
                            onClicked: view.review("Restore the previous configuration for "+owner.c.name+" / "+owner.c.id+"?",
                                "rollback",owner.c.server,{client:owner.c.id,revision:owner.c.rollback})
                        }
                        Action { text: "Change"; enabled: owner.c.providers.length > 0; onClicked: view.choose(owner.c) }
                    }
                    Note { text: owner.c.model || "Default provider" }
                    Note { text: view.providerNote(owner.c); visible: !!text; color: AiStyle.warn }
                    Note {
                        visible: !owner.c.providers.length
                        text: "No approved providers. Check configuration permissions."
                    }
                }
            }
            Repeater {
                model: view.sources
                Card {
                    id: api
                    required property var modelData
                    readonly property var r: modelData
                    readonly property var info: view.net.status[r.id] || {}
                    RowLayout {
                        Title { text: (api.r.group ? api.r.group+" / " : "")+api.r.name+" / "+api.r.id }
                        Action { visible: !!api.r.web; text: "Open web"; onClicked: Qt.openUrlExternally(api.r.web) }
                        Action { text: "Test"; onClicked: view.run("snapshot",api.r.id) }
                        Action { visible: view.servers; text: "Edit"; onClicked: view.edit(api.r) }
                        Action {
                            visible: view.servers; text: "Remove"; destructive: true
                            onClicked: view.review("Forget "+api.r.id+" and its desktop credential? Services will continue running.",
                                                   "remove",api.r.id,{})
                        }
                    }
                    Note {
                        color: api.info.error || api.info.state === "Degraded" ? AiStyle.warn : AiStyle.soft
                        text: api.r.kind+"  ·  "+(api.info.error || api.info.state || "Checking…")
                            +(api.info.last ? "  ·  Last seen "+api.info.last : "")
                    }
                    Note { visible: view.servers; text: api.r.url }
                    Note { visible: !!text; text: api.info.observerError || ""; color: AiStyle.warn }
                    Note { visible: !!text; text: view.net.consumers(api.r.id).join("  ·  ") }
                    Repeater {
                        model: view.net.hardware(api.r)
                        AiMeter {
                            required property var modelData
                            Layout.fillWidth: true
                            label: modelData.name
                            used: modelData.used/1024
                            total: modelData.total/1024
                        }
                    }
                    Repeater {
                        model: view.services(api.info)
                        ColumnLayout {
                            id: service
                            required property var modelData
                            readonly property var s: modelData
                            Layout.fillWidth: true
                            RowLayout {
                                Title { text: service.s.id+" · "+service.s.state }
                                Repeater {
                                    model: service.s.actions
                                    Action {
                                        required property string modelData
                                        text: modelData
                                        destructive: modelData === "stop"
                                        onClicked: view.manage(api.r,service.s,modelData,"")
                                    }
                                }
                                Action {
                                    visible: !!service.s.logs
                                    text: "Logs"
                                    onClicked: view.run("logs",api.r.id,{service:service.s.id})
                                }
                            }
                            Note { visible: !!text; text: [service.s.model, ...view.net.consumers(service.s.provider || api.r.id)].filter(Boolean).join(" · ") }
                            RowLayout {
                                visible: !!service.s.manage && service.s.models.length > 0
                                ComboBox {
                                    id: pick
                                    readonly property string key: api.r.id+"/"+service.s.id
                                    Layout.fillWidth: true
                                    model: service.s.models
                                    currentIndex: Math.max(0,model.indexOf(view.choices[key] || service.s.model))
                                    onActivated: view.choices = Object.assign({},view.choices,{[key]:currentText})
                                    Accessible.name: "Available models"
                                }
                                Action { text: "Switch model"; onClicked: view.manage(api.r,service.s,"switch",pick.currentText) }
                            }
                        }
                    }
                    Title { visible: !!api.info.jobs; text: "Scheduled jobs · "+(api.info.jobs || []).length }
                    Repeater {
                        model: api.info.jobs || []
                        Note {
                            required property var modelData
                            text: modelData.name+"   ·   "+modelData.state+(modelData.next ? "   ·   "+modelData.next : "")
                            color: ["failed","error","blocked_config"].includes(modelData.state) ? AiStyle.warn : AiStyle.soft
                        }
                    }
                    Repeater {
                        model: view.hermes ? (api.info.sessions || []).filter(s => s.app === "Hermes") : []
                        Note {
                            required property var modelData
                            text: [modelData.project,modelData.model,modelData.state].filter(Boolean).join(" · ")
                        }
                    }
                    Repeater {
                        model: api.info.hermesUsage || []
                        Note {
                            required property var modelData
                            text: "24 h · "+modelData.profile+" · "+modelData.model+" · "+modelData.input+" in / "+modelData.output+" out"
                                +(typeof modelData.cost === "number" ? " · $"+modelData.cost.toFixed(3) : "")
                        }
                    }
                    Repeater {
                        model: api.info.usage || []
                        Note {
                            required property var modelData
                            text: modelData.app+" · "+(modelData.stale ? "Usage unavailable" :
                                modelData.windows.map(w => w.label+" "+w.remaining+"% left").join(", "))
                        }
                    }
                    Title { visible: !!api.info.recent; text: "Recent sessions" }
                    Repeater {
                        model: (api.info.recent || []).slice(0,5)
                        Note {
                            required property var modelData
                            text: modelData.source+" · "+modelData.model+" · "+modelData.state+
                                (typeof modelData.input === "number" ? " · "+modelData.input+" in / "+modelData.output+" out" : "")
                                +(typeof modelData.cost === "number" ? " · $"+modelData.cost : "")
                        }
                    }
                    Repeater {
                        model: (view.page === "models" || api.r.kind !== "companion") ? (api.info.models || []) : []
                        RowLayout {
                            id: engine
                            required property var modelData
                            readonly property var m: modelData
                            Note { text: [engine.m.service,engine.m.id,engine.m.state,engine.m.context ? engine.m.context+" tokens" : ""].filter(Boolean).join(" · ") }
                            Action {
                                visible: api.r.kind === "router" && api.r.manage && ["loaded","unloaded"].includes(engine.m.state)
                                text: engine.m.state === "loaded" ? "Unload" : "Load"
                                onClicked: view.review(text+" "+engine.m.id+" on "+api.r.name+" / "+api.r.id+
                                    "? This may interrupt requests or evict another model.\nConfigured clients · "+
                                    (view.net.consumers(api.r.id).join(", ") || "None reported"),text.toLowerCase(),api.r.id,{model:engine.m.id})
                            }
                        }
                    }
                }
            }
        }
    }
    Sheet {
        id: editor
        onClosed: token.text=""
        ColumnLayout {
            anchors.fill: parent
            Title { text: serverKey.enabled ? "Add API" : "Edit API" }
            Note { text: "Use one environment name for related APIs. IDs and addresses are fixed after saving." }
            RowLayout {
                AiField { id: envName; placeholderText: "Environment name" }
                AiField { id: group; placeholderText: "Host group (optional)" }
            }
            RowLayout {
                AiField { id: serverKey; placeholderText: "Unique API ID" }
                ComboBox { id: kind; model: ["hermes","inference","router","companion"]; Accessible.name: "Integration type" }
            }
            AiField { id: address; placeholderText: "HTTPS API address" }
            AiField { id: web; placeholderText: "Web interface URL (optional)" }
            AiField { id: ca; placeholderText: "Private CA file (optional)" }
            AiField {
                id: token; echoMode: TextInput.Password
                placeholderText: serverKey.enabled ? "Bearer token · stored in Secret Service" : "Leave blank to keep stored token"
            }
            CheckBox { id: allowManage; visible: ["companion","router"].includes(kind.currentText); text: "Allow service or model controls" }
            CheckBox {
                id: configure; visible: kind.currentText !== "hermes"
                text: kind.currentText === "companion" ? "Allow client configuration" : "Offer to local clients"
            }
            AiField {
                id: envKey
                visible: configure.checked && ["router","inference"].includes(kind.currentText)
                placeholderText: "Client key environment variable (required for Hermes)"
            }
            Status {}
            RowLayout {
                Item { Layout.fillWidth: true }
                Action { text: "Cancel"; onClicked: editor.close() }
                Action {
                    active: true; text: "Save"; enabled: !job.running && !!envName.text && !!address.text && !!serverKey.text
                    onClicked: view.run("save","",{id:serverKey.text,name:envName.text,group:group.text,kind:kind.currentText,url:address.text,
                         web:web.text,ca:ca.text,manage:allowManage.checked,configure:configure.checked,key_env:envKey.text},token.text)
                }
            }
        }
    }
    Sheet {
        id: route
        ColumnLayout {
            anchors.fill: parent
            Title { text: view.client.name+" / "+view.client.id }
            Note { text: "Choose a provider and model as seen from this client." }
            ComboBox {
                id: provider; model: view.client.providers || []
                Layout.fillWidth: true; enabled: !job.running; Accessible.name: "Provider"
                onActivated: view.discover()
            }
            Note { text: view.endpoint }
            ComboBox {
                id: modelChoice
                Layout.fillWidth: true; enabled: !job.running; Accessible.name: "Model"
                model: view.inventory.map(m => m.id)
                onActivated: view.notice=""
            }
            Note {
                readonly property var m: view.inventory[modelChoice.currentIndex] || {}
                text: [m.state, m.context ? m.context+" context tokens" : ""].filter(Boolean).join(" · ")
            }
            Status {}
            RowLayout {
                enabled: !job.running && !!modelChoice.currentText
                Action { text: "Test"; onClicked: view.run("test",view.client.server,view.routeBody()) }
                Action {
                    text: "Test inference"
                    onClicked: view.review("Send a short, potentially billable request for "+provider.currentText+" / "+modelChoice.currentText+"?",
                                           "test",view.client.server,Object.assign(view.routeBody(),{inference:true}))
                }
                Item { Layout.fillWidth: true }
                Action { text: "Review"; active: true; onClicked: view.run("preview",view.client.server,view.routeBody()) }
            }
            Action { text: "Close"; onClicked: route.close() }
        }
    }
    Sheet {
        id: confirm
        ColumnLayout {
            anchors.fill: parent
            Title { text: "Review change" }
            Note { id: prompt; maximumLineCount: 14 }
            RowLayout {
                Item { Layout.fillWidth: true }
                Action { text: "Cancel"; onClicked: confirm.close() }
                Action {
                    active: true; text: "Confirm"; enabled: !job.running
                    onClicked: {
                        let item = view.pending
                        confirm.close()
                        view.run(item.op,item.key,item.body)
                    }
                }
            }
        }
    }
    Sheet {
        id: logs
        height: 440
        ColumnLayout {
            anchors.fill: parent
            Title { text: view.target+" / "+(view.payload.service || "")+" · Recent logs" }
            ScrollView {
                Layout.fillHeight: true; Layout.fillWidth: true; clip: true
                TextArea { id: logText; readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap; color: AiStyle.ink }
            }
            RowLayout {
                Action { text: "Refresh"; enabled: !job.running; onClicked: view.run("logs",view.target,view.payload) }
                Action { text: "Copy"; onClicked: { logText.selectAll(); logText.copy() } }
                Item { Layout.fillWidth: true }
                Action { text: "Close"; onClicked: logs.close() }
            }
        }
    }
}
