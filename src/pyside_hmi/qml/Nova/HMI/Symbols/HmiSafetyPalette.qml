// src/pyside_hmi/qml/Nova/HMI/Symbols/HmiSafetyPalette.qml
// 工业安全色令牌：全部继承 pyside-nova 的恒定语义色，不随三套主题漂移；
// 零硬编码 hex，满足 Dogfooding 静态门禁。
pragma Singleton
import QtQuick
import Nova.Services

QtObject {
    id: palette

    readonly property color ok: NovaTheme.positive
    readonly property color warning: NovaTheme.warning
    readonly property color alarm: NovaTheme.negative
    readonly property color offline: NovaTheme.outlineStrong
    readonly property color info: NovaTheme.info

    readonly property color surface: NovaTheme.surface
    readonly property color surfaceAlt: NovaTheme.surfaceAlt
    readonly property color outline: NovaTheme.outline
    readonly property color outlineStrong: NovaTheme.outlineStrong
    readonly property color text: NovaTheme.textColor
    readonly property color textMuted: NovaTheme.textMuted
    readonly property color primary: NovaTheme.primary

    function stateColor(slot) {
        if (slot === "fault") return alarm
        if (slot === "warning") return warning
        if (slot === "offline") return offline
        return ok
    }
}
