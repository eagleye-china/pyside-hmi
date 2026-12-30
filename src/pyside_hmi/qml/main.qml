// src/pyside_hmi/qml/main.qml
// 自动识别平台：main.py 通过 novaPlatform 注入 utils/platform.py::detect_platform() 的结果；
// 布局断点与 pyside-nova 的 NovaScreen 判据及 utils/platform.py 单一事实源一致：
//   < 720 → 1 栏；>= 720 → 2 栏；>= 1200 → 3 栏；平台由 detect_platform() 自动判定。
// Dogfooding：业务 UI 100% 由 pyside-nova 组件承载，零裸布局 / 裸图形 / 硬编码色。
import QtQuick
import QtQuick.Controls.Basic
import Nova.Services
import Nova.Controls

ApplicationWindow {
    id: root
    visible: true
    width: 1024
    height: 720
    title: "pyside-hmi (Adaptive · pyside-nova)"

    // main.py 注入属性（同时保留同名 context property 向后兼容）
    property string novaPlatform: "desktop"
    property int novaInitialColumns: 2
    property string novaTheme: "dark"

    color: NovaTheme.page

    // 与 utils/platform.py 的 COMPACT_WIDTH / WIDE_WIDTH / layout_columns() 同一判据
    QtObject {
        id: novaScreen
        readonly property int compactWidth: 720
        readonly property int wideWidth: 1200
        readonly property bool compact: root.width < compactWidth
        readonly property int columns: root.width >= wideWidth ? 3 :
                                       (root.width >= compactWidth ? 2 : 1)
        readonly property string platform: root.novaPlatform
    }

    Component.onCompleted: {
        NovaTheme.fontFamily = "Microsoft YaHei"
        NovaTheme.setDark(root.novaTheme === "dark")
    }
    onNovaThemeChanged: NovaTheme.setDark(root.novaTheme === "dark")

    // ── 顶栏：NovaHeader + NovaText / NovaChip / NovaBtn / NovaBadge ──
    NovaHeader {
        id: header
        objectName: "header"
        anchors { top: parent.top; left: parent.left; right: parent.right }
        elevated: true

        NovaText {
            id: titleText
            anchors { left: parent.left; leftMargin: NovaTheme.spacingL; verticalCenter: parent.verticalCenter }
            text: novaScreen.compact ? "pyside-hmi" : "pyside-hmi · 多端自适应"
            typography: novaScreen.compact ? "subtitle2" : "h6"
            color: NovaTheme.textOnPrimary
        }

        Item {
            id: badgeSlot
            objectName: "badgeSlot"
            visible: !novaScreen.compact
            anchors { left: titleText.right; leftMargin: NovaTheme.spacingL; verticalCenter: parent.verticalCenter }
            width: 56; height: 28
            NovaBadge { text: "AUTO"; offsetX: width / 2; offsetY: height / 2 }
        }

        NovaChip {
            id: platformChip
            objectName: "platformChip"
            visible: !novaScreen.compact
            anchors { left: badgeSlot.right; leftMargin: NovaTheme.spacingM; verticalCenter: parent.verticalCenter }
            text: "平台 " + novaScreen.platform
            dense: true
            filled: true
            tint: NovaTheme.secondary
        }

        NovaBtn {
            id: themeBtn
            objectName: "themeBtn"
            anchors { right: parent.right; rightMargin: NovaTheme.spacingL; verticalCenter: parent.verticalCenter }
            text: NovaTheme.isDark ? "亮色" : "暗色"
            variant: "outlined"
            dense: true
            tint: NovaTheme.textOnPrimary
            onClicked: NovaTheme.setDark(!NovaTheme.isDark)
        }
    }

    // ── 概览条：平台识别 / 断点判据（NovaRow × NovaCol + NovaCard）────
    NovaRow {
        id: infoRow
        objectName: "infoRow"
        anchors { top: header.bottom; left: parent.left; right: parent.right; margins: NovaTheme.spacingL }
        spacing: 0
        NovaCol {
            cols: 12
            NovaCard {
                id: infoCard
                objectName: "infoCard"
                width: parent.width
                NovaCardSection {
                    width: infoCard.width
                    NovaRow {
                        objectName: "innerInfoRow"
                        width: parent.width
                        wrap: true
                        spacing: 0
                        NovaCol {
                            objectName: "infoItem"
                            cols: novaScreen.compact ? 12 : 4
                            gutter: novaScreen.compact ? NovaTheme.spacingS : 0
                            Column {
                                width: parent.width
                                spacing: NovaTheme.spacingS
                                NovaText { text: "运行平台"; typography: "caption"; muted: true }
                                NovaChip { text: novaScreen.platform; dense: true; selected: true }
                            }
                        }
                        NovaCol {
                            objectName: "infoItem"
                            cols: novaScreen.compact ? 12 : 4
                            gutter: novaScreen.compact ? NovaTheme.spacingS : 0
                            Column {
                                width: parent.width
                                spacing: NovaTheme.spacingS
                                NovaText { text: "自适应栏数"; typography: "caption"; muted: true }
                                NovaChip { text: novaScreen.columns + " 栏"; dense: true; selected: true }
                            }
                        }
                        NovaCol {
                            objectName: "infoItem"
                            cols: novaScreen.compact ? 12 : 4
                            gutter: novaScreen.compact ? NovaTheme.spacingS : 0
                            Column {
                                width: parent.width
                                spacing: NovaTheme.spacingS
                                NovaText { text: "断点判据"; typography: "caption"; muted: true }
                                NovaChip { text: "<720 · >=720 · >=1200"; dense: true }
                            }
                        }
                    }
                }
            }
        }
    }

    // ── 自适应面板区：1 栏 12 / 2 栏 6+6 / 3 栏 4+4+4 ───────────────
    NovaRow {
        id: panelsRow
        objectName: "panelsRow"
        anchors {
            top: infoRow.bottom; topMargin: NovaTheme.spacingM
            left: parent.left; right: parent.right; bottom: parent.bottom
            margins: NovaTheme.spacingL
        }
        spacing: 0

        NovaCol {
            id: panel1
            objectName: "panel1"
            cols: novaScreen.columns === 1 ? 12 : (novaScreen.columns === 2 ? 6 : 4)
            height: panelsRow.height
            gutter: novaScreen.compact ? NovaTheme.spacingS : NovaTheme.spacingM
            NovaCard {
                id: card1
                objectName: "card1"
                anchors.fill: parent
                NovaCardSection {
                    width: card1.width
                    height: card1.height
                    NovaText { text: "01 · 平台识别"; typography: "h6" }
                    NovaSeparator { width: parent.width }
                    NovaText {
                        width: parent.width
                        text: "detect_platform() 自动判定 android / ios / tablet / desktop；无 Qt 或离屏环境安全降级 desktop。"
                        typography: "body2"
                        muted: true
                    }
                    NovaChip { text: novaScreen.platform; dense: true; selected: true }
                }
            }
        }

        NovaCol {
            id: panel2
            objectName: "panel2"
            cols: novaScreen.columns === 1 ? 12 : (novaScreen.columns === 2 ? 6 : 4)
            visible: novaScreen.columns >= 2
            height: panelsRow.height
            gutter: novaScreen.compact ? NovaTheme.spacingS : NovaTheme.spacingM
            NovaCard {
                id: card2
                objectName: "card2"
                anchors.fill: parent
                NovaCardSection {
                    width: card2.width
                    height: card2.height
                    NovaText { text: "02 · 响应式栅格"; typography: "h6" }
                    NovaSeparator { width: parent.width }
                    NovaText {
                        width: parent.width
                        text: "12 栅格 NovaRow × NovaCol 随窗口宽度重排；断点与 utils/platform.py 单一事实源一致。"
                        typography: "body2"
                        muted: true
                    }
                    NovaChip { text: novaScreen.columns + " 栏 · " + Math.round(root.width) + "px"; dense: true }
                }
            }
        }

        NovaCol {
            id: panel3
            objectName: "panel3"
            cols: novaScreen.columns === 3 ? 4 : 0
            visible: novaScreen.columns >= 3
            height: panelsRow.height
            gutter: novaScreen.compact ? NovaTheme.spacingS : NovaTheme.spacingM
            NovaCard {
                id: card3
                objectName: "card3"
                anchors.fill: parent
                NovaCardSection {
                    width: card3.width
                    height: card3.height
                    NovaText { text: "03 · 设计令牌"; typography: "h6" }
                    NovaSeparator { width: parent.width }
                    NovaText {
                        width: parent.width
                        text: "NovaTheme 明暗双主题 + 品牌换肤；全部表面、描边、字阶、间距由组件库令牌驱动。"
                        typography: "body2"
                        muted: true
                    }
                    NovaChip { text: NovaTheme.isDark ? "暗色" : "亮色"; dense: true; selected: true }
                }
            }
        }
    }
}
