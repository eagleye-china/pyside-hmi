// L1 基础图元：多边形（Canvas 绘制，points = [[x,y], ...]）
import QtQuick
import Nova.Services

Item {
    id: root
    property var points: [[60, 0], [120, 100], [0, 100]]
    property color fill: NovaTheme.surfaceAlt
    property color stroke: NovaTheme.outlineStrong
    property real strokeWidth: 2

    onPointsChanged: canvas.requestPaint()
    onFillChanged: canvas.requestPaint()
    onStrokeChanged: canvas.requestPaint()
    onStrokeWidthChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d")
            if (!ctx || !root.points || root.points.length < 3)
                return
            ctx.reset()
            ctx.fillStyle = root.fill
            ctx.strokeStyle = root.stroke
            ctx.lineWidth = Math.max(1, root.strokeWidth)
            ctx.beginPath()
            ctx.moveTo(root.points[0][0], root.points[0][1])
            for (let i = 1; i < root.points.length; ++i)
                ctx.lineTo(root.points[i][0], root.points[i][1])
            ctx.closePath()
            ctx.fill()
            ctx.stroke()
        }
    }
}
