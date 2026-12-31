// src/pyside_hmi/qml/Nova/HMI/Studio/CommandPalette.qml
// Nova HMI Studio · Ctrl+K 命令面板（L5）：检索全部菜单/工具条动作并触发。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls.NovaInput + 自研 Nova.HMI.Symbols 图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——results/recent/context/enabled 全由 pyside-orbit ShortcutStore 单向派生，
//         QML 只以信号上报检索词与选中动作，不复制检索/上下文判定算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var shortcuts: null
    property real rowStride: 42
    property int maxRows: 12

    // ── 意图信号（ShortcutStore.attach_handler 桥接 @action 受控写）──────
    signal paletteQueryChanged(string text)
    signal actionTriggered(string actionId)
    signal paletteClosed()

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property bool open: root.shortcuts ? root.shortcuts.palette_open : false
    readonly property var results: root.shortcuts ? root.shortcuts.results : []
    readonly property var recent: root.shortcuts ? root.shortcuts.recent : []
    readonly property string query: root.shortcuts ? root.shortcuts.query : ""
    readonly property string activeChord: root.shortcuts ? root.shortcuts.active_chord : ""
    readonly property string message: root.shortcuts ? root.shortcuts.message : ""
    readonly property int resultCount: root.shortcuts ? root.shortcuts.result_count : 0

    // ── Nova 令牌 ───────────────────────────────────────────────────────
    readonly property color surfaceToken: NovaTheme.surface
    readonly property color surfaceAltToken: NovaTheme.surfaceAlt
    readonly property color outlineToken: NovaTheme.outline
    readonly property color textToken: NovaTheme.textColor
    readonly property color mutedToken: NovaTheme.textMuted
    readonly property color focusToken: NovaTheme.focusRing
    readonly property color negativeToken: NovaTheme.negative
    readonly property color positiveToken: NovaTheme.positive
    readonly property color infoToken: NovaTheme.info

    visible: root.open

    function trigger(actionId) { root.actionTriggered(String(actionId)) }

    // ── 面板底板与标题（自研图元）───────────────────────────────────────
    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.surfaceToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 6
    }

    Hmi.HmiRect {
        x: 8
        y: 8
        width: Math.max(160, root.width - 16)
        height: 30
        fill: root.surfaceAltToken
        stroke: root.focusToken
        borderWidth: 1
        radius: 4
        Hmi.HmiText {
            x: 10
            y: 6
            width: parent.width - 20
            height: 18
            text: "命令面板 · Ctrl+K"
            color: root.textToken
            fontSize: 13
            bold: true
        }
        Hmi.HmiText {
            x: parent.width - 108
            y: 8
            width: 98
            height: 14
            text: root.resultCount + " 个动作"
            color: root.mutedToken
            fontSize: 10
            align: "right"
        }
    }

    NovaInput {
        id: queryBox
        x: 8
        y: 46
        width: Math.max(160, root.width - 16)
        height: 40
        label: "搜索命令"
        placeholder: "中文 / 拼音首字母 / 英文 / 快捷键"
        modelValue: root.query
        a11yLabel: "命令面板检索"
        onEditingFinished: root.paletteQueryChanged(String(queryBox.modelValue))
    }

    // ── 结果列表：分类 / 标题 / 快捷键徽标 / 可用态 ─────────────────────
    Repeater {
        model: Math.min(root.maxRows, root.results.length)
        Hmi.HmiRect {
            id: row
            required property int index
            // 结果收缩、delegate 销毁期间绑定仍会被求值，给出完整默认值避免越界 TypeError
            readonly property var entry: index < root.results.length ? root.results[index] : ({
                "id": "", "title": "", "category": "", "shortcut": "", "gesture": "",
                "description": "", "whenLabel": "", "target": "",
                "enabled": false, "favorite": false
            })
            x: 8
            y: 94 + index * root.rowStride
            width: Math.max(160, root.width - 16)
            height: root.rowStride - 4
            fill: row.entry.enabled ? root.surfaceAltToken : root.surfaceToken
            stroke: row.entry.favorite ? root.focusToken : root.outlineToken
            borderWidth: 1
            radius: 3

            Hmi.HmiText {
                x: 10
                y: 4
                width: parent.width - 130
                height: 17
                text: row.entry.title
                color: row.entry.enabled ? root.textToken : root.mutedToken
                fontSize: 12
                bold: row.entry.favorite
            }
            Hmi.HmiText {
                x: 10
                y: 21
                width: parent.width - 20
                height: 13
                text: row.entry.category + " · "
                      + (row.entry.enabled ? row.entry.description || row.entry.target
                                          : row.entry.whenLabel || "当前不可用")
                color: root.mutedToken
                fontSize: 9
            }
            Hmi.HmiRect {
                x: parent.width - 112
                y: 7
                width: 104
                height: 22
                fill: root.surfaceToken
                stroke: row.entry.enabled ? root.infoToken : root.outlineToken
                borderWidth: 1
                radius: 3
                Hmi.HmiText {
                    anchors.fill: parent
                    text: row.entry.shortcut || row.entry.gesture || "命令面板"
                    color: row.entry.enabled ? root.textToken : root.mutedToken
                    fontSize: 9
                    align: "center"
                }
            }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    if (row.entry.enabled)
                        root.actionTriggered(String(row.entry.id))
                    mouse.accepted = true
                }
            }
        }
    }

    Hmi.HmiText {
        x: 12
        y: 94 + root.maxRows * root.rowStride
        width: root.width - 24
        height: 18
        visible: root.results.length === 0
        text: "无匹配命令 · 试试拼音首字母，如 cx(撤销) / mlmb(命令面板)"
        color: root.mutedToken
        fontSize: 10
    }

    // ── 底部状态：待续序列 / 最近使用 / 诊断回执 ────────────────────────
    Hmi.HmiRect {
        x: 8
        y: root.height - 40
        width: Math.max(160, root.width - 16)
        height: 32
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            x: 10
            y: 4
            width: parent.width - 90
            height: 14
            text: root.activeChord !== "" ? "序列 " + root.activeChord
                                          : (root.message || "↑↓ 检索 · Enter 执行 · Esc 关闭")
            color: root.message ? root.positiveToken : root.mutedToken
            fontSize: 10
        }
        Hmi.HmiText {
            x: 10
            y: 17
            width: parent.width - 20
            height: 12
            text: "最近: " + (root.recent.length > 0 ? root.recent.slice(0, 3).join(" / ") : "无")
            color: root.mutedToken
            fontSize: 9
        }
        Hmi.HmiText {
            x: parent.width - 76
            y: 8
            width: 68
            height: 16
            text: "关闭 Esc"
            color: root.infoToken
            fontSize: 10
            align: "right"
        }
        MouseArea {
            x: parent.width - 82
            y: 0
            width: 82
            height: 32
            onPressed: function(mouse) {
                root.paletteClosed()
                mouse.accepted = true
            }
        }
    }
}
