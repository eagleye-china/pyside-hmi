// L2 工业图元：工业状态按钮（委托 HmiPushButton，状态色由安全色令牌仲裁）
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Hmi.HmiPushButton {
    id: root
    property string stateSlot: "normal"
    signal stateClicked()

    text: "启动"
    tint: root.stateSlot === "normal"
        ? NovaTheme.primary
        : Hmi.HmiSafetyPalette.stateColor(root.stateSlot)
    onClicked: root.stateClicked()
}
