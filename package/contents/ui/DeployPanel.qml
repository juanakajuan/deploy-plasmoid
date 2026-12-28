import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Item {
    id: panel

    required property DeployStore store
    property string expandedPath: ""

    signal addRequested()

    implicitWidth: Kirigami.Units.gridUnit * 22
    implicitHeight: Math.max(Kirigami.Units.gridUnit * 14, layout.implicitHeight + layout.anchors.margins * 2)

    // Equal red, green and blue, even when the color scheme or a translucent theme adds a tint.
    Rectangle {
        readonly property real level: Kirigami.Theme.backgroundColor.r * 0.299
            + Kirigami.Theme.backgroundColor.g * 0.587
            + Kirigami.Theme.backgroundColor.b * 0.114
        anchors.fill: parent
        radius: Kirigami.Units.cornerRadius
        color: Qt.rgba(level, level, level, 1)
    }

    ColumnLayout {
        id: layout
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.largeSpacing

        RowLayout {
            Layout.fillWidth: true
            Kirigami.Heading {
                Layout.fillWidth: true
                level: 3
                text: "Deploy"
            }
            NeutralButton {
                icon.name: "list-add-symbolic"
                text: "Add project"
                onClicked: panel.addRequested()
            }
        }

        QQC2.Label {
            visible: panel.store.error !== ""
            Layout.fillWidth: true
            text: panel.store.error
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: Kirigami.Theme.negativeTextColor
        }

        QQC2.ScrollView {
            id: scroll
            visible: panel.store.paths.length > 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: rows.implicitHeight
            contentWidth: availableWidth

            ColumnLayout {
                id: rows
                width: scroll.availableWidth
                spacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: panel.store.paths
                    delegate: ProjectRow {
                        required property string modelData
                        Layout.fillWidth: true
                        project: panel.store.byPath[modelData]
                        expanded: panel.expandedPath === modelData
                        onToggled: panel.expandedPath = expanded ? "" : modelData
                        onCommand: (name, options) => panel.store.send(name, modelData, options)
                    }
                }
            }
        }

        Item {
            visible: panel.store.paths.length === 0
            Layout.fillWidth: true
            Layout.fillHeight: true

            QQC2.Label {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 2
                visible: panel.store.loaded
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                opacity: 0.7
                text: "Add a project that has a scripts/deploy.sh file."
            }
        }

        NeutralButton {
            visible: panel.store.paths.length > 0
            Layout.fillWidth: true
            enabled: panel.store.pendingCount > 0
            filled: true
            icon.name: "run-build-install-symbolic"
            text: panel.store.pendingCount > 0
                ? "Deploy " + panel.store.describePending()
                : panel.store.busyCount > 0 ? "Deploying" : "Nothing to deploy"
            onClicked: panel.store.send("deploy-changed")
        }
    }
}
