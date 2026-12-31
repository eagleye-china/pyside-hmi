// L1 基础图元：折线（Canvas 绘制，points = [[x,y], ...]）
import QtQuick
import Nova.Services

Item {
    id: root
    property var points: [[0, 70], [40, 20], [80, 55], [160, 10]]
    property color stroke: NovaTheme.primary
    property real strokeWidth: 2
    property bool closed: false

    onPointsChanged: canvas.requestPaint()
    onClosedChanged: canvas.requestPaint()
    onStrokeChanged: canvas.requestPaint()
    onStrokeWidthChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d")
            if (!ctx || !root.points || root.points.length < 2)
                return
            ctx.reset()
            ctx.strokeStyle = root.stroke
            ctx.lineWidth = Math.max(1, root.strokeWidth)
            ctx.lineJoin = "round"
            ctx.lineCap = "round"
            ctx.beginPath()
            ctx.moveTo(root.points[0][0], root.points[0][1])
            for (let i = 1; i < root.points.length; ++i)
                ctx.lineTo(root.points[i][0], root.points[i][1])
            if (root.closed)
                ctx.closePath()
            ctx.stroke()
        }
    }
}
