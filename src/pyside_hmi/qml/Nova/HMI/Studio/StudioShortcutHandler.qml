// src/pyside_hmi/qml/Nova/HMI/Studio/StudioShortcutHandler.qml
// Nova HMI Studio · 全局键盘/手势捕获（L5）：把 Qt 按键事件规范化为组合串上报。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + 自研 Nova.HMI.Symbols 图元，零裸控件/零 hex；
//   反向——chord 规范化、序列解析、命令检索与分发全部委托 core.shortcuts 与
//         pyside-orbit ShortcutStore，QML 只上报意图信号，不复制任何算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property bool spaceHeld: false
    property real lastPanX: 0
    property real lastPanY: 0

    // ── 意图信号（ShortcutStore.attach_handler 桥接 @action 受控写）──────
    signal keyPressed(string combo)
    signal zoomRequested(real factor, real x, real y)
    signal panRequested(real dx, real dy)
    signal spaceHeldChanged(bool held)

    // Qt.Key 数值 → L2 parse_chord 可识别的主键名（Qt.Key_* = 0x01000000 + 偏移）
    readonly property var specialNames: ({
        "32": "Space",
        "16777216": "Escape", "16777217": "Tab", "16777219": "Backspace",
        "16777220": "Enter", "16777221": "Enter", "16777223": "Delete",
        "16777232": "Home", "16777233": "End",
        "16777234": "Left", "16777235": "Up", "16777236": "Right", "16777237": "Down",
        "16777238": "PageUp", "16777239": "PageDown",
        "16777264": "F1", "16777265": "F2", "16777266": "F3", "16777267": "F4",
        "16777268": "F5", "16777269": "F6", "16777270": "F7", "16777271": "F8",
        "16777272": "F9", "16777273": "F10", "16777274": "F11", "16777275": "F12"
    })

    readonly property color surfaceToken: NovaTheme.surface
    readonly property color outlineToken: NovaTheme.outline
    readonly property color focusToken: NovaTheme.focusRing
    readonly property color mutedToken: NovaTheme.textMuted

    function keyName(event) {
        const named = root.specialNames[event.key]
        if (named !== undefined)
            return String(named)
        if (event.text !== undefined && event.text !== null && String(event.text).length > 0)
            return String(event.text).toUpperCase()
        return ""
    }

    function comboFrom(event) {
        const name = root.keyName(event)
        if (name === "")
            return ""
        const mods = []
        if (event.modifiers & Qt.ControlModifier) mods.push("Ctrl")
        if (event.modifiers & Qt.AltModifier) mods.push("Alt")
        if (event.modifiers & Qt.MetaModifier) mods.push("Meta")
        if (event.modifiers & Qt.ShiftModifier) mods.push("Shift")
        return mods.concat([name]).join("+")
    }

    // 离屏门禁/外部装配可直接调用的意图注入口（与真实 Keys 事件同一信号链）
    function emitKey(combo) { root.keyPressed(String(combo)) }
    function emitZoom(factor, x, y) { root.zoomRequested(factor, x, y) }
    function emitPan(dx, dy) { root.panRequested(dx, dy) }

    Keys.onPressed: function(event) {
        const combo = root.comboFrom(event)
        if (combo === "")
            return
        if (combo === "Space" || combo.indexOf("Space") !== -1) {
            // Space 是「按住并拖拽平移」的修饰键，不作为普通动作上报
            root.spaceHeld = true
            root.spaceHeldChanged(true)
            event.accepted = true
            return
        }
        root.keyPressed(combo)
        event.accepted = true
    }

    Keys.onReleased: function(event) {
        if (root.spaceHeld && root.keyName(event) === "Space") {
            root.spaceHeld = false
            root.spaceHeldChanged(false)
            event.accepted = true
        }
    }

    // Space+拖拽平移：仅在 Space 按住时激活，不干扰设计器其它指针交互
    MouseArea {
        id: panArea
        anchors.fill: parent
        enabled: root.spaceHeld
        hoverEnabled: false
        onPressed: function(mouse) {
            root.lastPanX = mouse.x
            root.lastPanY = mouse.y
            mouse.accepted = true
        }
        onPositionChanged: function(mouse) {
            if (!root.spaceHeld)
                return
            root.panRequested(mouse.x - root.lastPanX, mouse.y - root.lastPanY)
            root.lastPanX = mouse.x
            root.lastPanY = mouse.y
        }
    }

    // Ctrl+滚轮缩放：以指针为锚点
    MouseArea {
        anchors.fill: parent
        enabled: !root.spaceHeld
        propagateComposedEvents: true
        onWheel: function(wheel) {
            if (wheel.modifiers & Qt.ControlModifier) {
                const factor = wheel.angleDelta.y > 0 ? 1.2 : 1.0 / 1.2
                root.zoomRequested(factor, wheel.x, wheel.y)
                wheel.accepted = true
            } else {
                wheel.accepted = false
            }
        }
    }

    // Space 平移态的视觉提示（自研图元，NovaTheme 令牌）
    Hmi.HmiRect {
        x: 8
        y: parent.height - 26
        width: 132
        height: 20
        visible: root.spaceHeld
        fill: root.surfaceToken
        stroke: root.focusToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "Space · 拖拽平移"
            color: root.mutedToken
            fontSize: 10
            align: "center"
        }
    }
}
