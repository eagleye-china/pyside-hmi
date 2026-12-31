// L2 工业图元：液位罐（Canvas 绘制，阈值与安全色独立仲裁）
import QtQuick
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property real level: 60
    property string unit: "%"
    property string title: "液位罐"
    property real warningThreshold: 80
    property real dangerThreshold: 95
    property string stateSlot: "normal"

    readonly property real ratioValue: Math.max(0, Math.min(1, root.level / 100))
    readonly property color statusColor: root.stateSlot !== "normal"
        ? Hmi.HmiSafetyPalette.stateColor(root.stateSlot)
        : (root.level >= root.dangerThreshold ? Hmi.HmiSafetyPalette.alarm
        : (root.level >= root.warningThreshold ? Hmi.HmiSafetyPalette.warning
        : Hmi.HmiSafetyPalette.ok))

    onRatioValueChanged: canvas.requestPaint()
    onStatusColorChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; bottomMargin: 22 }
        onPaint: {
            var ctx = getContext("2d")
            if (!ctx)
                return
            ctx.reset()
            var padX = width * 0.2
            var padY = height * 0.06
            var tw = width - padX * 2
            var th = height - padY * 2
            var fillH = (th - 4) * root.ratioValue

            ctx.fillStyle = Hmi.HmiSafetyPalette.surfaceAlt
            ctx.fillRect(padX, padY, tw, th)

            ctx.fillStyle = root.statusColor
            ctx.globalAlpha = 0.35
            ctx.fillRect(padX + 2, padY + th - 2 - fillH, tw - 4, fillH)
            ctx.globalAlpha = 1

            ctx.strokeStyle = Hmi.HmiSafetyPalette.outlineStrong
            ctx.lineWidth = 2
            ctx.strokeRect(padX, padY, tw, th)

            ctx.strokeStyle = Hmi.HmiSafetyPalette.outline
            ctx.lineWidth = 1
            for (let i = 1; i < 5; ++i) {
                const gy = padY + th * i / 5
                ctx.beginPath()
                ctx.moveTo(padX, gy)
                ctx.lineTo(padX + 8, gy)
                ctx.stroke()
            }
        }
    }
    Hmi.HmiText {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 20
        text: root.title + " " + root.level.toFixed(0) + root.unit
        fontSize: 11
        align: "center"
    }
}
