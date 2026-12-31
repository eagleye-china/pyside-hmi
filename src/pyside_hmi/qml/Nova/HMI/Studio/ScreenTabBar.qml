// src/pyside_hmi/qml/Nova/HMI/Studio/ScreenTabBar.qml
// Nova HMI Studio · 多画面标签栏（L5）：激活 / 新建 / 复制 / 关闭 / 重命名 / 改类型 / 排序。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls（NovaInput / NovaSelect）+ 自研图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——标签派生、关闭护栏、ID 去冲突、切屏编排委托 core.screens 与
//         pyside-orbit ScreenTabsStore，QML 只以信号上报意图。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var screens: null
    property real tabWidth: 132
    property real tabHeight: 36

    // ── 意图信号（ScreenTabsStore.attach_panel 桥接 @action 受控写）──────
    signal tabActivated(string screenId)
    signal tabCreated(string name, string kind)
    signal tabDuplicated(string screenId)
    signal tabClosed(string screenId)
    signal tabRenamed(string screenId, string name)
    signal tabKindChanged(string screenId, string kind)
    signal tabMoved(string screenId, int index)
    signal screensUndo()
    signal screensRedo()

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property var tabs: root.screens ? root.screens.tabs : []
    readonly property var kindOptions: root.screens ? root.screens.kind_options : []
    readonly property var references: root.screens ? root.screens.references : []
    readonly property string activeId: root.screens ? root.screens.active_id : ""
    readonly property string message: root.screens ? root.screens.message : ""

    // ── Nova 令牌 ───────────────────────────────────────────────────────
    readonly property color surfaceToken: NovaTheme.surface
    readonly property color surfaceAltToken: NovaTheme.surfaceAlt
    readonly property color outlineToken: NovaTheme.outline
    readonly property color textToken: NovaTheme.textColor
    readonly property color mutedToken: NovaTheme.textMuted
    readonly property color focusToken: NovaTheme.focusRing
    readonly property color infoToken: NovaTheme.info
    readonly property color positiveToken: NovaTheme.positive
    readonly property color negativeToken: NovaTheme.negative
    readonly property color warningToken: NovaTheme.warning

    function accentColor(key) {
        if (key === "info") return root.infoToken
        if (key === "positive") return root.positiveToken
        if (key === "warning") return root.warningToken
        if (key === "focusRing") return root.focusToken
        return root.outlineToken
    }

    function activeTab() {
        for (let i = 0; i < root.tabs.length; i++) {
            if (root.tabs[i].active) return root.tabs[i]
        }
        return root.tabs.length > 0 ? root.tabs[0] : null
    }

    function activeIndex() {
        for (let i = 0; i < root.tabs.length; i++) {
            if (root.tabs[i].active) return i
        }
        return 0
    }

    // ── 底板 ────────────────────────────────────────────────────────────
    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.surfaceToken
        stroke: root.outlineToken
        borderWidth: 1
    }

    // ── 标签行 ──────────────────────────────────────────────────────────
    Repeater {
        model: root.tabs
        Hmi.HmiRect {
            id: tabItem
            required property var modelData
            required property int index
            readonly property color accent: root.accentColor(tabItem.modelData.accent)
            x: 8 + index * (root.tabWidth + 4)
            y: 8
            width: root.tabWidth
            height: root.tabHeight
            fill: tabItem.modelData.active ? root.focusToken : root.surfaceAltToken
            stroke: tabItem.modelData.active ? tabItem.accent : root.outlineToken
            borderWidth: tabItem.modelData.active ? 2 : 1
            radius: 3

            Hmi.HmiText {
                x: 6
                y: 3
                width: parent.width - (tabItem.modelData.closable ? 28 : 12)
                height: 16
                text: tabItem.modelData.name
                color: root.textToken
                fontSize: 11
                bold: true
                z: 1
            }
            Hmi.HmiText {
                x: 6
                y: 20
                width: parent.width - 12
                height: 12
                text: tabItem.modelData.kindLabel + " · " + tabItem.modelData.elementCount + " 图元"
                color: root.mutedToken
                fontSize: 9
                z: 1
            }
            Hmi.HmiRect {
                visible: tabItem.modelData.closable
                x: parent.width - 20
                y: 5
                width: 15
                height: 15
                fill: root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 2
                z: 3
                Hmi.HmiText {
                    anchors.fill: parent
                    text: "×"
                    color: root.negativeToken
                    fontSize: 10
                    align: "center"
                }
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.tabClosed(String(tabItem.modelData.id))
                        mouse.accepted = true
                    }
                }
            }
            MouseArea {
                anchors.fill: parent
                z: 0
                onPressed: function(mouse) {
                    root.tabActivated(String(tabItem.modelData.id))
                    mouse.accepted = true
                }
            }
        }
    }

    // 新建按钮
    Hmi.HmiRect {
        id: addBtn
        x: 8 + root.tabs.length * (root.tabWidth + 4)
        y: 8
        width: 32
        height: root.tabHeight
        fill: root.surfaceAltToken
        stroke: root.focusToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "+"
            color: root.focusToken
            fontSize: 16
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.tabCreated("", "base")
                mouse.accepted = true
            }
        }
    }

    // ── 工具行：重命名 / 类型 / 复制 / 排序 / 撤销重做 ────────────────────
    NovaInput {
        id: renameEditor
        x: 8
        y: 54
        width: 150
        height: 34
        label: "画面名称"
        modelValue: root.activeTab() !== null ? root.activeTab().name : ""
        a11yLabel: "画面名称"
        onEditingFinished: root.tabRenamed(root.activeId, String(renameEditor.modelValue))
    }

    NovaSelect {
        id: kindEditor
        property bool _ready: false
        x: 164
        y: 54
        width: 130
        height: 34
        options: root.kindOptions
        optionLabel: "label"
        optionValue: "value"
        emitValue: true
        modelValue: root.activeTab() !== null ? root.activeTab().kind : "base"
        Component.onCompleted: kindEditor._ready = true
        onModelValueChanged: {
            // modelValue 由 activeTab().kind 绑定驱动；切屏/刷新导致的同步变化
            // 不得反向写回文档，只有用户选择了与当前画面不同的类型才上报意图。
            const t = root.activeTab()
            if (kindEditor._ready && root.activeId !== "" && t !== null
                    && String(kindEditor.modelValue) !== t.kind)
                root.tabKindChanged(root.activeId, String(kindEditor.modelValue))
        }
    }

    Hmi.HmiRect {
        x: 300
        y: 54
        width: 52
        height: 34
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "复制"
            color: root.infoToken
            fontSize: 10
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.tabDuplicated(root.activeId)
                mouse.accepted = true
            }
        }
    }
    Hmi.HmiRect {
        x: 356
        y: 54
        width: 34
        height: 34
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "←"
            color: root.infoToken
            fontSize: 12
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.tabMoved(root.activeId, root.activeIndex() - 1)
                mouse.accepted = true
            }
        }
    }
    Hmi.HmiRect {
        x: 394
        y: 54
        width: 34
        height: 34
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "→"
            color: root.infoToken
            fontSize: 12
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.tabMoved(root.activeId, root.activeIndex() + 1)
                mouse.accepted = true
            }
        }
    }
    Hmi.HmiRect {
        x: 432
        y: 54
        width: 44
        height: 34
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "撤销"
            color: root.infoToken
            fontSize: 10
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.screensUndo()
                mouse.accepted = true
            }
        }
    }
    Hmi.HmiRect {
        x: 480
        y: 54
        width: 44
        height: 34
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "重做"
            color: root.infoToken
            fontSize: 10
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.screensRedo()
                mouse.accepted = true
            }
        }
    }

    // 关闭护栏 / 即时诊断
    Hmi.HmiText {
        x: 10
        y: 94
        width: Math.max(60, root.width - 20)
        height: 14
        text: root.message !== "" ? root.message
            : (root.references.length > 0
                ? "当前画面被 " + root.references.length + " 处引用（母版 / 动作目标）" : "")
        color: root.message !== "" ? root.negativeToken : root.warningToken
        fontSize: 9
    }
}
