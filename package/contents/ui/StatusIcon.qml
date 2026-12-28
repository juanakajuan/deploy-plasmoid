import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

// Shows a state from deployer.py. isProblem means the detail text should use the same color.
Item {
    id: icon

    required property string deployState
    readonly property var look: ({
        "current": { icon: "checkmark-symbolic", color: Kirigami.Theme.disabledTextColor },
        "new": { icon: "dot", color: Kirigami.Theme.textColor },
        "changed": { icon: "dot", color: Kirigami.Theme.textColor },
        "queued": { icon: "chronometer-symbolic", color: Kirigami.Theme.disabledTextColor },
        "running": { icon: "", color: Kirigami.Theme.textColor },
        "no-git": { icon: "question-symbolic", color: Kirigami.Theme.disabledTextColor },
        "no-script": { icon: "data-warning-symbolic", color: Kirigami.Theme.neutralTextColor },
        "missing": { icon: "data-warning-symbolic", color: Kirigami.Theme.neutralTextColor },
        "error": { icon: "data-error-symbolic", color: Kirigami.Theme.negativeTextColor },
        "failed": { icon: "data-error-symbolic", color: Kirigami.Theme.negativeTextColor }
    })[deployState]
    readonly property bool isProblem: ["no-script", "missing", "error", "failed"].includes(deployState)
    readonly property color color: look.color

    implicitWidth: Kirigami.Units.iconSizes.small
    implicitHeight: Kirigami.Units.iconSizes.small

    Kirigami.Icon {
        anchors.fill: parent
        visible: icon.look.icon !== "" && icon.look.icon !== "dot"
        source: icon.look.icon
        isMask: true
        color: icon.color
    }
    Rectangle {
        anchors.centerIn: parent
        visible: icon.look.icon === "dot"
        width: Math.round(parent.width / 2)
        height: width
        radius: width / 2
        color: icon.color
    }
    QQC2.BusyIndicator {
        anchors.fill: parent
        padding: 0
        visible: icon.deployState === "running"
        running: visible
    }
}
