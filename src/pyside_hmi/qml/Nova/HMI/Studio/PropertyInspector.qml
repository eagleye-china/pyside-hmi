// src/pyside_hmi/qml/Nova/HMI/Studio/PropertyInspector.qml
// Nova HMI Studio · 博途式属性检查器（L5）：六分组 / 字段编辑 / 绑定槽 / 即时诊断。
// Dogfooding 双向闭环：
//   正向——NovaTheme 令牌 + Nova.Controls（NovaInput / NovaSelect）+ 自研图元，
//         零裸 Rectangle/Text/Layouts、零硬编码 hex；
//   反向——字段派生、类型校验、令牌约束委托 core.inspector 与
//         pyside-orbit InspectorStore，QML 只以信号上报意图，不复制属性语义。
pragma ComponentBehavior: Bound
import QtQuick
import Nova.Services
import Nova.Controls
import Nova.HMI.Symbols 1.0 as Hmi

Item {
    id: root

    property var inspector: null
    property real fieldStride: 52

    // ── 意图信号（InspectorStore.attach_panel 桥接 @action 受控写）────────
    signal fieldEdited(string name, var value)
    signal bindingChanged(string prop, string varId)
    signal inspectorUndo()
    signal inspectorRedo()

    // ── 视图态单向绑定 ──────────────────────────────────────────────────
    readonly property var groups: root.inspector ? root.inspector.groups : []
    readonly property var fieldList: root.inspector ? root.inspector.field_list : []
    readonly property var values: root.inspector ? root.inspector.values : ({})
    readonly property var bindings: root.inspector ? root.inspector.bindings : ({})
    readonly property var variables: root.inspector ? root.inspector.variables : []
    readonly property string title: root.inspector ? root.inspector.title : "未选中图元"
    readonly property string elementId: root.inspector ? root.inspector.element_id : ""
    readonly property string message: root.inspector ? root.inspector.message : ""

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

    function displayValue(field) {
        if (field.value === undefined || field.value === null) return ""
        if (typeof field.value === "boolean") return field.value ? "开" : "关"
        return String(field.value)
    }

    function coerceValue(field, raw) {
        if (field.type === "number" || field.type === "int") return Number(raw)
        if (field.type === "bool") return Boolean(raw)
        return String(raw)
    }

    function enumOptions(choices) {
        return choices.map(function(c) { return {label: c, value: c} })
    }

    function bindingOptions() {
        return [{label: "（无绑定）", value: ""}].concat(
            root.variables.map(function(v) { return {label: v, value: v} }))
    }

    function propOf(field) {
        return field.name.indexOf("props.") === 0 ? field.name.substring(6) : field.name
    }

    // ── 底板（自研图元）─────────────────────────────────────────────────
    Hmi.HmiRect {
        anchors.fill: parent
        fill: root.surfaceToken
        stroke: root.outlineToken
        borderWidth: 1
    }

    // 标题栏：选中即联动
    Hmi.HmiRect {
        x: 8
        y: 8
        width: Math.max(80, root.width - 16)
        height: 38
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        Hmi.HmiText {
            x: 8
            y: 4
            width: parent.width - 16
            height: 18
            text: root.title
            color: root.textToken
            fontSize: 13
            bold: true
        }
        Hmi.HmiText {
            x: 8
            y: 22
            width: parent.width - 16
            height: 14
            text: root.elementId === "" ? "选中画布图元以编辑" : root.elementId
            color: root.mutedToken
            fontSize: 10
        }
    }

    // 撤销 / 重做（共用 CommandStack）
    Hmi.HmiRect {
        x: 8
        y: 52
        width: 68
        height: 24
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "撤销"
            color: root.infoToken
            fontSize: 11
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.inspectorUndo()
                mouse.accepted = true
            }
        }
    }

    Hmi.HmiRect {
        x: 82
        y: 52
        width: 68
        height: 24
        fill: root.surfaceAltToken
        stroke: root.outlineToken
        borderWidth: 1
        radius: 3
        Hmi.HmiText {
            anchors.fill: parent
            text: "重做"
            color: root.infoToken
            fontSize: 11
            align: "center"
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(mouse) {
                root.inspectorRedo()
                mouse.accepted = true
            }
        }
    }

    // 即时语法/类型诊断
    Hmi.HmiText {
        x: 10
        y: 80
        width: root.width - 20
        height: 18
        text: root.message
        color: root.negativeToken
        fontSize: 10
    }

    // ── 六分组 + 字段行（Column 为 QtQuick 定位器，非 Layouts）───────────
    Column {
        x: 8
        y: 104
        width: Math.max(80, root.width - 16)
        spacing: 6

        Repeater {
            model: root.groups
            Item {
                id: groupItem
                required property var modelData
                required property int index
                width: parent.width
                height: 26 + groupItem.modelData.fields.length * root.fieldStride

                Hmi.HmiRect {
                    anchors.fill: parent
                    fill: root.surfaceAltToken
                    stroke: root.outlineToken
                    borderWidth: 1
                    radius: 3
                }

                Hmi.HmiText {
                    x: 8
                    y: 4
                    width: parent.width - 16
                    height: 20
                    text: groupItem.modelData.name + " · " + groupItem.modelData.fields.length
                    color: root.focusToken
                    fontSize: 11
                    bold: true
                }

                Repeater {
                    model: groupItem.modelData.fields
                    Item {
                        id: fieldItem
                        required property var modelData
                        required property int index
                        x: 6
                        y: 26 + index * root.fieldStride
                        width: parent.width - 12
                        height: root.fieldStride - 2

                        Hmi.HmiText {
                            x: 4
                            y: 2
                            width: parent.width * 0.4 - 6
                            height: 24
                            text: fieldItem.modelData.label + (fieldItem.modelData.unit !== ""
                                ? " (" + fieldItem.modelData.unit + ")" : "")
                            color: root.textToken
                            fontSize: 10
                        }

                        // 只读字段
                        Hmi.HmiText {
                            x: parent.width * 0.4
                            y: 2
                            width: parent.width * 0.6 - 4
                            height: 24
                            visible: fieldItem.modelData.readonly
                            text: root.displayValue(fieldItem.modelData)
                            color: root.mutedToken
                            fontSize: 10
                        }

                        // 布尔开关（自研图元）
                        Hmi.HmiRect {
                            id: boolEditor
                            x: parent.width * 0.4
                            y: 4
                            width: parent.width * 0.6 - 4
                            height: 20
                            visible: !fieldItem.modelData.readonly && fieldItem.modelData.type === "bool"
                            fill: fieldItem.modelData.value ? root.positiveToken : root.surfaceToken
                            stroke: root.outlineToken
                            borderWidth: 1
                            radius: 2
                            Hmi.HmiText {
                                anchors.fill: parent
                                text: fieldItem.modelData.value ? "开" : "关"
                                color: root.textToken
                                fontSize: 10
                                align: "center"
                            }
                            MouseArea {
                                anchors.fill: parent
                                onPressed: function(mouse) {
                                    root.fieldEdited(String(fieldItem.modelData.name),
                                                     !fieldItem.modelData.value)
                                    mouse.accepted = true
                                }
                            }
                        }

                        // 枚举字段（Nova.Controls 161 类型复用）
                        NovaSelect {
                            id: enumEditor
                            property bool _ready: false
                            x: parent.width * 0.4
                            y: 2
                            width: parent.width * 0.6 - 4
                            height: 24
                            visible: !fieldItem.modelData.readonly && fieldItem.modelData.type === "enum"
                            options: root.enumOptions(fieldItem.modelData.choices)
                            optionLabel: "label"
                            optionValue: "value"
                            emitValue: true
                            modelValue: fieldItem.modelData.value
                            Component.onCompleted: enumEditor._ready = true
                            onModelValueChanged: {
                                if (enumEditor._ready)
                                    root.fieldEdited(String(fieldItem.modelData.name),
                                                     String(enumEditor.modelValue))
                            }
                        }

                        // 文本 / 数值 / 令牌字段（Nova.Controls 161 类型复用）
                        NovaInput {
                            id: textEditor
                            x: parent.width * 0.4
                            y: 2
                            width: parent.width * 0.6 - 4
                            height: 26
                            visible: !fieldItem.modelData.readonly
                                && fieldItem.modelData.type !== "bool"
                                && fieldItem.modelData.type !== "enum"
                            modelValue: root.displayValue(fieldItem.modelData)
                            placeholder: fieldItem.modelData.type === "token"
                                || fieldItem.modelData.type === "color" ? "NovaTheme.* 令牌" : ""
                            a11yLabel: fieldItem.modelData.label
                            onEditingFinished: {
                                root.fieldEdited(String(fieldItem.modelData.name),
                                                 root.coerceValue(fieldItem.modelData, textEditor.modelValue))
                                textEditor.modelValue = Qt.binding(function() {
                                    return root.displayValue(fieldItem.modelData)
                                })
                            }
                        }

                        // 绑定槽：变量下拉（空值解绑）
                        NovaSelect {
                            id: bindEditor
                            property bool _ready: false
                            x: parent.width * 0.4
                            y: 28
                            width: parent.width * 0.6 - 4
                            height: 20
                            visible: fieldItem.modelData.bindable
                            options: root.bindingOptions()
                            optionLabel: "label"
                            optionValue: "value"
                            emitValue: true
                            modelValue: fieldItem.modelData.binding
                            Component.onCompleted: bindEditor._ready = true
                            onModelValueChanged: {
                                if (bindEditor._ready)
                                    root.bindingChanged(root.propOf(fieldItem.modelData),
                                                        String(bindEditor.modelValue))
                            }
                        }

                        Hmi.HmiText {
                            x: 4
                            y: 28
                            width: parent.width * 0.4 - 6
                            height: 20
                            visible: fieldItem.modelData.bindable
                            text: "绑定变量"
                            color: root.mutedToken
                            fontSize: 9
                        }
                    }
                }
            }
        }
    }

    // 空选中态占位
    Hmi.HmiText {
        x: 12
        y: 108
        width: root.width - 24
        height: 20
        visible: root.groups.length === 0
        text: "属性分组将在选中图元后显示"
        color: root.mutedToken
        fontSize: 11
    }
}
