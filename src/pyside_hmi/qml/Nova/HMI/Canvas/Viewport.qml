// src/pyside_hmi/qml/Nova/HMI/Canvas/Viewport.qml
// Nova HMI Canvas · 视口变换容器（L4）
// 单一事实源：zoom / offsetX / offsetY 由 pyside-orbit 的 ViewportStore 单向驱动；
// 变换数学与 pyside_hmi.core.viewport.Viewport 完全一致：
//   view = doc * zoom + offset ; doc = (view - offset) / zoom
// 缩放/平移只改变本组件的视图变换，绝不触碰 ProjectDocument 与图元模型。
// Dogfooding：零裸 Rectangle / Text / QtQuick.Layouts / 硬编码 hex，
// 表面色取 NovaTheme 令牌，过渡时长取 NovaMotion 令牌（尊重 reducedMotion）。
import QtQuick
import Nova.Services
import Nova.Design
import Nova.Controls

Item {
    id: root

    // ── 视图态（由 hmiViewport: ViewportStore 单向绑定）──────────────
    property real zoom: 1.0
    property real offsetX: 0.0
    property real offsetY: 0.0
    property real canvasWidth: 1920
    property real canvasHeight: 1080
    property real cullMargin: 0.10
    property bool animateTransitions: false
    // P5 尺寸回写：默认关闭以保持 0.1.0 既有行为，由 Studio 显式开启
    property bool observeResize: false

    signal viewportResized(real width, real height)

    // ── Nova 令牌（Dogfooding：安全色/表面色不硬编码）──────────────
    readonly property color documentSurface: NovaTheme.surfaceAlt
    readonly property color gridColor: NovaTheme.outline
    readonly property int transitionMs: NovaMotion.duration(NovaMotion.scaleDuration)

    default property alias contentData: content.data
    readonly property Item contentSurface: content

    readonly property rect visibleDocumentRect: {
        var vw = root.width / root.zoom
        var vh = root.height / root.zoom
        var vx = -root.offsetX / root.zoom
        var vy = -root.offsetY / root.zoom
        return Qt.rect(vx - vw * root.cullMargin, vy - vh * root.cullMargin,
                       vw * (1 + 2 * root.cullMargin), vh * (1 + 2 * root.cullMargin))
    }

    function toView(docX, docY) {
        return Qt.point(docX * root.zoom + root.offsetX, docY * root.zoom + root.offsetY)
    }

    function toDocument(viewX, viewY) {
        return Qt.point((viewX - root.offsetX) / root.zoom, (viewY - root.offsetY) / root.zoom)
    }

    function intersectsDocument(x, y, w, h) {
        var vr = root.visibleDocumentRect
        return x <= vr.x + vr.width && x + w >= vr.x
                && y <= vr.y + vr.height && y + h >= vr.y
    }

    clip: true

    // panLayer 先平移，content 再以 TopLeft 为原点缩放：
    // content 内 (dx, dy) 映射到 root 为 (offsetX + dx*zoom, offsetY + dy*zoom)。
    Item {
        id: panLayer
        x: root.offsetX
        y: root.offsetY

        Behavior on x { NumberAnimation { duration: root.animateTransitions ? root.transitionMs : 0; easing.type: Easing.OutQuad } }
        Behavior on y { NumberAnimation { duration: root.animateTransitions ? root.transitionMs : 0; easing.type: Easing.OutQuad } }

        Item {
            id: content
            width: root.canvasWidth
            height: root.canvasHeight
            scale: root.zoom
            transformOrigin: Item.TopLeft

            Behavior on scale { NumberAnimation { duration: root.animateTransitions ? root.transitionMs : 0; easing.type: Easing.OutQuad } }
        }
    }

    // 正向 Dogfooding：复用 pyside-nova Nova.Controls.NovaResizeObserver，
    // 由 Python 侧 VirtualizationStore.attach_viewport 桥接 @action set_view_size（F-03 绕行）。
    NovaResizeObserver {
        target: root
        debounce: 0
        onResize: function(w, h) {
            if (root.observeResize)
                root.viewportResized(w, h)
        }
    }
}
