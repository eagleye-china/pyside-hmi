// L2 工业图元：离心泵（Canvas 绘制，running 驱动运行色）
import QtQuick
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property bool running: true
    property real speed: 1450
    property string label: "P-101"
    property string stateSlot: "normal"

    readonly property color statusColor: root.stateSlot !== "normal"
        ? Hmi.HmiSafetyPalette.stateColor(root.stateSlot)
        : (root.running ? Hmi.HmiSafetyPalette.ok : Hmi.HmiSafetyPalette.offline)

    onStatusColorChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; bottomMargin: 18 }
        onPaint: {
            var ctx = getContext("2d")
            if (!ctx)
                return
            ctx.reset()
            var cx = width / 2
            var cy = height / 2
            var r = Math.min(width, height) * 0.34

            ctx.strokeStyle = Hmi.HmiSafetyPalette.outlineStrong
            ctx.lineWidth = 2
            ctx.beginPath()
            ctx.moveTo(0, cy)
            ctx.lineTo(cx - r, cy)
            ctx.moveTo(cx + r, cy)
            ctx.lineTo(width, cy)
            ctx.stroke()

            ctx.fillStyle = Hmi.HmiSafetyPalette.surfaceAlt
            ctx.strokeStyle = root.statusColor
            ctx.lineWidth = 3
            ctx.beginPath()
            ctx.arc(cx, cy, r, 0, Math.PI * 2)
            ctx.fill()
            ctx.stroke()

            ctx.strokeStyle = root.statusColor
            ctx.lineWidth = 2
            for (let i = 0; i < 3; ++i) {
                const a = i * Math.PI * 2 / 3
                ctx.beginPath()
                ctx.moveTo(cx, cy)
                ctx.lineTo(cx + Math.cos(a) * r * 0.75, cy + Math.sin(a) * r * 0.75)
                ctx.stroke()
            }
        }
    }
    Hmi.HmiText {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 16
        text: root.label + (root.running ? " · " + root.speed.toFixed(0) + "rpm" : " · 停止")
        fontSize: 10
        align: "center"
    }
}
