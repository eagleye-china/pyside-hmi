// src/pyside_hmi/qml/Nova/HMI/Studio/MacroConsole.qml
// Nova HMI Studio · P3「受限宏」控制台（L5）。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls.NovaInput + 自研 Nova.HMI.Symbols 图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——宏的编译、步数预算、派生动作与权限守卫全部委托 core/macro.py 与
//         core/engineering.py，经 pyside-orbit EngineeringStore 的 @action 受控
//         写入；QML 只以意图信号上报，不复制任何解释器或校验算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var engineering: null
    property real rowStride: 26
    property real rowTop: 296

    // ── 意图信号（EngineeringStore.attach_macro_console 桥接 @action）────
    signal macroSourceChanged(string text)
    signal macroRunRequested()
    signal popupRequested(string target)

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property string macroName: root.engineering ? root.engineering.macro_name : ""
    readonly property string source: root.engineering ? root.engineering.macro_source : ""
    readonly property int statementCount: root.engineering ? root.engineering.macro_statements : 0
    readonly property int expressionCount: root.engineering ? root.engineering.macro_expressions : 0
    readonly property int depth: root.engineering ? root.engineering.macro_depth : 0
    readonly property int steps: root.engineering ? root.engineering.macro_steps : 0
    readonly property int branches: root.engineering ? root.engineering.macro_branches : 0
    readonly property int actionCount: root.engineering ? root.engineering.macro_action_count : 0
    readonly property var actions: root.engineering ? root.engineering.macro_actions : []
    readonly property var errors: root.engineering ? root.engineering.macro_errors : []
    readonly property string gate: root.engineering ? root.engineering.macro_gate : "clean"
    readonly property string limits: root.engineering ? root.engineering.macro_diag_text : ""
    readonly property string message: root.engineering ? root.engineering.message : ""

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

    function fireSource(t) { root.macroSourceChanged(String(t)) }
    function fireRun() { root.macroRunRequested() }
    function firePopup(t) { root.popupRequested(String(t)) }
    function actionLabel(entry) {
        return "[" + String(entry.kind) + "] " +
               (String(entry.target) !== "" ? String(entry.target) : String(entry.tag))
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
        stroke: root.gate === "blocked" ? root.negativeToken : root.outlineToken
        borderWidth: 1
        Hmi.HmiText {
            x: 8; y: 3; width: parent.width - 16; height: 18
            text: "受限宏控制台 · " + (root.gate === "blocked" ? "阻断" : "可编译") +
                  (root.macroName === "" ? "" : " · " + root.macroName)
            color: root.gate === "blocked" ? root.negativeToken : root.textToken
            fontSize: 13; bold: true
        }
        Hmi.HmiText {
            x: 8; y: 22; width: parent.width - 16; height: 14
            text: "语句 " + root.statementCount + " · 表达式 " + root.expressionCount +
                  " · 深度 " + root.depth + " · 步数 " + root.steps +
                  " · 分支 " + root.branches + " · 派生 " + root.actionCount
            color: root.mutedToken; fontSize: 10
        }
    }

    NovaInput {
        id: macroInput
        x: 8
        y: 54
        width: Math.max(120, root.width - 90)
        height: 36
        label: "受限宏 AST"
        placeholder: "JSON 语句数组"
        modelValue: root.source
        a11yLabel: "受限宏脚本输入"
        onEditingFinished: root.macroSourceChanged(String(macroInput.modelValue))
    }

    Hmi.HmiRect {
        x: Math.max(120, root.width - 74)
        y: 54
        width: 66
        height: 36
        fill: root.focusToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "运行"
            color: root.textToken; fontSize: 10; align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.macroRunRequested()
                mouse.accepted = true
            }
        }
    }

    // ── 解释器诊断摘要 ──────────────────────────────────────────────────
    Hmi.HmiRect {
        x: 8
        y: 98
        width: Math.max(80, root.width - 16)
        height: 190
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        Hmi.HmiText { x: 8; y: 6; width: parent.width - 16; height: 16
            text: "白名单语句 · let / if / setTag / navigate / popup / noop"
            color: root.textToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 24; width: parent.width - 16; height: 16
            text: "表达式委托白名单 AST · 禁 eval / exec / 任意调用"
            color: root.mutedToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 42; width: parent.width - 16; height: 16
            text: "派生动作回到动作管线 · writeRole / 二次确认不可绕过"
            color: root.mutedToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 60; width: parent.width - 16; height: 16
            text: "预算：" + root.limits
            color: root.mutedToken; fontSize: 9 }
        Hmi.HmiText { x: 8; y: 82; width: parent.width - 16; height: 16
            text: root.message
            color: root.infoToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 102; width: parent.width - 16; height: 16
            text: "错误 " + root.errors.length + " 条 · " +
                  (root.errors.length > 0 ? String(root.errors[0]) : "无")
            color: root.gate === "blocked" ? root.negativeToken : root.mutedToken
            fontSize: 10 }
        Hmi.HmiRect {
            x: 8; y: 128; width: 110; height: 24
            fill: root.positiveToken; stroke: root.outlineToken; borderWidth: 1; radius: 3
            Hmi.HmiText { anchors.fill: parent; text: "打开报警弹窗"
                color: root.textToken; fontSize: 10; align: "center" }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    root.popupRequested("popup_alarm")
                    mouse.accepted = true
                }
            }
        }
        Hmi.HmiRect {
            x: 126; y: 128; width: 110; height: 24
            fill: root.infoToken; stroke: root.outlineToken; borderWidth: 1; radius: 3
            Hmi.HmiText { anchors.fill: parent; text: "重新运行"
                color: root.textToken; fontSize: 10; align: "center" }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    root.macroRunRequested()
                    mouse.accepted = true
                }
            }
        }
        Hmi.HmiText { x: 8; y: 162; width: parent.width - 16; height: 20
            text: "派生动作（下列各行由解释器产出，非 QML 逻辑）"
            color: root.mutedToken; fontSize: 9 }
    }

    // ── 派生动作列表（@action 受控写回的 macro_actions）──────────────────
    Repeater {
        model: root.actions
        Hmi.HmiRect {
            id: actionRow
            required property var modelData
            required property int index
            x: 8
            y: root.rowTop + index * root.rowStride
            width: Math.max(80, root.width - 16)
            height: root.rowStride - 4
            fill: root.surfaceAltToken
            stroke: root.focusToken
            borderWidth: 1
            radius: 3
            Hmi.HmiText {
                x: 8; y: 3; width: parent.width - 16; height: 18
                text: root.actionLabel(actionRow.modelData)
                color: root.textToken; fontSize: 10
            }
        }
    }

    Hmi.HmiText {
        x: 12
        y: root.rowTop + 6
        width: Math.max(60, root.width - 24)
        height: 20
        visible: root.actions.length === 0
        text: "无派生动作 · 尚未运行受限宏"
        color: root.mutedToken
        fontSize: 11
    }
}
