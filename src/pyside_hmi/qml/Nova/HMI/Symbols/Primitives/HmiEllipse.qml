// L1 基础图元：椭圆
import QtQuick
import Nova.Services

Item {
    id: root
    property color fill: NovaTheme.surfaceAlt
    property color stroke: NovaTheme.outlineStrong
    property real borderWidth: 2

    Rectangle {
        anchors.fill: parent
        radius: Math.min(width, height) / 2
        color: root.fill
        border.color: root.stroke
        border.width: Math.max(0, root.borderWidth)
    }
}
