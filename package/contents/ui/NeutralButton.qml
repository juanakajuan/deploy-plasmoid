import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

// The theme's own buttons have a blue-gray fill. This one only lightens what is behind it.
QQC2.AbstractButton {
    id: button

    property bool filled: false

    horizontalPadding: Kirigami.Units.largeSpacing
    verticalPadding: Kirigami.Units.smallSpacing + 1
    opacity: enabled ? 1 : 0.5

    background: Rectangle {
        radius: Kirigami.Units.cornerRadius
        color: Qt.alpha(Kirigami.Theme.textColor,
            (button.filled ? 0.12 : 0) + (button.down ? 0.14 : button.hovered ? 0.08 : 0))
        border.width: button.visualFocus ? 1 : 0
        border.color: Kirigami.Theme.focusColor
    }

    contentItem: Item {
        implicitWidth: content.implicitWidth
        implicitHeight: content.implicitHeight

        RowLayout {
            id: content
            anchors.centerIn: parent
            spacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                visible: button.icon.name !== ""
                implicitWidth: Kirigami.Units.iconSizes.small
                implicitHeight: Kirigami.Units.iconSizes.small
                source: button.icon.name
                isMask: true
                color: Kirigami.Theme.textColor
            }
            QQC2.Label {
                text: button.text
            }
        }
    }
}
