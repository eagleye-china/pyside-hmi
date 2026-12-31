// src/pyside_hmi/qml/Nova/HMI/Studio/ProblemPanel.qml
// Nova HMI Studio · P3 博途级工程「问题 / 一致性检查」面板（L5）。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls.NovaInput + 自研 Nova.HMI.Symbols 图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——问题校验、母版链、类型差异、报警、工程包全部委托 core.engineering /
//         core.nhmpack 与 pyside-orbit EngineeringStore，QML 只以信号上报意图，
//         由 Python 桥接 @action 受控写入，不复制任何领域算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var engineering: null
    property real rowStride: 40
    property real rowTop: 268

    // ── 意图信号（EngineeringStore.attach_panel 桥接 @action）───────────
    signal problemQueryChanged(string text)
    signal problemRefreshRequested()
    signal typePreviewRequested(string typeId, var target)
    signal masterSyncRequested(string masterId)

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property var problems: root.engineering ? root.engineering.visible_problems : []
    readonly property string query: root.engineering ? root.engineering.query : ""
    readonly property string gate: root.engineering ? root.engineering.gate : "clean"
    readonly property int problemCount: root.engineering ? root.engineering.problem_count : 0
    readonly property int errorCount: root.engineering ? root.engineering.error_count : 0
    readonly property int warningCount: root.engineering ? root.engineering.warning_count : 0
    readonly property int locatedCount: root.engineering ? root.engineering.located_count : 0
    readonly property var masterChain: root.engineering ? root.engineering.master_chain : []
    readonly property int inheritedCount: root.engineering ? root.engineering.inherited_count : 0
    readonly property int cycleCount: root.engineering ? root.engineering.cycle_count : 0
    readonly property int diffCount: root.engineering ? root.engineering.diff_count : 0
    readonly property int alarmCount: root.engineering ? root.engineering.alarm_count : 0
    readonly property int variableCount: root.engineering ? root.engineering.variable_count : 0
    readonly property int connectionCount: root.engineering ? root.engineering.connection_count : 0
    readonly property int screenCount: root.engineering ? root.engineering.screen_count : 0
    readonly property string packSha: root.engineering ? root.engineering.pack_sha : ""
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

    function severityColor(sev) {
        if (sev === "error") return root.negativeToken
        if (sev === "warning") return root.warningToken
        return root.infoToken
    }

    function chainText() {
        return root.masterChain.length > 0 ? root.masterChain.join(" → ") : "无"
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
            x: 8
            y: 3
            width: parent.width - 16
            height: 18
            text: "问题 / 一致性检查 · " + (root.gate === "blocked" ? "阻断编译" :
                  root.gate === "warning" ? "有警告" : "工程可编译")
            color: root.gate === "blocked" ? root.negativeToken : root.textToken
            fontSize: 13
            bold: true
        }
        Hmi.HmiText {
            x: 8
            y: 22
            width: parent.width - 16
            height: 14
            text: "共 " + root.problemCount + " · 错误 " + root.errorCount +
                  " · 警告 " + root.warningCount + " · 可定位 " + root.locatedCount
            color: root.mutedToken
            fontSize: 10
        }
    }

    NovaInput {
        id: problemSearch
        x: 8
        y: 54
        width: Math.max(120, root.width - 90)
        height: 36
        label: "筛选问题"
        placeholder: "代码 / 消息 / 画面 / 元素"
        modelValue: root.query
        a11yLabel: "问题面板筛选"
        onEditingFinished: root.problemQueryChanged(String(problemSearch.modelValue))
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
            text: "重新检查"
            color: root.textToken
            fontSize: 10
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.problemRefreshRequested()
                mouse.accepted = true
            }
        }
    }

    // ── 工程语义摘要（母版 / 类型 / 报警 / 变量 / 包）─────────────────────
    Hmi.HmiRect {
        x: 8
        y: 98
        width: Math.max(80, root.width - 16)
        height: 160
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        Hmi.HmiText { x: 8; y: 6; width: parent.width - 16; height: 16
            text: "母版链 · " + root.chainText(); color: root.textToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 24; width: parent.width - 16; height: 16
            text: "继承元素 " + root.inheritedCount + " · 继承环 " + root.cycleCount
            color: root.mutedToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 42; width: parent.width - 16; height: 16
            text: "类型差异预览 " + root.diffCount + " · 活动报警 " + root.alarmCount
            color: root.mutedToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 60; width: parent.width - 16; height: 16
            text: "变量 " + root.variableCount + " · 连接 " + root.connectionCount +
                  " · 画面 " + root.screenCount
            color: root.mutedToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 78; width: parent.width - 16; height: 16
            text: "工程包指纹 " + (root.packSha === "" ? "未导出" : root.packSha.slice(0, 12))
            color: root.mutedToken; fontSize: 10 }
        Hmi.HmiText { x: 8; y: 100; width: parent.width - 16; height: 16
            text: root.message; color: root.warningToken; fontSize: 10 }
        Hmi.HmiRect {
            x: 8; y: 124; width: 90; height: 24
            fill: root.infoToken; stroke: root.outlineToken; borderWidth: 1; radius: 3
            Hmi.HmiText { anchors.fill: parent; text: "同步母版"
                color: root.textToken; fontSize: 10; align: "center" }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    if (root.masterChain.length > 1)
                        root.masterSyncRequested(String(root.masterChain[1]))
                    mouse.accepted = true
                }
            }
        }
        Hmi.HmiRect {
            x: 106; y: 124; width: 110; height: 24
            fill: root.positiveToken; stroke: root.outlineToken; borderWidth: 1; radius: 3
            Hmi.HmiText { anchors.fill: parent; text: "类型差异预览"
                color: root.textToken; fontSize: 10; align: "center" }
            MouseArea {
                anchors.fill: parent
                onPressed: function(mouse) {
                    root.typePreviewRequested("basic.hmi_text", {})
                    mouse.accepted = true
                }
            }
        }
    }

    // ── 问题列表（@computed visible_problems 单向绑定）────────────────────
    Repeater {
        model: root.problems
        Hmi.HmiRect {
            id: problemRow
            required property var modelData
            required property int index
            x: 8
            y: root.rowTop + index * root.rowStride
            width: Math.max(80, root.width - 16)
            height: root.rowStride - 4
            fill: root.surfaceAltToken
            stroke: root.severityColor(String(problemRow.modelData.severity))
            borderWidth: 1
            radius: 3
            Hmi.HmiText {
                x: 8; y: 3; width: parent.width - 16; height: 15
                text: "[" + problemRow.modelData.severity + "] " +
                      problemRow.modelData.code
                color: root.severityColor(String(problemRow.modelData.severity))
                fontSize: 10; bold: true
            }
            Hmi.HmiText {
                x: 8; y: 19; width: parent.width - 16; height: 14
                text: problemRow.modelData.message
                color: root.textToken; fontSize: 9
            }
        }
    }

    Hmi.HmiText {
        x: 12
        y: root.rowTop + 6
        width: Math.max(60, root.width - 24)
        height: 20
        visible: root.problems.length === 0
        text: "无匹配问题 · 一致性检查通过"
        color: root.mutedToken
        fontSize: 11
    }
}
