pragma ComponentBehavior: Bound
// L2 工业图元：多通道实时趋势（Canvas 绘制；channels = [{ name, color, values }]）
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property var channels: []
    property real xRange: 60
    property real yMin: 0
    property real yMax: 100
    property int gridLines: 4
    property bool showLegend: true
    property string title: "实时趋势"

    readonly property var seriesColors: [
        NovaTheme.primary, NovaTheme.secondary, NovaTheme.accent,
        NovaTheme.info, NovaTheme.warning
    ]

    onChannelsChanged: canvas.requestPaint()
    onYMinChanged: canvas.requestPaint()
    onYMaxChanged: canvas.requestPaint()
    onGridLinesChanged: canvas.requestPaint()

    function append(channelIndex, value) {
        if (!root.channels || channelIndex < 0 || channelIndex >= root.channels.length)
            return
        const next = []
        for (let i = 0; i < root.channels.length; ++i) {
            const ch = root.channels[i]
            const arr = ch.values ? ch.values.slice() : []
            if (i === channelIndex) {
                arr.push(value)
                while (arr.length > Math.max(10, root.xRange))
                    arr.shift()
            }
            next.push({ name: ch.name, color: ch.color, values: arr })
        }
        root.channels = next
    }

    Hmi.HmiRect {
        anchors.fill: parent
        fill: NovaTheme.surface
        stroke: NovaTheme.outline
        radius: 6
    }
    Hmi.HmiText {
        anchors { left: parent.left; leftMargin: 10; top: parent.top; topMargin: 6; right: parent.right; rightMargin: 10 }
        height: 20
        text: root.title
        fontSize: 12
        bold: true
    }
    Canvas {
        id: canvas
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: 30; bottom: parent.bottom; bottomMargin: 8 }
        onPaint: {
            const ctx = getContext("2d")
            if (!ctx)
                return
            ctx.reset()
            const padL = 8
            const padR = 8
            const padT = 4
            const padB = 16
            const pw = Math.max(1, width - padL - padR)
            const ph = Math.max(1, height - padT - padB)
            const span = root.yMax - root.yMin
            const lines = Math.max(1, root.gridLines)
            ctx.strokeStyle = Hmi.HmiSafetyPalette.outline
            ctx.lineWidth = 1
            for (let g = 0; g <= lines; ++g) {
                const gy = padT + ph * g / lines
                ctx.beginPath()
                ctx.moveTo(padL, gy)
                ctx.lineTo(padL + pw, gy)
                ctx.stroke()
            }
            if (!root.channels)
                return
            for (let c = 0; c < root.channels.length; ++c) {
                const ch = root.channels[c]
                const vals = ch.values || []
                if (vals.length < 2)
                    continue
                ctx.strokeStyle = ch.color || root.seriesColors[c % root.seriesColors.length]
                ctx.lineWidth = 2
                ctx.beginPath()
                for (let i = 0; i < vals.length; ++i) {
                    const x = padL + pw * i / Math.max(1, vals.length - 1)
                    const norm = span > 0 ? Math.max(0, Math.min(1, (vals[i] - root.yMin) / span)) : 0
                    const y = padT + ph * (1 - norm)
                    if (i === 0)
                        ctx.moveTo(x, y)
                    else
                        ctx.lineTo(x, y)
                }
                ctx.stroke()
            }
        }
    }
    Row {
        id: legend
        visible: root.showLegend && !!root.channels && root.channels.length > 0
        anchors { left: parent.left; leftMargin: 10; bottom: parent.bottom; bottomMargin: 8 }
        spacing: 10
        Repeater {
            model: root.channels
            Row {
                id: delegateRow
                required property var modelData
                required property int index
                spacing: 4
                Rectangle {
                    width: 8; height: 8; radius: 4
                    color: delegateRow.modelData.color || root.seriesColors[delegateRow.index % root.seriesColors.length]
                }
                Hmi.HmiText {
                    width: 60; height: 14
                    text: delegateRow.modelData.name || ("CH" + (delegateRow.index + 1))
                    fontSize: 10
                }
            }
        }
    }
}
