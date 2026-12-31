// src/pyside_hmi/qml/Nova/HMI/Symbols/Primitives/HmiRect.qml
// L1 基础图元：矩形。几何由宿主文档坐标驱动，状态色由 HmiSafetyPalette 统一仲裁。
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property color fill: NovaTheme.surface
    property color stroke: NovaTheme.outline
    property real borderWidth: 1
    property real radius: 0
    property string stateSlot: "normal"

    readonly property color _edge: root.stateSlot === "normal"
        ? root.stroke
        : Hmi.HmiSafetyPalette.stateColor(root.stateSlot)

    Rectangle {
        anchors.fill: parent
        radius: Math.max(0, root.radius)
        color: root.fill
        border.color: root._edge
        border.width: Math.max(0, root.borderWidth)
    }
}
