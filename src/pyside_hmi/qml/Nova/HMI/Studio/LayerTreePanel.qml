// src/pyside_hmi/qml/Nova/HMI/Studio/LayerTreePanel.qml
// Nova HMI Studio · 图层树面板（L5）：z 序派生 / 分组 / 检索 / 显隐 / 锁定 / 重命名 / 重排。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls.NovaInput + 自研 Nova.HMI.Symbols 图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——节点派生、显隐锁定语义、Z 序算法委托 core.layers 与 pyside-orbit LayerStore，
//         QML 只以信号上报意图，由 Python 桥接 @action 受控写入，不复制任何领域算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var layers: null
    property real rowStride: 46
    property real rowTop: 132

    // ── 意图信号（LayerStore.attach_panel 桥接 @action 受控写）───────────
    signal layerQueryChanged(string text)
    signal layerGroupChanged(string mode)
    signal layerSelected(string elementId, bool additive)
    signal layerVisibilityToggled(string elementId)
    signal layerLockToggled(string elementId)
    signal layerRenamed(string elementId, string name)
    signal layerReordered(string elementId, string action)
    signal layerDeleted(string elementId)
    signal layersUndo()
    signal layersRedo()
    signal layerScrolled(real delta)

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property var nodes: root.layers ? root.layers.nodes : []
    readonly property var groups: root.layers ? root.layers.groups : []
    readonly property var selectedIds: root.layers ? root.layers.selected_ids : []
    readonly property string query: root.layers ? root.layers.query : ""
    readonly property string groupBy: root.layers ? root.layers.group_by : "kind"
    readonly property string screenId: root.layers ? root.layers.screen_id : ""
    readonly property string message: root.layers ? root.layers.message : ""
    readonly property int total: root.layers ? root.layers.total : 0
    readonly property int hiddenCount: root.layers ? root.layers.hidden_count : 0
    readonly property int lockedCount: root.layers ? root.layers.locked_count : 0

    // ── P5 行窗口化（L2 VirtualWindow 投影；delegate 复用而非全量实例化）──
    readonly property int windowStart: root.layers ? root.layers.window_start : 0
    readonly property int windowCount: root.layers ? root.layers.window_count : 0
    readonly property real scrollY: root.layers ? root.layers.scroll_y : 0.0
    readonly property bool virtualized: root.windowCount > 0
    readonly property int rowCount: root.virtualized ? root.windowCount : root.nodes.length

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

    readonly property var groupModes: [
        {label: "按层级", value: "kind"},
        {label: "按分类", value: "category"}
    ]

    function accentColor(key) {
        if (key === "info") return root.infoToken
        if (key === "positive") return root.positiveToken
        if (key === "warning") return root.warningToken
        if (key === "focusRing") return root.focusToken
        return root.outlineToken
    }

    // ── 面板底板（自研图元）─────────────────────────────────────────────
    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.surfaceToken
        stroke: root.outlineToken
        borderWidth: 1
    }

    Hmi.HmiRect {
        x: 8
        y: 8
        width: Math.max(80, root.width - 16)
        height: 40
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        Hmi.HmiText {
            x: 8
            y: 3
            width: parent.width - 16
            height: 18
            text: "图层树 · " + (root.screenId === "" ? "无画面" : root.screenId)
            color: root.textToken
            fontSize: 13
            bold: true
        }
        Hmi.HmiText {
            x: 8
            y: 22
            width: parent.width - 16
            height: 14
            text: "共 " + root.total + " 层 · 隐藏 " + root.hiddenCount + " · 锁定 " + root.lockedCount
            color: root.mutedToken
            fontSize: 10
        }
    }

    NovaInput {
        id: layerSearch
        x: 8
        y: 54
        width: Math.max(120, root.width - 16)
        height: 36
        label: "筛选图层"
        placeholder: "中文 / 拼音 / 类型 / ID"
        modelValue: root.query
        a11yLabel: "图层树筛选"
        onEditingFinished: root.layerQueryChanged(String(layerSearch.modelValue))
    }

    // 分组模式切换
    Repeater {
        model: root.groupModes
        Hmi.HmiRect {
            id: groupChip
            required property var modelData
            required property int index
            x: 8 + index * 74
            y: 96
            width: 70
            height: 22
            fill: root.groupBy === groupChip.modelData.value ? root.focusToken : root.surfaceAltToken
            stroke: root.outlineToken
            borderWidth: 1
            radius: 3
            Hmi.HmiText {
                anchors.fill: parent
                text: groupChip.modelData.label
                color: root.textToken
                fontSize: 10
                align: "center"
            }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    root.layerGroupChanged(String(groupChip.modelData.value))
                    mouse.accepted = true
                }
            }
        }
    }

    // 撤销 / 重做（共用 CommandStack）
    Hmi.HmiRect {
        x: 158
        y: 96
        width: 44
        height: 22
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
                root.layersUndo()
                mouse.accepted = true
            }
        }
    }
    Hmi.HmiRect {
        x: 206
        y: 96
        width: 44
        height: 22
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
                root.layersRedo()
                mouse.accepted = true
            }
        }
    }

    // 即时诊断
    Hmi.HmiText {
        x: 10
        y: 120
        width: Math.max(60, root.width - 20)
        height: 12
        text: root.message
        color: root.negativeToken
        fontSize: 9
    }

    // ── 图层行：选中 / 重命名 / 显隐 / 锁定 / 重排 / 删除 ─────────────────
    Repeater {
        // 整数模型 + 绝对索引：窗口滑动只重算 delegate 绑定，不销毁/重建 QQuickItem。
        model: root.rowCount
        Hmi.HmiRect {
            id: layerRow
            required property int index
            readonly property int absoluteIndex: root.windowStart + index
            // 结果收缩 / delegate 销毁期绑定仍可能被求值，给出完整默认值避免越界 TypeError
            readonly property var node: layerRow.absoluteIndex < root.nodes.length
                ? root.nodes[layerRow.absoluteIndex]
                : ({ "elementId": "", "name": "", "kindLabel": "", "z": 0,
                     "bindings": 0, "accent": "outlineStrong", "visible": true,
                     "locked": false, "selected": false })
            readonly property bool isSelected: layerRow.node.selected
            readonly property color accent: root.accentColor(layerRow.node.accent)
            x: 8
            y: root.rowTop + layerRow.absoluteIndex * root.rowStride - root.scrollY
            width: Math.max(80, root.width - 16)
            height: root.rowStride - 4
            fill: layerRow.isSelected ? root.focusToken : root.surfaceAltToken
            stroke: layerRow.isSelected ? layerRow.accent : root.outlineToken
            borderWidth: layerRow.isSelected ? 2 : 1
            radius: 3
            opacity: layerRow.node.visible ? 1.0 : 0.55

            // 层级色条
            Hmi.HmiRect {
                x: 2
                y: 2
                width: 3
                height: parent.height - 4
                fill: layerRow.accent
                stroke: layerRow.accent
                borderWidth: 0
                z: 1
            }

            // 名称（NovaInput 内联重命名，编辑完成后重绑视图态）
            NovaInput {
                id: nameEditor
                x: 8
                y: 2
                width: Math.max(60, parent.width * 0.38)
                height: 20
                modelValue: layerRow.node.name
                a11yLabel: "图层名称"
                onEditingFinished: {
                    root.layerRenamed(String(layerRow.node.elementId),
                                      String(nameEditor.modelValue))
                    nameEditor.modelValue = Qt.binding(function() {
                        return layerRow.node.name
                    })
                }
            }

            Hmi.HmiText {
                x: 10
                y: 24
                width: Math.max(50, parent.width * 0.38)
                height: 14
                text: layerRow.node.kindLabel + " · z" + layerRow.node.z
                    + " · " + layerRow.node.bindings + " 绑定"
                color: root.mutedToken
                fontSize: 9
                z: 1
            }

            // 显隐开关
            Hmi.HmiRect {
                id: visBtn
                x: parent.width * 0.4
                y: 6
                width: 28
                height: 28
                fill: layerRow.node.visible ? root.positiveToken : root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 3
                z: 2
                Hmi.HmiText {
                    anchors.fill: parent
                    text: layerRow.node.visible ? "显" : "隐"
                    color: root.textToken
                    fontSize: 10
                    align: "center"
                }
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.layerVisibilityToggled(String(layerRow.node.elementId))
                        mouse.accepted = true
                    }
                }
            }

            // 锁定开关
            Hmi.HmiRect {
                id: lockBtn
                x: parent.width * 0.4 + 32
                y: 6
                width: 28
                height: 28
                fill: layerRow.node.locked ? root.warningToken : root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 3
                z: 2
                Hmi.HmiText {
                    anchors.fill: parent
                    text: layerRow.node.locked ? "锁" : "开"
                    color: root.textToken
                    fontSize: 10
                    align: "center"
                }
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.layerLockToggled(String(layerRow.node.elementId))
                        mouse.accepted = true
                    }
                }
            }

            // 上移 / 下移（Z 序）
            Hmi.HmiRect {
                x: parent.width * 0.4 + 64
                y: 6
                width: 26
                height: 28
                fill: root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 3
                z: 2
                Hmi.HmiText {
                    anchors.fill: parent
                    text: "↑"
                    color: root.infoToken
                    fontSize: 11
                    align: "center"
                }
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.layerReordered(String(layerRow.node.elementId), "forward")
                        mouse.accepted = true
                    }
                }
            }
            Hmi.HmiRect {
                x: parent.width * 0.4 + 94
                y: 6
                width: 26
                height: 28
                fill: root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 3
                z: 2
                Hmi.HmiText {
                    anchors.fill: parent
                    text: "↓"
                    color: root.infoToken
                    fontSize: 11
                    align: "center"
                }
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.layerReordered(String(layerRow.node.elementId), "backward")
                        mouse.accepted = true
                    }
                }
            }

            // 删除
            Hmi.HmiRect {
                x: parent.width - 28
                y: 6
                width: 22
                height: 28
                fill: root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 3
                z: 2
                Hmi.HmiText {
                    anchors.fill: parent
                    text: "×"
                    color: root.negativeToken
                    fontSize: 12
                    align: "center"
                }
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.layerDeleted(String(layerRow.node.elementId))
                        mouse.accepted = true
                    }
                }
            }

            // 行选中（MouseArea 置于底层，按钮 z 更高优先接收指针）
            MouseArea {
                anchors.fill: parent
                z: 0
                onPressed: function(mouse) {
                    root.layerSelected(String(layerRow.node.elementId),
                                       mouse.modifiers & Qt.ControlModifier ? true : false)
                    mouse.accepted = true
                }
            }
        }
    }

    // 滚动意图采集（置于行区底层，行内 MouseArea 未定义 onWheel 故不拦截滚轮）
    MouseArea {
        x: 0
        y: root.rowTop
        width: root.width
        height: Math.max(0, root.height - root.rowTop)
        z: -1
        onWheel: function(wheel) {
            root.layerScrolled(-wheel.angleDelta.y)
            wheel.accepted = true
        }
    }

    Hmi.HmiText {
        x: 12
        y: root.rowTop + 6
        width: Math.max(60, root.width - 24)
        height: 20
        visible: root.nodes.length === 0
        text: "当前画面无匹配图层"
        color: root.mutedToken
        fontSize: 11
    }

    // P5 窗口化诊断：实例化行数 / 全量行数（门禁可读取）
    Hmi.HmiText {
        x: 12
        y: root.height - 16
        width: Math.max(60, root.width - 24)
        height: 12
        text: "虚拟窗口 " + root.rowCount + "/" + root.total
        color: root.mutedToken
        fontSize: 9
    }
}
