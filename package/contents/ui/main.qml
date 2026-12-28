import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.kirigami as Kirigami

PlasmoidItem {
    id: root

    DeployStore {
        id: deployStore
        watching: root.expanded
    }

    FolderDialog {
        id: folderDialog
        title: "Choose a project folder"
        currentFolder: "file://" + encodeURI(deployStore.startFolder)
        onAccepted: {
            deployStore.send("add", decodeURIComponent(selectedFolder.toString().replace(/^file:\/\//, "")))
            root.expanded = true
        }
    }

    toolTipMainText: deployStore.busyCount > 0
        ? "Deploying"
        : deployStore.pendingCount > 0
            ? "Click to deploy " + deployStore.describePending()
            : "Nothing to deploy"
    toolTipSubText: deployStore.projects
        .filter(project => project.pending || project.busy)
        .map(project => project.name)
        .join("\n")
    toolTipTextFormat: Text.PlainText

    compactRepresentation: CompactView {
        store: deployStore
        vertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical
        expanded: root.expanded
        onToggleRequested: root.expanded = !root.expanded

        Layout.minimumWidth: vertical ? 0 : implicitWidth
        Layout.minimumHeight: vertical ? implicitHeight : 0
        Layout.maximumWidth: vertical ? Infinity : implicitWidth
        Layout.maximumHeight: vertical ? implicitHeight : Infinity
    }

    fullRepresentation: DeployPanel {
        store: deployStore
        onAddRequested: folderDialog.open()

        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Layout.minimumHeight: Kirigami.Units.gridUnit * 12
        Layout.preferredWidth: implicitWidth
        Layout.preferredHeight: Math.min(implicitHeight, Kirigami.Units.gridUnit * 34)
    }
}
