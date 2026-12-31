// L2 工业图元：球阀（Canvas 绘制，open/position 驱动阀芯角度）
import QtQuick
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property bool open: true
    property real position: 1
    property string label: "V-101"
    property string stateSlot: "normal"
    signal clicked()

    readonly property color statusColor: root.stateSlot !== "normal"
        ? Hmi.HmiSafetyPalette.stateColor(root.stateSlot)
        : (root.open ? Hmi.HmiSafetyPalette.ok : Hmi.HmiSafetyPalette.outlineStrong)

    onPositionChanged: canvas.requestPaint()
    onOpenChanged: canvas.requestPaint()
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
            var r = Math.min(width, height) * 0.28

            ctx.strokeStyle = Hmi.HmiSafetyPalette.outlineStrong
            ctx.lineWidth = 2
            ctx.beginPath()
            ctx.moveTo(0, cy)
            ctx.lineTo(cx - r, cy)
            ctx.moveTo(cx + r, cy)
            ctx.lineTo(width, cy)
            ctx.stroke()

            ctx.fillStyle = Hmi.HmiSafetyPalette.surfaceAlt
            ctx.strokeStyle = Hmi.HmiSafetyPalette.outlineStrong
            ctx.beginPath()
            ctx.moveTo(cx - r, cy - r)
            ctx.lineTo(cx, cy)
            ctx.lineTo(cx - r, cy + r)
            ctx.closePath()
            ctx.fill()
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(cx + r, cy - r)
            ctx.lineTo(cx, cy)
            ctx.lineTo(cx + r, cy + r)
            ctx.closePath()
            ctx.fill()
            ctx.stroke()

            ctx.fillStyle = root.statusColor
            ctx.beginPath()
            ctx.arc(cx, cy, r * 0.6, 0, Math.PI * 2)
            ctx.fill()

            var angle = (root.open ? 0 : Math.PI / 2) * (1 - Math.max(0, Math.min(1, root.position)))
            ctx.strokeStyle = root.statusColor
            ctx.lineWidth = 3
            ctx.beginPath()
            ctx.moveTo(cx, cy)
            ctx.lineTo(cx + Math.cos(-Math.PI / 2 + angle) * r * 1.15,
                       cy + Math.sin(-Math.PI / 2 + angle) * r * 1.15)
            ctx.stroke()
        }
    }
    Hmi.HmiText {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 16
        text: root.label
        fontSize: 10
        align: "center"
    }
    MouseArea {
        anchors.fill: parent
        onClicked: root.clicked()
    }
}
