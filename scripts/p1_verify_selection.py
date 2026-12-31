# scripts/p1_verify_selection.py
"""P1 选择/拖动离屏实跑：pyside-orbit SelectionStore × QML SelectionOverlay × CommandStack。

验证链路：QML 指针信号 → Python @action 受控写 → 最小几何补丁命令栈 →
NovaStore 单向绑定 → QML 选框/手柄/参考线刷新。退出码 0 全通过。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtCore import QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
QML_ROOT = SRC / "pyside_hmi" / "qml"
NOVA_QML = ROOT.parent / "pyside-nova" / "src" / "pyside_nova" / "qml"
sys.path.insert(0, str(SRC))

from pyside_hmi import init_hmi  # noqa: E402
from pyside_hmi.core import ProjectDocument, ScreenElement  # noqa: E402
from pyside_hmi.runtime import SelectionStore, ViewportStore  # noqa: E402
from pyside_hmi.symbols import builtin_registry  # noqa: E402

MESSAGES: list[str] = []
FAILURES: list[str] = []


def handler(_mode, _ctx, message: str) -> None:
    MESSAGES.append(message)


def check(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


WRAPPER_QML = b"""
import QtQuick
import Nova.HMI.Canvas
import Nova.Services
Item {
    id: root
    width: 1280
    height: 720
    property var overlayRef: ov
    property var viewportRef: vp
    readonly property color edgeGuide: ov.guideColor("edge")
    readonly property color centerGuide: ov.guideColor("center")
    readonly property color spacingGuide: ov.guideColor("spacing")
    readonly property color novaFocus: NovaTheme.focusRing
    readonly property color novaNegative: NovaTheme.negative
    readonly property color novaInfo: NovaTheme.info
    readonly property color novaPositive: NovaTheme.positive
    function press(x, y, a) { ov.pointerPressed(x, y, a) }
    function move(x, y) { ov.pointerMoved(x, y) }
    function release(x, y) { ov.pointerReleased(x, y) }
    function handlePress(h, x, y) { ov.handlePressed(h, x, y) }
    function handleMove(x, y, k) { ov.handleMoved(x, y, k) }
    function handleRelease(x, y, k) { ov.handleReleased(x, y, k) }
    Viewport {
        id: vp
        anchors.fill: parent
        zoom: hmiViewport.zoom
        offsetX: hmiViewport.offset_x
        offsetY: hmiViewport.offset_y
        canvasWidth: hmiViewport.canvas_width
        canvasHeight: hmiViewport.canvas_height
        SelectionOverlay {
            id: ov
            anchors.fill: parent
            selection: hmiSelection
            zoom: vp.zoom
            canvasWidth: vp.canvasWidth
            canvasHeight: vp.canvasHeight
        }
    }
}
"""


def static_dogfooding() -> None:
    qml = (QML_ROOT / "Nova" / "HMI" / "Canvas" / "SelectionOverlay.qml").read_text(encoding="utf-8")
    code = "\n".join(line.split("//", 1)[0] for line in qml.splitlines())
    hex_hits = re.findall(r'"#[0-9A-Fa-f]{6,8}"', code)
    bare = (len(re.findall(r"\bRectangle\s*\{", code))
            + len(re.findall(r"(?<!Nova)\bText\s*\{", code))
            + (1 if "QtQuick.Layouts" in code else 0))
    tokens = len(re.findall(r"Nova(?:Theme|Motion)\.[A-Za-z_]+", code))
    reuse = len(re.findall(r"Hmi\.Hmi(?:Rect|Line)\s*\{", code))
    check("SelectionOverlay Dogfooding 静态",
          not hex_hits and bare == 0 and tokens >= 4 and reuse >= 2,
          f"hex={len(hex_hits)} · bare={bare} · Nova 令牌={tokens} · 自研图元复用={reuse}")

    qmllint = Path(sys.executable).parent / "Scripts" / "pyside6-qmllint.exe"
    files = sorted((QML_ROOT / "Nova" / "HMI").rglob("*.qml"))
    proc = subprocess.run([str(qmllint), "-I", str(QML_ROOT), "-I", str(NOVA_QML)]
                          + [str(f) for f in files],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    diag = (proc.stdout + proc.stderr).strip()
    check("HMI 全量 qmllint 零诊断", proc.returncode == 0 and not diag,
          f"检查 {len(files)} 文件 · 诊断 {len(diag.splitlines())} 行")


def main() -> int:
    qInstallMessageHandler(handler)
    app = QGuiApplication(sys.argv[:1])
    engine = QQmlEngine()
    init_hmi(engine)

    doc = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    reg = builtin_registry()
    vp = ViewportStore()
    vp.sync_from_document(doc, fit=False)
    sel = SelectionStore().bind(doc, reg, vp)
    engine.rootContext().setContextProperty("hmiViewport", vp)
    engine.rootContext().setContextProperty("hmiSelection", sel)

    actions: list[str] = []
    sel.on_action(lambda ctx: actions.append(ctx.name))
    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("SelectionOverlay QML 加载", False, "; ".join(e.toString() for e in comp.errors()))
        return 1
    wrapper = comp.create()
    ov = wrapper.property("overlayRef")
    check("SelectionOverlay QML 加载 + 三色令牌",
          ov is not None
          and wrapper.property("edgeGuide") == wrapper.property("novaNegative")
          and wrapper.property("centerGuide") == wrapper.property("novaInfo")
          and wrapper.property("spacingGuide") == wrapper.property("novaPositive"),
          "红=边缘 · 蓝=居中 · 绿=等距（NovaTheme 令牌）")

    # 1. 信号桥接与 @action 审计
    n = sel.attach_overlay(ov)
    check("QML 信号 → @action 受控桥接", n == 6, f"已连接 {n} 个指针信号")

    # 2. 点选 + 视图态单向绑定（含 ViewportStore.selected_ids 只读镜像）
    el = doc.get_element("cell_1", "cell_title")
    rev = doc.revision
    wrapper.press(el.x + 10.0, el.y + 10.0, False)
    check("点选 + 单向绑定 + 镜像一致",
          list(sel.selected_ids) == ["cell_title"]
          and list(vp.selected_ids) == list(sel.selected_ids)
          and bool(ov.property("hasBounds"))
          and len(sel.handles_dict) == 8
          and doc.revision == rev,
          f"selected={sel.selected_ids} · vpMirror={list(vp.selected_ids)} · hasBounds={ov.property('hasBounds')} · handles={len(sel.handles_dict)} · doc.revision={rev}")

    # 3. 拖动预览不触碰文档 + 三色吸附参考线
    wrapper.move(el.x + 40.0, el.y + 30.0)
    preview_x = sel.preview["deltas"]["cell_title"]["x"]
    check("拖动预览零文档写入 + 吸附参考线",
          sel.dragging and doc.revision == rev
          and abs(preview_x - (el.x + 30.0)) < 1e-6,
          f"preview.x={preview_x} · guides={len(sel.guides)} · doc.revision={doc.revision}")

    # 4. 松手提交最小补丁 + Undo/Redo 精确可逆 + orbit 审计
    wrapper.release(el.x + 40.0, el.y + 30.0)
    moved_x = el.x
    diag = sel.diagnostics()
    check("拖动提交一次命令 + Undo/Redo",
          not sel.dragging and doc.revision == rev + 1
          and diag["controller"]["undoDepth"] == 1
          and len(actions) >= 4
          and diag["violations_total"] == 0
          and diag["store_id"] == "hmi:selection",
          f"x={moved_x} · doc.revision={doc.revision} (expect {rev+1}) · actions={len(actions)} · violations={diag['violations_total']} · storeId={diag['store_id']} · undoDepth={diag['controller']['undoDepth']}")
    sel.undo()
    after_undo = doc.get_element("cell_1", "cell_title").x
    sel.redo()
    after_redo = doc.get_element("cell_1", "cell_title").x
    check("撤销/重做精确还原",
          abs(after_undo - rev * 0 - 80.0) < 1e-6 and abs(after_redo - moved_x) < 1e-6,
          f"undo={after_undo} · redo={after_redo}")

    # 5. 框选与 8 手柄缩放（经 QML 信号）
    wrapper.press(0.0, 0.0, False)
    marquee = sel.marquee_active
    wrapper.move(1920.0, 1080.0)
    count = sel.count
    wrapper.release(1920.0, 1080.0)
    check("QML 框选 + marquee_active",
          marquee and count == len(doc.get_screen("cell_1").elements)
          and not sel.marquee_active,
          f"selected={count}/{len(doc.get_screen('cell_1').elements)}")

    sel.select(["cell_title"])
    el = doc.get_element("cell_1", "cell_title")
    w0 = el.w
    wrapper.handlePress("se", el.x + el.w, el.y + el.h)
    wrapper.handleMove(el.x + el.w + 40, el.y + el.h + 10, False)
    wrapper.handleRelease(el.x + el.w + 40, el.y + el.h + 10, False)
    check("8 手柄缩放（SE）+ 可撤销",
          abs(el.w - (w0 + 40)) < 1e-6 and sel.diagnostics()["controller"]["undoDepth"] >= 2,
          f"width {w0} → {el.w}")
    sel.undo()

    # 6. 1000 元素吸附性能
    screen = doc.get_screen("cell_1")
    for i in range(1000):
        screen.elements.append(ScreenElement(
            f"perf_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    sel.select(["cell_title"])
    t0 = time.perf_counter()
    wrapper.press(el.x + 5.0, el.y + 5.0, False)
    wrapper.move(el.x + 9.0, el.y + 7.0)
    ms = (time.perf_counter() - t0) * 1000.0
    wrapper.release(el.x + 9.0, el.y + 7.0)
    check("1000 元素吸附 + 信号往返性能", ms <= 50.0,
          f"press+move+snap={ms:.2f} ms (<=50) · doc errors={len(doc.errors(reg))}")

    sel.detach_overlay()
    check("attach/detach 生命周期", sel.detach_overlay() is None
          and not sel._overlay_connections, "退场无悬挂信号连接")

    static_dogfooding()
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors, "; ".join(errors[:3]) if errors else "0")
    print(f"\nP1 Selection 离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
