// L2 工业图元：三色报警塔灯（安全色恒定，不随主题漂移）
import QtQuick
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property string stateSlot: "normal"
    property bool active: true

    readonly property string activeLamp: {
        if (!root.active || root.stateSlot === "offline")
            return "off"
        if (root.stateSlot === "fault")
            return "red"
        if (root.stateSlot === "warning")
            return "amber"
        return "green"
    }

    Column {
        anchors.centerIn: parent
        spacing: 4
        Rectangle {
            width: Math.min(36, parent.width)
            height: Math.max(16, (parent.height - 8) / 3)
            radius: width / 2
            color: root.activeLamp === "red" ? Hmi.HmiSafetyPalette.alarm : Hmi.HmiSafetyPalette.outline
            border.color: Hmi.HmiSafetyPalette.outlineStrong
            border.width: 1
        }
        Rectangle {
            width: Math.min(36, parent.width)
            height: Math.max(16, (parent.height - 8) / 3)
            radius: width / 2
            color: root.activeLamp === "amber" ? Hmi.HmiSafetyPalette.warning : Hmi.HmiSafetyPalette.outline
            border.color: Hmi.HmiSafetyPalette.outlineStrong
            border.width: 1
        }
        Rectangle {
            width: Math.min(36, parent.width)
            height: Math.max(16, (parent.height - 8) / 3)
            radius: width / 2
            color: root.activeLamp === "green" ? Hmi.HmiSafetyPalette.ok : Hmi.HmiSafetyPalette.outline
            border.color: Hmi.HmiSafetyPalette.outlineStrong
            border.width: 1
        }
    }
}
