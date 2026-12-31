// L1 基础图元：SVG 图元（矢量缩放、异步加载）
import QtQuick

Item {
    id: root
    property string source: ""
    property string fillMode: "PreserveAspectFit"
    property bool asynchronous: true

    readonly property int _fillMode: root.fillMode === "PreserveAspectCrop" ? Image.PreserveAspectCrop
        : (root.fillMode === "Stretch" ? Image.Stretch : Image.PreserveAspectFit)

    Image {
        anchors.fill: parent
        source: root.source
        fillMode: root._fillMode
        asynchronous: root.asynchronous
    }
}
