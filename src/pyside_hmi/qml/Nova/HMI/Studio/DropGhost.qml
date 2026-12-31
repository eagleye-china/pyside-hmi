// src/pyside_hmi/qml/Nova/HMI/Studio/DropGhost.qml
// Nova HMI Studio · 图元库拖放落点虚影（L4/L5 画布叠加层）：文档坐标，零文档写入。
// Dogfooding：100% 复用自研 Nova.HMI.Symbols 图元与 NovaTheme 令牌；
// 落点几何与合法性完全来自 LibraryStore.ghost / drop_valid（由 core.library 规划）。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var library: null
    property real zoom: 1.0

    readonly property var ghost: root.library ? root.library.ghost : ({})
    readonly property bool active: root.library !== null && root.library.dragging
        && Object.keys(root.ghost).length > 0
    readonly property bool valid: root.library !== null && root.library.drop_valid
    readonly property real unitScale: Math.max(0.1, root.zoom)
    readonly property real lineWidth: Math.max(0.5, 2.0 / root.unitScale)

    readonly property color focusToken: NovaTheme.focusRing
    readonly property color negativeToken: NovaTheme.negative
    readonly property color surfaceAltToken: NovaTheme.surfaceAlt
    readonly property color outlineToken: NovaTheme.outline
    readonly property color textToken: NovaTheme.textColor
    readonly property color mutedToken: NovaTheme.textMuted

    // 落点框（绿/品牌色=可放置，红=禁止）
    Hmi.HmiRect {
        visible: root.active
        x: root.active ? root.ghost.x : 0
        y: root.active ? root.ghost.y : 0
        width: root.active ? root.ghost.w : 0
        height: root.active ? root.ghost.h : 0
        fill: "transparent"
        stroke: root.valid ? root.focusToken : root.negativeToken
        borderWidth: root.lineWidth
        radius: 3 / root.unitScale
        opacity: 0.85
        z: 4
    }

    // 落点标签：类型名 + 尺寸 + 元素 ID
    Hmi.HmiRect {
        visible: root.active
        x: root.active ? root.ghost.x : 0
        y: root.active ? root.ghost.y - 22 / root.unitScale : 0
        width: 190 / root.unitScale
        height: 20 / root.unitScale
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: root.lineWidth / 2
        radius: 2 / root.unitScale
        z: 5
        Hmi.HmiText {
            anchors.fill: parent
            text: root.active
                ? root.ghost.displayName + " · " + root.ghost.w + "×" + root.ghost.h
                    + " · " + root.ghost.elementId
                : ""
            color: root.valid ? root.textToken : root.negativeToken
            fontSize: 10 / root.unitScale
            align: "center"
        }
    }

    // 禁止落点原因
    Hmi.HmiText {
        visible: root.active && !root.valid
        x: root.active ? root.ghost.x : 0
        y: root.active ? root.ghost.y + root.ghost.h + 4 / root.unitScale : 0
        width: 260 / root.unitScale
        height: 18 / root.unitScale
        text: root.active ? root.ghost.reason : ""
        color: root.negativeToken
        fontSize: 10 / root.unitScale
        z: 5
    }
}
