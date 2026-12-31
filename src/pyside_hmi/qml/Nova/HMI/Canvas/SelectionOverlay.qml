// src/pyside_hmi/qml/Nova/HMI/Canvas/SelectionOverlay.qml
// Nova HMI Canvas · 选择框 / 8 手柄 / 吸附参考线 / 拖动预览（L4）
// Dogfooding 双向闭环：
//   正向——100% 复用自研 Nova.HMI.Symbols 图元与 NovaTheme 令牌，零裸 Rectangle/Text/hex；
//   反向——交互判定全部委托 pyside_hmi.core.selection + pyside-orbit SelectionStore；
//          QML 只负责呈现并以信号上报指针事件，由 Python 桥接 @action 受控写入，
//          不复制任何吸附/几何算法（亦规避 orbit @action 未暴露 Q_INVOKABLE 的上游边界）。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    // ── 视图态（由 hmiSelection: SelectionStore 单向绑定）─────────────
    property var selection: null
    property real zoom: 1.0
    property real canvasWidth: 1920
    property real canvasHeight: 1080
    property bool interactive: true

    // ── 指针事件上报（Python 侧 SelectionStore.attach_overlay 桥接 @action）──
    signal pointerPressed(real x, real y, bool additive)
    signal pointerMoved(real x, real y)
    signal pointerReleased(real x, real y)
    signal handlePressed(string handle, real x, real y)
    signal handleMoved(real x, real y, bool keepAspect)
    signal handleReleased(real x, real y, bool keepAspect)

    // ── Nova 令牌：红=边缘 / 蓝=居中 / 绿=等距（承袭 Mini-Designer 语义）──
    readonly property color selectionColor: NovaTheme.focusRing
    readonly property color handleFill: NovaTheme.surface
    readonly property color edgeGuideColor: NovaTheme.negative
    readonly property color centerGuideColor: NovaTheme.info
    readonly property color spacingGuideColor: NovaTheme.positive
    readonly property real unitScale: Math.max(0.1, root.zoom)
    readonly property real lineWidth: Math.max(0.5, 1.6 / root.unitScale)
    readonly property real handleSize: Math.max(4.0, 9.0 / root.unitScale)
    readonly property bool hasBounds: root.selection !== null
        && root.selection.bounds_dict !== undefined
        && Object.keys(root.selection.bounds_dict).length > 0
    readonly property var previewDeltas: (root.selection && root.selection.dragging
        && root.selection.preview && root.selection.preview.deltas)
        ? root.selection.preview.deltas : ({})

    function guideColor(kind) {
        if (kind === "center") return root.centerGuideColor
        if (kind === "spacing") return root.spacingGuideColor
        return root.edgeGuideColor
    }

    function handleCursor(name) {
        if (name === "nw" || name === "se") return Qt.SizeFDiagCursor
        if (name === "ne" || name === "sw") return Qt.SizeBDiagCursor
        if (name === "n" || name === "s") return Qt.SizeVerCursor
        return Qt.SizeHorCursor
    }

    // 三色智能吸附参考线（延伸出画布 40 文档像素）
    Repeater {
        model: root.selection ? root.selection.guides : []
        Hmi.HmiLine {
            required property var modelData
            anchors.fill: parent
            stroke: root.guideColor(modelData.kind)
            strokeWidth: root.lineWidth
            x1: modelData.axis === "x" ? modelData.position : -40 / root.unitScale
            y1: modelData.axis === "x" ? -40 / root.unitScale : modelData.position
            x2: modelData.axis === "x" ? modelData.position : root.canvasWidth + 40 / root.unitScale
            y2: modelData.axis === "x" ? root.canvasHeight + 40 / root.unitScale : modelData.position
            z: 2
        }
    }

    // 拖动/缩放预览虚影：仅来自 SelectionStore.preview，绝不触碰文档
    Repeater {
        model: Object.keys(root.previewDeltas).map(function (k) { return root.previewDeltas[k] })
        Hmi.HmiRect {
            required property var modelData
            x: modelData.x
            y: modelData.y
            width: modelData.w
            height: modelData.h
            fill: "transparent"
            stroke: root.selectionColor
            borderWidth: root.lineWidth
            opacity: 0.55
            z: 2
        }
    }

    // 选择包围框
    Hmi.HmiRect {
        visible: root.hasBounds
        x: root.hasBounds ? root.selection.bounds_dict.x : 0
        y: root.hasBounds ? root.selection.bounds_dict.y : 0
        width: root.hasBounds ? root.selection.bounds_dict.w : 0
        height: root.hasBounds ? root.selection.bounds_dict.h : 0
        fill: "transparent"
        stroke: root.selectionColor
        borderWidth: root.lineWidth
        z: 2
    }

    // 8 缩放手柄
    Repeater {
        model: root.selection ? root.selection.handles_dict : []
        Hmi.HmiRect {
            id: handleItem
            required property var modelData
            x: modelData.x - root.handleSize / 2
            y: modelData.y - root.handleSize / 2
            width: root.handleSize
            height: root.handleSize
            fill: root.handleFill
            stroke: root.selectionColor
            borderWidth: root.lineWidth
            z: 3
            MouseArea {
                anchors.fill: parent
                enabled: root.interactive
                cursorShape: root.handleCursor(handleItem.modelData.handle)
                onPressed: function(mouse) {
                    if (!root.selection) return
                    root.handlePressed(handleItem.modelData.handle,
                                       parent.x + mouse.x, parent.y + mouse.y)
                    mouse.accepted = true
                }
                onPositionChanged: function(mouse) {
                    if (root.selection && root.selection.dragging)
                        root.handleMoved(parent.x + mouse.x, parent.y + mouse.y,
                                         (mouse.modifiers & Qt.ShiftModifier) !== 0)
                }
                onReleased: function(mouse) {
                    if (root.selection && root.selection.dragging)
                        root.handleReleased(parent.x + mouse.x, parent.y + mouse.y,
                                            (mouse.modifiers & Qt.ShiftModifier) !== 0)
                }
            }
        }
    }

    // 画布交互层：点选 / 拖动 / 框选（仅设计态启用）
    MouseArea {
        id: surface
        anchors.fill: parent
        enabled: root.interactive
        z: 1
        onPressed: function(mouse) {
            if (!root.selection) return
            var additive = (mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier)) !== 0
            root.pointerPressed(mouse.x, mouse.y, additive)
        }
        onPositionChanged: function(mouse) {
            if (!root.selection) return
            if (root.selection.dragging || root.selection.marquee_active)
                root.pointerMoved(mouse.x, mouse.y)
        }
        onReleased: function(mouse) {
            if (!root.selection) return
            if (root.selection.dragging || root.selection.marquee_active)
                root.pointerReleased(mouse.x, mouse.y)
        }
    }
}
