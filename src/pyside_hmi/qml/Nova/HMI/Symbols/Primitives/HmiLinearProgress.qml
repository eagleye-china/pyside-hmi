// L1 基础图元：线性进度（委托 pyside-nova NovaLinearProgress）
import QtQuick
import Nova.Controls
import Nova.Services

Item {
    id: root
    property real modelValue: 0.5
    property color tint: NovaTheme.primary
    property color trackColor: NovaTheme.outline
    property bool stripe: false
    property bool rounded: true

    NovaLinearProgress {
        anchors.fill: parent
        modelValue: root.modelValue
        tint: root.tint
        trackColor: root.trackColor
        stripe: root.stripe
        rounded: root.rounded
        a11yLabel: "进度 " + Math.round(root.modelValue * 100) + "%"
    }
}
