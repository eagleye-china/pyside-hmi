// L3 行业复合图元：铝电解槽单元（纯属性驱动，零业务数据访问）
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property string cellName: "1# 电解槽"
    property real voltage: 4.10
    property real temperature: 960.0
    property string statusText: "运行正常"
    property string stateSlot: "normal"
    property real voltageMax: 4.5

    readonly property color statusColor: root.stateSlot !== "normal"
        ? Hmi.HmiSafetyPalette.stateColor(root.stateSlot)
        : (root.voltage > 4.2 ? Hmi.HmiSafetyPalette.alarm : Hmi.HmiSafetyPalette.ok)
    readonly property real voltageRatio: root.voltageMax > 0
        ? Math.max(0, Math.min(1, root.voltage / root.voltageMax))
        : 0

    Hmi.HmiRect {
        anchors.fill: parent
        fill: NovaTheme.surface
        stroke: root.statusColor
        borderWidth: 2
        radius: 8
        stateSlot: "normal"
    }
    Hmi.HmiText {
        anchors { left: parent.left; leftMargin: 12; top: parent.top; topMargin: 10; right: parent.right; rightMargin: 12 }
        height: 26
        text: root.cellName
        fontSize: 15
        bold: true
    }
    Hmi.HmiLed {
        id: statusLed
        anchors { right: parent.right; rightMargin: 12; top: parent.top; topMargin: 12 }
        width: 88
        height: 22
        on: true
        stateSlot: root.stateSlot === "normal" && root.voltage > 4.2 ? "fault" : root.stateSlot
        label: root.statusText
    }
    Hmi.HmiText {
        anchors { left: parent.left; leftMargin: 12; top: parent.top; topMargin: 48; right: parent.right; rightMargin: 12 }
        height: 24
        text: "电压  " + root.voltage.toFixed(2) + " V"
        fontSize: 16
        bold: true
        color: root.statusColor
    }
    Hmi.HmiLinearProgress {
        anchors { left: parent.left; leftMargin: 12; right: parent.right; rightMargin: 12; top: parent.top; topMargin: 78 }
        height: 10
        modelValue: root.voltageRatio
        tint: root.statusColor
        trackColor: NovaTheme.outline
    }
    Hmi.HmiText {
        anchors { left: parent.left; leftMargin: 12; right: parent.right; rightMargin: 12; top: parent.top; topMargin: 100 }
        height: 24
        text: "温度  " + root.temperature.toFixed(0) + " °C"
        fontSize: 14
    }
    Hmi.HmiText {
        anchors { left: parent.left; leftMargin: 12; right: parent.right; rightMargin: 12; bottom: parent.bottom; bottomMargin: 10 }
        height: 20
        text: "状态  " + root.statusText
        fontSize: 12
        color: NovaTheme.textMuted
    }
}
