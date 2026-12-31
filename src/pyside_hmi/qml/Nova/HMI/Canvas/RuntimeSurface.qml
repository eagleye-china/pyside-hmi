// src/pyside_hmi/qml/Nova/HMI/Canvas/RuntimeSurface.qml
// Nova HMI Canvas · StateRule 运行视图（L4）：消费 hmiTags / hmiRuntime 视图态。
// Dogfooding 双向闭环：
//   正向——100% 复用自研 Nova.HMI.Symbols 图元与 NovaTheme / HmiSafetyPalette 令牌，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex，元素与属性均由 JSON 配置驱动；
//   反向——求值、优先级合并、死区、质量码全部委托 core.state_rules / core.tags
//         与 pyside-orbit RuntimeViewStore，QML 只做单向绑定呈现，不复制算法。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    // ── 视图态（由 hmiTags: TagRuntimeStore / hmiRuntime: RuntimeViewStore 单向绑定）──
    property var tags: null
    property var view: null
    // P5 可选裁剪视图态：未绑定 hmiVirtualization 时退化为全量 elementIds（存量兼容）
    property var virtualization: null

    // ── Nova 令牌（安全色恒定语义由 HmiSafetyPalette 独立仲裁）────────────
    readonly property color surfaceToken: NovaTheme.surface
    readonly property color surfaceAltToken: NovaTheme.surfaceAlt
    readonly property color outlineToken: NovaTheme.outline
    readonly property color textToken: NovaTheme.textColor
    readonly property color mutedToken: NovaTheme.textMuted
    readonly property color focusToken: NovaTheme.focusRing
    readonly property color alarmToken: NovaTheme.negative
    readonly property color warningToken: NovaTheme.warning

    readonly property var tagValues: root.tags ? root.tags.values : ({})
    readonly property var tagQualities: root.tags ? root.tags.qualities : ({})
    readonly property var resolved: root.view ? root.view.resolved : ({})
    readonly property var elementIds: root.view ? root.view.element_ids : []
    readonly property var visibleElementIds: root.virtualization !== null
        ? root.virtualization.visible_ids : root.elementIds
    readonly property var visibleIndices: root.virtualization !== null
        ? root.virtualization.visible_indices : []
    readonly property var activeAlarms: root.view ? root.view.active_alarms : []
    readonly property string qualitySummary: root.tags ? root.tags.quality_summary : "good"
    readonly property string statusText: "帧 " + (root.tags ? root.tags.frame : 0)
        + " · 质量 " + root.qualitySummary
        + " · 报警 " + root.activeAlarms.length
        + " · 电压 " + root.tagValue("voltage")
    readonly property color statusTextColor: root.qualitySummary === "good"
        ? root.textToken : root.alarmToken

    function tagValue(name) {
        var d = root.tagValues
        return d[name] !== undefined ? d[name] : 0
    }

    function elementProp(id, key) {
        var d = root.resolved[id]
        return (d !== undefined && d[key] !== undefined) ? d[key] : ""
    }

    function stateColor(slot) {
        return Hmi.HmiSafetyPalette.stateColor(slot)
    }

    function labelFor(id) {
        var t = root.elementProp(id, "text")
        if (t !== "" && t !== undefined) return t
        var s = root.elementProp(id, "statusText")
        if (s !== "" && s !== undefined) return s
        return String(id)
    }

    // ── 画布底板（自研图元，无裸控件）───────────────────────────────────
    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.surfaceToken
        stroke: root.outlineToken
        borderWidth: 1
    }

    // 运行态数值条：直接单向绑定 TagRuntimeStore.values / qualities
    Hmi.HmiRect {
        x: 12
        y: 10
        width: Math.max(120, root.width - 24)
        height: 34
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1

        Hmi.HmiText {
            x: 10
            y: 6
            width: Math.max(100, parent.width - 20)
            height: 22
            text: root.statusText
            color: root.statusTextColor
            fontSize: 13
            bold: true
        }
    }

    // ── 配置驱动元素层：模型来自 view.element_ids，属性来自 view.resolved ──
    // 业务语义 0 行 QML：显示文本、状态槽、安全色全部来自 JSON 配置与规则求值结果。
    Repeater {
        model: root.visibleElementIds
        Item {
            id: cell
            required property var modelData
            required property int index
            // 裁剪后仍按全量序列的绝对索引排布示意网格，避免可见子集压缩导致位置漂移
            readonly property int absoluteIdx: root.visibleIndices.length > index
                ? root.visibleIndices[index] : -1
            readonly property int absoluteIndex: cell.absoluteIdx >= 0 ? cell.absoluteIdx : index
            x: 20 + (cell.absoluteIndex % 4) * 220
            y: 60 + Math.floor(cell.absoluteIndex / 4) * 84
            width: 200
            height: 72

            readonly property string slot: String(root.elementProp(cell.modelData, "stateSlot") === ""
                ? "normal" : root.elementProp(cell.modelData, "stateSlot"))
            readonly property string caption: String(root.labelFor(cell.modelData))
            readonly property color edge: root.stateColor(cell.slot)

            Hmi.HmiRect {
                anchors.fill: parent
                fill: root.surfaceAltToken
                stroke: cell.edge
                borderWidth: 1.5
                radius: 4
                stateSlot: cell.slot
            }

            Hmi.HmiText {
                x: 8
                y: 6
                width: parent.width - 16
                height: 20
                text: cell.caption
                color: root.textToken
                fontSize: 12
                bold: true
            }

            Hmi.HmiText {
                x: 8
                y: 32
                width: parent.width - 16
                height: 18
                text: cell.modelData + " · " + cell.slot
                color: root.mutedToken
                fontSize: 10
            }

            Hmi.HmiText {
                x: 8
                y: 50
                width: parent.width - 16
                height: 18
                text: "v=" + root.tagValue("voltage") + "  T=" + root.tagValue("temperature")
                color: root.focusToken
                fontSize: 10
            }
        }
    }
}
