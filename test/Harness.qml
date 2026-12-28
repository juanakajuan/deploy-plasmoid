import QtQuick
import QtQuick.Window
import org.kde.kirigami as Kirigami
import "../package/contents/ui"

// Shows the panel button and the popup with sample data, outside plasmashell.
// Run: qml6 test/Harness.qml
// Save a screenshot and exit: qml6 test/Harness.qml -- test/preview.png
Window {
    id: win
    width: popup.implicitWidth + 24
    height: popup.implicitHeight + 80
    visible: true
    title: "Deploy preview"
    color: "#000000"

    readonly property string outPath: Qt.application.arguments.find(argument => argument.endsWith(".png")) ?? ""

    function sample(name, state, detail, log) {
        const path = "/home/me/Projects/" + name
        return {
            path, name, state, detail, log,
            branch: "main",
            warning: "",
            targets: [],
            pending: ["new", "changed", "failed"].includes(state),
            busy: ["queued", "running"].includes(state),
            logPath: log.length > 0 ? path + ".log" : ""
        }
    }

    DeployStore {
        id: sampleStore
        mockStatus: ({
            startFolder: "",
            projects: [
                win.sample("media-player", "changed", "Changed. Deployed 2 d ago", []),
                win.sample("notes", "running", "Compiling notes v0.3.1", ["Compiling serde v1.0.228", "Compiling notes v0.3.1"]),
                Object.assign(win.sample("streamer", "changed", "Changed: ios", []), {
                    warning: "Not listed in scripts/deploy.json: shared",
                    targets: [
                        win.sample("sync", "current", "Deployed 3 h ago", []),
                        win.sample("linux", "current", "Deployed 3 h ago", []),
                        win.sample("ios", "changed", "Changed. Deployed 2 d ago", [])
                    ]
                }),
                win.sample("aim-lab", "failed", "error: could not compile `aim-lab`",
                    ["Compiling aim-lab v0.1.0", "error[E0425]: cannot find value `speed` in this scope", "error: could not compile `aim-lab`"]),
                win.sample("launcher", "current", "Deployed 3 h ago", []),
                win.sample("website", "no-script", "No scripts/deploy.sh", [])
            ]
        })
    }

    Rectangle {
        x: 12
        y: 12
        width: button.implicitWidth
        height: 44
        color: "#111111"
        CompactView {
            id: button
            anchors.fill: parent
            store: sampleStore
        }
    }

    DeployPanel {
        id: popup
        x: 12
        y: 68
        width: implicitWidth
        height: implicitHeight
        store: sampleStore
        expandedPath: "/home/me/Projects/streamer"
    }

    Timer {
        interval: 800
        running: win.outPath !== ""
        onTriggered: win.contentItem.grabToImage(result => {
            result.saveToFile(win.outPath)
            Qt.quit()
        })
    }
}
