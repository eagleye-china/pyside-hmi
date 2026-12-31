// L2 工业图元：圆形仪表（Canvas 绘制，阈值与安全色独立仲裁）
import QtQuick
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property real value: 50
    property real minValue: 0
    property real maxValue: 100
    property string unit: ""
    property string title: "仪表"
    property real warningThreshold: 70
    property real dangerThreshold: 90
    property int decimals: 1
    property string stateSlot: "normal"

    readonly property real ratioValue: {
        var span = root.maxValue - root.minValue
        if (span <= 0)
            return 0
        return Math.max(0, Math.min(1, (root.value - root.minValue) / span))
    }
    readonly property color arcColor: root.stateSlot !== "normal"
        ? Hmi.HmiSafetyPalette.stateColor(root.stateSlot)
        : (root.value >= root.dangerThreshold ? Hmi.HmiSafetyPalette.alarm
        : (root.value >= root.warningThreshold ? Hmi.HmiSafetyPalette.warning
        : Hmi.HmiSafetyPalette.ok))

    onRatioValueChanged: canvas.requestPaint()
    onArcColorChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d")
            if (!ctx)
                return
            ctx.reset()
            var cx = width / 2
            var cy = height / 2 + height * 0.06
            var r = Math.min(width, height) * 0.38
            var start = 135 * Math.PI / 180
            var span = 270 * Math.PI / 180
            ctx.lineWidth = Math.max(5, r * 0.14)
            ctx.lineCap = "round"

            ctx.strokeStyle = Hmi.HmiSafetyPalette.outline
            ctx.beginPath()
            ctx.arc(cx, cy, r, start, start + span)
            ctx.stroke()

            ctx.strokeStyle = root.arcColor
            ctx.beginPath()
            ctx.arc(cx, cy, r, start, start + span * root.ratioValue)
            ctx.stroke()

            ctx.strokeStyle = Hmi.HmiSafetyPalette.outlineStrong
            ctx.lineWidth = 1
            for (let i = 0; i <= 10; ++i) {
                const a = start + span * i / 10
                const inner = r - ctx.lineWidth - 6
                const outer = r - 2
                ctx.beginPath()
                ctx.moveTo(cx + inner * Math.cos(a), cy + inner * Math.sin(a))
                ctx.lineTo(cx + outer * Math.cos(a), cy + outer * Math.sin(a))
                ctx.stroke()
            }
        }
    }
    Hmi.HmiText {
        anchors { top: parent.top; topMargin: 6; left: parent.left; right: parent.right }
        height: 22
        text: root.title
        fontSize: 12
        align: "center"
    }
    Hmi.HmiText {
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter; verticalCenterOffset: height * 0.06 }
        width: parent.width - 24
        height: 30
        text: root.value.toFixed(Math.max(0, root.decimals)) + (root.unit ? " " + root.unit : "")
        fontSize: 18
        bold: true
        align: "center"
        color: root.arcColor
    }
}
