import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Rectangle {
    id: row

    required property var project
    property bool expanded: false

    signal toggled()
    signal command(string name, var options)

    readonly property bool deployable: !["no-script", "missing", "error"].includes(project.state)

    readonly property bool hasTargets: project.targets.length > 0

    implicitHeight: column.implicitHeight
    radius: Kirigami.Units.cornerRadius
    color: Qt.alpha(Kirigami.Theme.textColor, expanded ? 0.08 : hover.hovered ? 0.06 : 0.03)

    HoverHandler { id: hover }

    ColumnLayout {
        id: column
        width: parent.width
        spacing: 0

        QQC2.AbstractButton {
            id: header
            Layout.fillWidth: true
            padding: Kirigami.Units.largeSpacing
            onClicked: row.toggled()
            Accessible.name: row.project.name + ", " + row.project.detail

            background: Rectangle {
                radius: row.radius
                color: "transparent"
                border.width: header.visualFocus ? 1 : 0
                border.color: Kirigami.Theme.focusColor
            }

            contentItem: RowLayout {
                spacing: Kirigami.Units.largeSpacing

                StatusIcon {
                    id: status
                    deployState: row.project.state
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    RowLayout {
                        spacing: Kirigami.Units.smallSpacing
                        QQC2.Label {
                            Layout.maximumWidth: row.width / 2
                            text: row.project.name
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            font.weight: Font.DemiBold
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            text: row.project.branch
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            font: Kirigami.Theme.smallFont
                            color: Kirigami.Theme.textColor
                            opacity: 0.5
                        }
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: row.project.detail
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                        color: status.isProblem ? status.color : Kirigami.Theme.textColor
                        opacity: status.isProblem ? 1 : 0.7
                    }
                }

                NeutralButton {
                    // With several targets, this button deploys the pending ones. The expanded row can force the rest.
                    visible: row.project.busy || row.project.pending || (row.deployable && !row.hasTargets)
                    filled: row.project.pending || row.project.busy
                    text: row.project.busy ? "Cancel" : row.project.state === "failed" ? "Retry" : "Deploy"
                    onClicked: row.command(row.project.busy ? "cancel" : "deploy", [])
                }
            }
        }

        QQC2.Label {
            visible: row.project.warning !== ""
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            Layout.topMargin: 0
            text: row.project.warning
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font: Kirigami.Theme.smallFont
            color: Kirigami.Theme.neutralTextColor
        }

        ColumnLayout {
            visible: row.expanded
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            Layout.topMargin: 0
            spacing: Kirigami.Units.smallSpacing

            QQC2.Label {
                Layout.fillWidth: true
                text: row.project.path
                textFormat: Text.PlainText
                elide: Text.ElideMiddle
                font: Kirigami.Theme.smallFont
                opacity: 0.7
            }

            Repeater {
                model: row.project.targets

                delegate: RowLayout {
                    id: targetRow
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.largeSpacing

                    StatusIcon {
                        id: targetStatus
                        deployState: targetRow.modelData.state
                    }
                    QQC2.Label {
                        text: targetRow.modelData.name
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: targetRow.modelData.detail
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                        color: targetStatus.isProblem ? targetStatus.color : Kirigami.Theme.textColor
                        opacity: targetStatus.isProblem ? 1 : 0.7
                    }
                    NeutralButton {
                        visible: targetRow.modelData.pending && !row.project.busy
                        text: "Mark deployed"
                        onClicked: row.command("mark", ["--target", targetRow.modelData.name])
                    }
                    NeutralButton {
                        visible: !row.project.busy
                        filled: targetRow.modelData.pending
                        text: "Deploy"
                        onClicked: row.command("deploy", ["--target", targetRow.modelData.name])
                    }
                }
            }

            Rectangle {
                visible: row.project.log.length > 0
                Layout.fillWidth: true
                implicitHeight: logText.implicitHeight + Kirigami.Units.smallSpacing * 2
                radius: Kirigami.Units.cornerRadius
                color: Qt.alpha(Kirigami.Theme.textColor, 0.05)

                QQC2.Label {
                    id: logText
                    anchors.fill: parent
                    anchors.margins: Kirigami.Units.smallSpacing
                    text: row.project.log.join("\n")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: "monospace"
                    font.pointSize: Kirigami.Theme.smallFont.pointSize
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                NeutralButton {
                    visible: row.hasTargets && row.deployable && !row.project.busy
                    icon.name: "run-build-install-symbolic"
                    text: "Deploy all targets"
                    onClicked: row.command("deploy", ["--all"])
                }
                NeutralButton {
                    visible: row.project.logPath !== ""
                    icon.name: "text-x-generic-symbolic"
                    text: "Full log"
                    onClicked: Qt.openUrlExternally("file://" + encodeURI(row.project.logPath))
                }
                NeutralButton {
                    visible: row.project.pending && !row.project.busy
                    icon.name: "checkmark-symbolic"
                    text: row.hasTargets ? "Mark all deployed" : "Mark deployed"
                    onClicked: row.command("mark", [])
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: "Use this if you already deployed the current files yourself"
                }
                NeutralButton {
                    visible: !row.project.busy
                    icon.name: "list-remove-symbolic"
                    text: "Remove from list"
                    onClicked: row.command("remove", [])
                }
            }
        }
    }
}
