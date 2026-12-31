// L1 基础图元：位图（P&ID 底图叠加）
import QtQuick

Item {
    id: root
    property string source: ""
    property string fillMode: "PreserveAspectFit"
    property real opacityValue: 1

    readonly property int _fillMode: root.fillMode === "PreserveAspectCrop" ? Image.PreserveAspectCrop
        : (root.fillMode === "Stretch" ? Image.Stretch
        : (root.fillMode === "Tile" ? Image.Tile : Image.PreserveAspectFit))

    Image {
        anchors.fill: parent
        source: root.source
        fillMode: root._fillMode
        opacity: Math.max(0, Math.min(1, root.opacityValue))
        asynchronous: true
    }
}
