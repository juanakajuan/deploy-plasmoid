import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// Panel button in two parts: the icon deploys every changed project, the arrow opens the list.
GridLayout {
    id: compact

    required property DeployStore store
    property bool vertical: false
    property bool expanded: false

    signal toggleRequested()

    readonly property bool canDeploy: store.pendingCount > 0 && store.busyCount === 0

    columns: vertical ? 1 : 2
    rowSpacing: 0
    columnSpacing: 0

    component Zone: MouseArea {
        hoverEnabled: true
        Rectangle {
            anchors.fill: parent
            radius: Kirigami.Units.cornerRadius
            color: Kirigami.Theme.textColor
            opacity: parent.pressed ? 0.2 : parent.containsMouse ? 0.1 : 0
        }
    }

    Zone {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumWidth: compact.vertical ? 0 : content.implicitWidth + Kirigami.Units.smallSpacing * 2
        Layout.minimumHeight: compact.vertical ? content.implicitHeight + Kirigami.Units.smallSpacing * 2 : 0

        Accessible.role: Accessible.Button
        Accessible.name: "Deploy changed projects"
        onClicked: compact.canDeploy ? compact.store.send("deploy-changed") : compact.toggleRequested()

        RowLayout {
            id: content
            anchors.centerIn: parent
            spacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: Kirigami.Units.iconSizes.smallMedium
                source: "run-build-install-symbolic"
                isMask: true
                color: compact.store.failedCount > 0 ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor

                SequentialAnimation on opacity {
                    running: compact.store.busyCount > 0
                    loops: Animation.Infinite
                    alwaysRunToEnd: true
                    NumberAnimation { to: 0.3; duration: 700; easing.type: Easing.InOutQuad }
                    NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutQuad }
                }
            }

            Text {
                visible: compact.store.pendingCount > 0
                text: compact.store.pendingCount
                color: Kirigami.Theme.textColor
                font: Kirigami.Theme.defaultFont
            }
        }
    }

    Zone {
        Layout.fillWidth: compact.vertical
        Layout.fillHeight: !compact.vertical
        Layout.minimumWidth: compact.vertical ? 0 : Kirigami.Units.iconSizes.small
        Layout.minimumHeight: compact.vertical ? Kirigami.Units.iconSizes.small : 0

        Accessible.role: Accessible.Button
        Accessible.name: "Show projects"
        onClicked: compact.toggleRequested()

        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.small
            height: width
            source: compact.expanded ? "arrow-up-symbolic" : "arrow-down-symbolic"
            isMask: true
            color: Kirigami.Theme.textColor
            opacity: 0.7
        }
    }
}
