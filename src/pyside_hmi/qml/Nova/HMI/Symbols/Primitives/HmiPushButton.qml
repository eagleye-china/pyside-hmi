// L1 基础图元：按钮（委托 pyside-nova NovaBtn，零裸样式）
import QtQuick
import Nova.Controls
import Nova.Services

Item {
    id: root
    property string text: "操作"
    property string variant: "filled"
    property color tint: NovaTheme.primary
    property bool disable: false
    property string a11yLabel: "操作按钮"
    signal clicked()

    NovaBtn {
        anchors.fill: parent
        text: root.text
        variant: root.variant
        tint: root.tint
        disable: root.disable
        a11yLabel: root.a11yLabel
        onClicked: root.clicked()
    }
}
