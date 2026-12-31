// L1 基础图元：直线
import QtQuick
import QtQuick.Shapes
import Nova.Services

Item {
    id: root
    property real x1: 0
    property real y1: 10
    property real x2: 120
    property real y2: 10
    property color stroke: NovaTheme.outlineStrong
    property real strokeWidth: 2

    Shape {
        anchors.fill: parent
        ShapePath {
            strokeColor: root.stroke
            strokeWidth: Math.max(1, root.strokeWidth)
            capStyle: ShapePath.RoundCap
            startX: root.x1
            startY: root.y1
            PathLine { x: root.x2; y: root.y2 }
        }
    }
}
