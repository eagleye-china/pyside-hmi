// L1 基础图元：分组容器（组合 HmiRect + HmiText，暴露默认内容槽）
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    default property alias content: contentHost.data
    property string title: "分组"
    property color fill: NovaTheme.surface
    property color stroke: NovaTheme.outline
    property real radius: 8

    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.fill
        stroke: root.stroke
        radius: root.radius
        borderWidth: 1
    }
    Hmi.HmiText {
        anchors { left: parent.left; leftMargin: 10; top: parent.top; topMargin: 6; right: parent.right; rightMargin: 10 }
        height: 24
        text: root.title
        fontSize: 13
        bold: true
    }
    Item {
        id: contentHost
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: 34; bottom: parent.bottom; bottomMargin: 10 }
    }
}
