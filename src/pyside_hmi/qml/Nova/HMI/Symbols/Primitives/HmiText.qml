// L1 基础图元：文本
import QtQuick
import Nova.Services

Item {
    id: root
    property string text: "文本"
    property real fontSize: 14
    property color color: NovaTheme.textColor
    property string align: "left"
    property bool bold: false

    readonly property int _hAlign: root.align === "center" ? Text.AlignHCenter
        : (root.align === "right" ? Text.AlignRight : Text.AlignLeft)

    Text {
        anchors.fill: parent
        text: root.text
        color: root.color
        font.pixelSize: Math.max(6, root.fontSize)
        font.bold: root.bold
        horizontalAlignment: root._hAlign
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WrapAnywhere
        elide: Text.ElideRight
    }
}
