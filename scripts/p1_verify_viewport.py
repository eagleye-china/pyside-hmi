# scripts/p1_verify_viewport.py
"""P1 Viewport 离屏实跑：pyside-orbit ViewportStore × pyside-nova Canvas QML 一致性。

验证链路：NovaStore 受控写 → Q_PROPERTY 信号 → QML 单向绑定 → 坐标/裁剪一致；
并做 Dogfooding 静态检查与 1000 图元裁剪性能实测。退出码 0 全通过。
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
from pyside_hmi.core.viewport import Viewport  # noqa: E402
from pyside_hmi.runtime import ViewportStore  # noqa: E402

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
import Nova.Design
Item {
    id: root
    width: 1280
    height: 720
    property var store: null
    property var viewportRef: vp
    property var probeRef: probe
    function probeMapped() { return probe.mapToItem(vp, Qt.point(0, 0)) }
    readonly property string novaSurfaceToken: NovaTheme.surfaceAlt
    readonly property int novaMotionMs: NovaMotion.duration(NovaMotion.scaleDuration)
    Viewport {
        id: vp
        anchors.fill: parent
        zoom: root.store ? root.store.zoom : 1
        offsetX: root.store ? root.store.offset_x : 0
        offsetY: root.store ? root.store.offset_y : 0
        canvasWidth: root.store ? root.store.canvas_width : 1920
        canvasHeight: root.store ? root.store.canvas_height : 1080
        cullMargin: root.store ? root.store.cull_margin : 0.1
        Item { id: probe; x: 120; y: 80; width: 10; height: 10 }
    }
}
"""


