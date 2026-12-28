import QtQuick
import org.kde.plasma.plasma5support as Plasma5Support

// Holds the last status that deployer.py printed, and sends commands to it.
Item {
    id: store

    property bool watching: false
    property var mockStatus: null

    // Changes only when a project is added or removed, so list delegates survive a refresh.
    property var paths: []
    property var byPath: ({})
    property string startFolder: ""
    property string error: ""
    property bool loaded: false

    readonly property var projects: paths.map(path => byPath[path])
    readonly property int pendingCount: projects.filter(project => project.pending).length
    readonly property int busyCount: projects.filter(project => project.busy).length
    readonly property int failedCount: projects.filter(project => project.state === "failed").length

    readonly property string scriptPath: decodeURIComponent(Qt.resolvedUrl("../scripts/deployer.py").toString().replace(/^file:\/\//, ""))

    // Numbers each command, so a slow reply can't overwrite a newer one.
    property int lastSent: 0
    property int lastApplied: 0
    property var inFlight: ({})

    function describePending() {
        return pendingCount === 1 ? "1 changed project" : pendingCount + " changed projects"
    }

    function shellQuote(text) {
        return "'" + text.replace(/'/g, "'\\''") + "'"
    }

    function send(command, project, options = []) {
        const source = ["python3", shellQuote(scriptPath), command].concat(options.map(shellQuote), project ? ["--", shellQuote(project)] : []).join(" ")
        if (mockStatus !== null || inFlight[source])
            return
        inFlight[source] = ++lastSent
        executable.connectSource(source)
    }

    // A fetch waits on the network, so it must not hold up a refresh.
    function refresh() {
        if (Object.keys(inFlight).every(source => source.endsWith(" fetch")))
            send("status")
    }

    function apply(status) {
        const next = {}
        for (const project of status.projects)
            next[project.path] = project
        const nextPaths = Object.keys(next)
        // Update byPath while it still covers the old paths, then drop what is gone.
        byPath = Object.assign({}, byPath, next)
        if (JSON.stringify(nextPaths) !== JSON.stringify(paths))
            paths = nextPaths
        startFolder = status.startFolder
        loaded = true
    }

    onWatchingChanged: {
        if (watching) {
            refresh()
            send("fetch")
        }
    }
    onMockStatusChanged: if (mockStatus !== null) apply(mockStatus)
    Component.onCompleted: if (mockStatus !== null) apply(mockStatus)

    Plasma5Support.DataSource {
        id: executable
        engine: "executable"

        onNewData: (source, data) => {
            disconnectSource(source)
            const sequence = store.inFlight[source]
            delete store.inFlight[source]
            if (sequence < store.lastApplied) {
                store.refresh()
                return
            }
            store.lastApplied = sequence

            let status
            try {
                status = JSON.parse(data["stdout"])
            } catch (failure) {
                store.error = data["stderr"].trim().split("\n").pop() || "deployer.py printed no status"
                return
            }
            // A background refresh must not clear the error of the command before it.
            if (status.error || !/ (status|fetch)$/.test(source))
                store.error = status.error
            store.apply(status)
        }
    }

    Timer {
        interval: store.busyCount > 0 ? 1500 : store.watching ? 10000 : 60000
        repeat: true
        running: store.mockStatus === null
        triggeredOnStart: true
        onTriggered: store.refresh()
    }

    // Notices merged pull requests while the popup is closed.
    Timer {
        interval: 5 * 60 * 1000
        repeat: true
        running: store.mockStatus === null
        triggeredOnStart: true
        onTriggered: store.send("fetch")
    }
}
