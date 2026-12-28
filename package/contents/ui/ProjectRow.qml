import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Rectangle {
    id: row

    required property var project
    property bool expanded: false

    signal toggled()
    signal command(string name)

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
    })[project.state]
    readonly property bool highlightsDetail: ["no-script", "missing", "error", "failed"].includes(project.state)
    readonly property bool deployable: !["no-script", "missing"].includes(project.state)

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

                Item {
                    implicitWidth: Kirigami.Units.iconSizes.small
                    implicitHeight: Kirigami.Units.iconSizes.small

                    Kirigami.Icon {
                        anchors.fill: parent
                        visible: row.look.icon !== "" && row.look.icon !== "dot"
                        source: row.look.icon
                        isMask: true
                        color: row.look.color
                    }
                    Rectangle {
                        anchors.centerIn: parent
                        visible: row.look.icon === "dot"
                        width: Math.round(parent.width / 2)
                        height: width
                        radius: width / 2
                        color: row.look.color
                    }
                    QQC2.BusyIndicator {
                        anchors.fill: parent
                        padding: 0
                        visible: row.project.state === "running"
                        running: visible
                    }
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
                        color: row.highlightsDetail ? row.look.color : Kirigami.Theme.textColor
                        opacity: row.highlightsDetail ? 1 : 0.7
                    }
                }

                NeutralButton {
                    visible: row.project.busy || row.deployable
                    filled: row.project.pending || row.project.busy
                    text: row.project.busy ? "Cancel" : row.project.state === "failed" ? "Retry" : "Deploy"
                    onClicked: row.command(row.project.busy ? "cancel" : "deploy")
                }
            }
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
                    visible: row.project.logPath !== ""
                    icon.name: "text-x-generic-symbolic"
                    text: "Full log"
                    onClicked: Qt.openUrlExternally("file://" + encodeURI(row.project.logPath))
                }
                NeutralButton {
                    visible: ["new", "changed", "failed"].includes(row.project.state)
                    icon.name: "checkmark-symbolic"
                    text: "Mark deployed"
                    onClicked: row.command("mark")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: "Use this if you already deployed the current files yourself"
                }
                NeutralButton {
                    visible: !row.project.busy
                    icon.name: "list-remove-symbolic"
                    text: "Remove from list"
                    onClicked: row.command("remove")
                }
            }
        }
    }
}