def static_dogfooding() -> None:
    qml = (QML_ROOT / "Nova" / "HMI" / "Canvas" / "Viewport.qml").read_text(encoding="utf-8")
    code = "\n".join(line.split("//", 1)[0] for line in qml.splitlines())
    hex_hits = re.findall(r'"#[0-9A-Fa-f]{6,8}"', code)
    bare = (len(re.findall(r"\bRectangle\s*\{", code))
            + len(re.findall(r"(?<!Nova)\bText\s*\{", code))
            + (1 if "QtQuick.Layouts" in code else 0))
    tokens = len(re.findall(r"Nova(?:Theme|Motion)\.[A-Za-z_]+", code))
    check("Canvas QML Dogfooding 静态",
          not hex_hits and bare == 0 and tokens >= 2,
          f"hex={len(hex_hits)} · bare={bare} · Nova 令牌={tokens}")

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
    doc_rev = doc.revision
    store = ViewportStore()
    engine.rootContext().setContextProperty("hmiViewport", store)

    actions: list[str] = []
    store.on_action(lambda ctx: actions.append(ctx.name))
    changed: list[str] = []
    store.subscribe(lambda name, _value: changed.append(name), fields=("zoom", "offset_x", "offset_y"))

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("Viewport QML 加载", False, "; ".join(e.toString() for e in comp.errors()))
        return 1
    wrapper = comp.create()
    wrapper.setProperty("store", store)
    vp = wrapper.property("viewportRef")
    check("Viewport QML 加载与 Nova 令牌",
          vp is not None and bool(wrapper.property("novaSurfaceToken"))
          and int(wrapper.property("novaMotionMs")) >= 0,
          f"viewport={'OK' if vp else 'NONE'} · surface={wrapper.property('novaSurfaceToken')} · motionMs={wrapper.property('novaMotionMs')}")

    # 1. 文档驱动视图态 + QML 视口尺寸回写（对应 NovaResizeObserver → set_view_size）
    store.sync_from_document(doc, fit=False)
    store.set_view_size(1280, 720)
    check("sync_from_document 单向", doc.revision == doc_rev and store.active_screen == "cell_1" == doc.screens[1].id,
          f"doc.revision={doc.revision} · active_screen={store.active_screen} · view={store.view_width}x{store.view_height}")

    # 2. 连续动作驱动 QML 单向绑定，逐点比对 Python 与 QML
    cases = [
        ("fit", lambda: store.zoom_to_fit(0.05)),
        ("pan", lambda: store.pan_by(120, -75)),
        ("anchor", lambda: store.zoom_at(420.0, 260.0, 1.6)),
        ("center", lambda: store.center_on(960.0, 540.0)),
        ("reset", lambda: store.reset_view()),
    ]
    for label, run in cases:
        run()
        py_v = store.to_view(320.0, 180.0)
        qml_pt = vp.toView(320.0, 180.0)
        py_d = store.to_document(420.0, 260.0)
        qml_doc = vp.toDocument(420.0, 260.0)
        py_vis = store.visible_document_rect()
        qml_vis = vp.property("visibleDocumentRect")
        ok = (abs(py_v[0] - qml_pt.x()) < 1e-5 and abs(py_v[1] - qml_pt.y()) < 1e-5
              and abs(py_d[0] - qml_doc.x()) < 1e-5 and abs(py_d[1] - qml_doc.y()) < 1e-5
              and abs(py_vis.x - qml_vis.x()) < 1e-5 and abs(py_vis.w - qml_vis.width()) < 1e-5
              and abs(float(vp.property("zoom")) - store.zoom) < 1e-6
              and abs(float(vp.property("offsetX")) - store.offset_x) < 1e-6)
        check(f"Python↔QML 变换一致 [{label}]", ok,
              f"zoom={store.zoom:.4f} · toView=({qml_pt.x():.2f},{qml_pt.y():.2f}) · visibleRect=({qml_vis.x():.1f},{qml_vis.y():.1f},{qml_vis.width():.1f})")

    # 3. 视图变换层级：contentData 注入的子项映射到 Viewport 根坐标
    probe = wrapper.property("probeRef")
    store.zoom_at(300.0, 200.0, 1.25)
    from PySide6.QtCore import QPointF
    mapped = wrapper.probeMapped()
    expected = store.to_view(120.0, 80.0)
    check("QML 变换层级 mapToItem",
          abs(mapped.x() - expected[0]) < 1e-4 and abs(mapped.y() - expected[1]) < 1e-4,
          f"QML=({mapped.x():.3f},{mapped.y():.3f}) · Python=({expected[0]:.3f},{expected[1]:.3f})")

    # 4. 裁剪判定一致 + 1000 图元性能
    elements = [ScreenElement(f"cull_{i}", "basic.hmi_rect", "1.0.0",
                              x=(i % 40) * 60, y=(i // 40) * 60, w=50, h=50, z=1)
                for i in range(1000)]
    t0 = time.perf_counter()
    py_kept = store.cull(elements)
    add_ms = (time.perf_counter() - t0) * 1000.0
    mismatches = sum(1 for el in elements
                     if (el in py_kept) != bool(vp.intersectsDocument(el.x, el.y, el.w, el.h)))
    check("裁剪一致 + 1000 图元性能", mismatches == 0 and add_ms <= 50.0,
          f"kept={len(py_kept)}/1000 · mismatch={mismatches} · cull={add_ms:.2f} ms (<=50)")

    # 5. orbit store 契约（受控写 / computed / 订阅 / 快照 / 诊断）
    diag = store.diagnostics()
    ok_store = (len(actions) >= len(cases) + 2 and len(changed) > 0
                and diag["violations_total"] == 0 and diag["store_id"] == "hmi:viewport"
                and diag["computed"] == 3 and store.zoom_percent == round(store.zoom * 100)
                and len(store.matrix) == 6 and "transform" not in store.state)
    store.reset()
    check("pyside-orbit NovaStore 契约", ok_store and store.zoom == 1.0,
          f"actions={len(actions)} · leafSignals={len(changed)} · violations={diag['violations_total']} · computed={diag['computed']}")

    static_dogfooding()

    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors, "; ".join(errors[:3]) if errors else "0")
    print(f"\nP1 Viewport 离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
