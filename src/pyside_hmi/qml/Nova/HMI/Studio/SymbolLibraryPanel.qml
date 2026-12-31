// src/pyside_hmi/qml/Nova/HMI/Studio/SymbolLibraryPanel.qml
// Nova HMI Studio · 图元库面板（L5）：搜索 / 分类 / 层级 / 收藏 / 最近使用 / 拖拽发起。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls.NovaInput + 自研 Nova.HMI.Symbols 图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——目录、检索、落点规划全部委托 core.library 与 pyside-orbit LibraryStore，
//         QML 只以信号上报意图，由 Python 桥接 @action 受控写入，不复制任何算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var library: null
    property var dropTarget: null
    property real cellWidth: 108
    property real cellHeight: 78
    property int columns: Math.max(1, Math.floor(root.width / root.cellWidth))

    // ── 意图信号（LibraryStore.attach_panel 桥接 @action 受控写）──────────
    signal searchChanged(string text)
    signal categorySelected(string category)
    signal kindSelected(string kind)
    signal favoriteToggled(string typeId)
    signal dragStarted(string typeId)
    signal dragMoved(real x, real y)
    signal dragDropped(real x, real y)
    signal dragCancelled()
    signal itemActivated(string typeId)

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property var items: root.library ? root.library.items : []
    readonly property var categories: root.library ? root.library.categories : []
    readonly property var favorites: root.library ? root.library.favorites : []
    readonly property string query: root.library ? root.library.query : ""
    readonly property string category: root.library ? root.library.category : ""
    readonly property string kind: root.library ? root.library.kind : ""
    readonly property string dragType: root.library ? root.library.drag_type_id : ""
    readonly property bool dragging: root.library !== null && root.library.dragging
    readonly property real cardTop: 116

    // ── Nova 令牌 ───────────────────────────────────────────────────────
    readonly property color surfaceToken: NovaTheme.surface
    readonly property color surfaceAltToken: NovaTheme.surfaceAlt
    readonly property color outlineToken: NovaTheme.outline
    readonly property color textToken: NovaTheme.textColor
    readonly property color mutedToken: NovaTheme.textMuted
    readonly property color focusToken: NovaTheme.focusRing
    readonly property color warningToken: NovaTheme.warning
    readonly property color negativeToken: NovaTheme.negative
    readonly property color positiveToken: NovaTheme.positive

    readonly property var kindChoices: ["", "Primitive", "Industrial",
                                        "Composite", "__favorites__", "__recent__"]
    readonly property var categoryChoices: [""].concat(root.categories)

    function kindLabel(key) {
        if (key === "Primitive") return "基础"
        if (key === "Industrial") return "工业"
        if (key === "Composite") return "复合"
        if (key === "__favorites__") return "收藏"
        if (key === "__recent__") return "最近"
        return "全部"
    }

    function toDropXY(item, x, y) {
        if (root.dropTarget !== null && root.dropTarget !== undefined) {
            const p = item.mapToItem(root.dropTarget, x, y)
            return Qt.point(p.x, p.y)
        }
        return Qt.point(x, y)
    }

    // ── 面板底板（自研图元）─────────────────────────────────────────────
    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.surfaceToken
        stroke: root.outlineToken
        borderWidth: 1
    }

    NovaInput {
        id: searchBox
        x: 8
        y: 8
        width: Math.max(120, root.width - 16)
        height: 40
        label: "搜索图元"
        placeholder: "中文 / 拼音 / 英文 / 标签"
        modelValue: root.query
        a11yLabel: "图元库搜索"
        onEditingFinished: root.searchChanged(String(searchBox.modelValue))
    }

    // 层级 / 收藏 / 最近使用筛选
    Repeater {
        model: root.kindChoices
        Hmi.HmiRect {
            id: kindChip
            required property var modelData
            required property int index
            readonly property real chipW: Math.max(40, root.width / root.kindChoices.length - 4)
            x: 8 + index * (chipW + 4) - 4
            y: 56
            width: chipW
            height: 24
            fill: root.kind === modelData ? root.focusToken : root.surfaceAltToken
            stroke: root.outlineToken
            borderWidth: 1
            radius: 3
            Hmi.HmiText {
                anchors.fill: parent
                text: root.kindLabel(kindChip.modelData)
                color: root.textToken
                fontSize: 11
                align: "center"
            }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    root.kindSelected(String(kindChip.modelData))
                    mouse.accepted = true
                }
            }
        }
    }

    // 分类筛选
    Repeater {
        model: root.categoryChoices
        Hmi.HmiRect {
            id: categoryChip
            required property var modelData
            required property int index
            readonly property real chipW: Math.max(48, root.width / root.categoryChoices.length - 4)
            x: 8 + index * (chipW + 4) - 4
            y: 86
            width: chipW
            height: 22
            fill: root.category === modelData ? root.focusToken : root.surfaceAltToken
            stroke: root.outlineToken
            borderWidth: 1
            radius: 3
            Hmi.HmiText {
                anchors.fill: parent
                text: categoryChip.modelData === "" ? "全部分类" : categoryChip.modelData
                color: root.textToken
                fontSize: 10
                align: "center"
            }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    root.categorySelected(String(categoryChip.modelData))
                    mouse.accepted = true
                }
            }
        }
    }

    // ── 图元卡片网格：拖拽发起 / 双击放置 / 收藏切换 ─────────────────────
    Repeater {
        model: root.items
        Hmi.HmiRect {
            id: card
            required property var modelData
            required property int index
            x: 8 + (index % root.columns) * root.cellWidth
            y: root.cardTop + Math.floor(index / root.columns) * root.cellHeight
            width: root.cellWidth - 8
            height: root.cellHeight - 8
            fill: root.surfaceAltToken
            stroke: root.dragType === modelData.id ? root.focusToken : root.outlineToken
            borderWidth: root.dragType === modelData.id ? 2 : 1
            radius: 4
            z: 1

            // 缩略示意：100% 自研图元，不引入裸 Rectangle
            Hmi.HmiRect {
                x: 10
                y: 7
                width: parent.width - 20
                height: 26
                fill: "transparent"
                stroke: root.focusToken
                borderWidth: 1
                radius: 2
                z: 1
            }

            Hmi.HmiText {
                x: 6
                y: 36
                width: parent.width - 12
                height: 17
                text: card.modelData.displayName
                color: root.textToken
                fontSize: 11
                bold: true
                z: 1
            }

            Hmi.HmiText {
                x: 6
                y: 53
                width: parent.width - 12
                height: 14
                text: card.modelData.kindLabel + " · " + card.modelData.w + "×" + card.modelData.h
                color: root.mutedToken
                fontSize: 9
                z: 1
            }

            // 收藏开关（z 高于拖拽层，优先接收指针）
            Hmi.HmiRect {
                x: parent.width - 17
                y: 4
                width: 13
                height: 13
                fill: card.modelData.favorite ? root.warningToken : root.surfaceToken
                stroke: root.outlineToken
                borderWidth: 1
                radius: 2
                z: 3
                MouseArea {
                    anchors.fill: parent
                    onPressed: function(mouse) {
                        root.favoriteToggled(String(card.modelData.id))
                        mouse.accepted = true
                    }
                }
            }

            MouseArea {
                id: cardArea
                anchors.fill: parent
                z: 2
                onPressed: function(mouse) {
                    root.dragStarted(String(card.modelData.id))
                    mouse.accepted = true
                }
                onPositionChanged: function(mouse) {
                    if (root.dragging) {
                        const p = root.toDropXY(cardArea, mouse.x, mouse.y)
                        root.dragMoved(p.x, p.y)
                    }
                }
                onReleased: function(mouse) {
                    if (root.dragging) {
                        const p = root.toDropXY(cardArea, mouse.x, mouse.y)
                        root.dragDropped(p.x, p.y)
                    }
                }
                onCanceled: root.dragCancelled()
                onDoubleClicked: function(mouse) {
                    root.itemActivated(String(card.modelData.id))
                }
            }
        }
    }

    // 空结果与拖拽提示
    Hmi.HmiText {
        x: 10
        y: root.cardTop + 4
        width: root.width - 20
        height: 20
        visible: root.items.length === 0
        text: "无匹配图元 · 试试拼音首字母或分类筛选"
        color: root.mutedToken
        fontSize: 11
    }
}
