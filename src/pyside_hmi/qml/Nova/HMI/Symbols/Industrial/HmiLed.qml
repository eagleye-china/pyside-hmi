// L2 工业图元：LED 指示灯
import QtQuick
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root
    property bool on: true
    property string label: "运行"
    property string stateSlot: "normal"

    readonly property color lampColor: !root.on || root.stateSlot === "offline"
        ? Hmi.HmiSafetyPalette.offline
        : Hmi.HmiSafetyPalette.stateColor(root.stateSlot)

    Rectangle {
        id: dot
        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
        width: Math.min(14, root.height * 0.5)
        height: width
        radius: width / 2
        color: root.lampColor
        border.color: Hmi.HmiSafetyPalette.outlineStrong
        border.width: 1
    }
    Hmi.HmiText {
        anchors { left: dot.right; leftMargin: 6; right: parent.right; verticalCenter: parent.verticalCenter }
        height: parent.height
        text: root.label
        fontSize: 12
    }
}
