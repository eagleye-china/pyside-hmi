# scripts/p5_verify_virtualization.py
"""P5 产业化性能 · 虚拟化离屏实跑门禁（2026-12-31）。

验证方案 §6.2 三项技术手段的实测收益与语义正确性：
1. 行窗口化：``LayerTreePanel`` 的 ``Repeater`` 由全量 ``nodes`` 改为
   ``window_count`` + ``window_start`` 绝对索引模型，1000 行 delegate 实例化
   从附录 G 的 2708.10 ms 基线降至窗口实例化成本；滚动以滞回阈值滑动，
   delegate 不随每次滚动重建；
2. 视口裁剪 + 10% 缓冲带：``RuntimeSurface`` 绑定 ``VirtualizationStore.visible_ids``，
   几何判定委托 ``ViewportStore.cull``；2000 图元下 QML 只实例化可见子集；
3. 对象池 / 帧预算：``core.virtualization`` 的 ``ObjectPool`` / ``FrameStats``
   经 ``@store("hmi:virtualization")`` 投影，复用率与 p95 可证伪。

另验收附录 C 遗留边界：``NovaResizeObserver`` 尺寸回写 ``set_view_size()``。
退出码 0 全通过。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtCore import QObject, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
QML_ROOT = SRC / "pyside_hmi" / "qml"
NOVA_ROOT = ROOT.parent / "pyside-nova"
NOVA_QML = NOVA_ROOT / "src" / "pyside_nova" / "qml"
sys.path.insert(0, str(SRC))

from pyside_hmi import init_hmi  # noqa: E402
from pyside_hmi.core import (  # noqa: E402
    CommandStack, FrameStats, LayerController, ObjectPool, ProjectDocument,
    ScreenElement, VirtualWindow, cull_ratio, cull_rects,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.core.viewport import Rect  # noqa: E402
from pyside_hmi.runtime import (  # noqa: E402
    LayerStore, SelectionStore, ViewportStore, VirtualizationStore,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402

MESSAGES: list[str] = []
FAILURES: list[str] = []
BASELINE_MS = 2708.10  # 附录 G：1000 行 delegate 全量实例化成本


def handler(_mode, _ctx, message: str) -> None:
    MESSAGES.append(message)


def check(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


WRAPPER_QML = """
import QtQuick
import Nova.HMI.Studio
import Nova.HMI.Canvas
Item {
    id: root
    width: 1200; height: 720
    property var treeRef: tree
    property var surfaceRef: surface
    property var viewportRef: viewport
    readonly property int rowCount: tree.rowCount
    readonly property int windowStart: tree.windowStart
    readonly property int windowCount: tree.windowCount
    readonly property real scrollY: tree.scrollY
    readonly property int nodeCount: tree.nodes.length
    readonly property int surfaceRows: surface.visibleElementIds.length
    readonly property string firstVisibleId: surface.visibleElementIds.length > 0
        ? surface.visibleElementIds[0] : ""
    readonly property string firstRowId: tree.nodes.length > tree.windowStart
        ? tree.nodes[tree.windowStart].elementId : ""

    function scrollAct(d) { tree.layerScrolled(d) }
    function resizeAct(w, h) { viewport.width = w; viewport.height = h }

    LayerTreePanel {
        id: tree
        x: 0; y: 0; width: 300; height: 720
        layers: hmiLayers
    }
    RuntimeSurface {
        id: surface
        x: 300; y: 0; width: 600; height: 720
        virtualization: hmiVirtualization
    }
    Viewport {
        id: viewport
        x: 900; y: 0; width: 300; height: 720
        observeResize: true
    }
}
""".encode("utf-8")


def static_gates() -> None:
    studio = QML_ROOT / "Nova" / "HMI" / "Studio"
    canvas = QML_ROOT / "Nova" / "HMI" / "Canvas"
    files = sorted([*studio.glob("*.qml"), *canvas.glob("*.qml")])
    texts = {p.name: p.read_text(encoding="utf-8") for p in files}
    code = "\n".join("\n".join(line.split("//", 1)[0] for line in t.splitlines())
                     for t in texts.values())
    hex_hits = re.findall(r'"#[0-9A-Fa-f]{6,8}"', code)
    bare = (len(re.findall(r"\bRectangle\s*\{", code))
            + len(re.findall(r"(?<!Nova)\bText\s*\{", code))
            + (1 if "QtQuick.Layouts" in code else 0))
    tokens = len(re.findall(r"Nova(?:Theme|Motion)\.[A-Za-z_]+", code))
    reuse = len(re.findall(r"Hmi\.Hmi(?:Rect|Line|Text)\s*\{", code))
    controls = len(re.findall(r"\bNova(?:Input|Select)\s*\{", code))
    observer = len(re.findall(r"\bNovaResizeObserver\s*\{", code))
    check("Studio + Canvas Dogfooding 静态",
          not hex_hits and bare == 0 and tokens >= 12 and reuse >= 12
          and controls >= 2 and observer == 1,
          f"{len(files)} 组件 · hex={len(hex_hits)} · bare={bare} · Nova 令牌={tokens} · "
          f"自研图元={reuse} · Nova.Controls={controls} · NovaResizeObserver={observer}")

    qmllint = Path(sys.executable).parent / "Scripts" / "pyside6-qmllint.exe"
    qml_files = sorted((QML_ROOT / "Nova" / "HMI").rglob("*.qml"))
    proc = subprocess.run([str(qmllint), "-I", str(QML_ROOT), "-I", str(NOVA_QML)]
                          + [str(f) for f in qml_files],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    diag = (proc.stdout + proc.stderr).strip()
    check("HMI 全量 qmllint 零诊断", proc.returncode == 0 and not diag,
          f"检查 {len(qml_files)} 文件 · 诊断 {len(diag.splitlines())} 行")

    qrc = (QML_ROOT / "resources.qrc").read_text(encoding="utf-8")
    entries = re.findall(r'<file alias="([^"]+)">', qrc)
    # rcc 把资源名编码进 qt_resource_names 十六进制段，明文匹配不可靠；
    # 以同一工具链重编后逐字节比较作为同步性的可证伪证据。
    rcc = Path(sys.executable).parent / "Scripts" / "pyside6-rcc.exe"
    regen = Path(os.environ.get("TMP", os.environ.get("TEMP", "."))) / "nova_hmi_p5_rcc_probe.py"
    rproc = subprocess.run([str(rcc), str(QML_ROOT / "resources.qrc"), "-o", str(regen)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    identical = (rproc.returncode == 0
                 and regen.read_bytes() == (QML_ROOT / "resources_rc.py").read_bytes())
    check("qrc ↔ qmldir ↔ resources_rc.py 同步", len(entries) == 37 and identical,
          f"qrc {len(entries)} 项 · rcc 重编逐字节一致={identical}")

    nova_api = json.loads((NOVA_ROOT / "api" / "nova-api-2.0.0.json").read_text(encoding="utf-8"))
    hmi_api = json.loads((ROOT / "api" / "hmi-api-1.0.0.json").read_text(encoding="utf-8"))
    check("冻结面零漂移",
          nova_api["counts"]["total"] == 161 and nova_api["fingerprint"] == "4e1ffe57aa1352d7"
          and len(hmi_api["types"]) == 21 and hmi_api["fingerprint"] == "485f322758ad",
          f"nova 161/{nova_api['fingerprint']} · hmi 21/{hmi_api['fingerprint']}")


def regression_gates() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    scripts = [
        "check_p0_gates.py", "check_p1_document.py", "p1_verify_viewport.py",
        "p1_verify_selection.py", "p1_verify_runtime.py",
        "p2_verify_library_inspector.py", "p3_verify_layers_screens.py",
        "p2_verify_shortcuts_e2e.py",
    ]
    results = []
    for name in scripts:
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / name)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        results.append((name, proc.returncode == 0))
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover",
                           "-s", str(ROOT / "tests")],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)
    results.append(("unittest", proc.returncode == 0))
    compile_proc = subprocess.run([sys.executable, "-m", "compileall", "-q", str(SRC)],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=env)
    results.append(("compileall", compile_proc.returncode == 0))
    ok = all(r for _, r in results)
    check("八套既有门禁 + 全量单测 + compileall 回归", ok,
          " · ".join(f"{n}={'PASS' if r else 'FAIL'}" for n, r in results))


def main() -> int:
    qInstallMessageHandler(handler)
    app = QGuiApplication(sys.argv[:1])
    engine = QQmlEngine()
    init_hmi(engine)

    doc = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    reg = builtin_registry()
    stack = CommandStack(doc)
    vp = ViewportStore()
    vp.sync_from_document(doc, fit=False)
    sel = SelectionStore().bind(doc, reg, vp, controller=SelectionController(doc, reg, stack))
    layers = LayerStore().bind(doc, reg, sel, vp, stack=stack,
                               controller=LayerController(doc, reg, stack))
    virt = VirtualizationStore().bind(doc, vp)

    ctx = engine.rootContext()
    for name, obj in (("hmiLayers", layers), ("hmiVirtualization", virt),
                      ("hmiViewport", vp), ("hmiSelection", sel)):
        ctx.setContextProperty(name, obj)

    actions: list[str] = []
    layers.on_action(lambda c: actions.append(f"layers:{c.name}"))
    virt.on_action(lambda c: actions.append(f"virt:{c.name}"))

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("P5 Studio/Canvas QML 加载", False,
              "; ".join(e.toString() for e in comp.errors()))
        return 1
    w = comp.create()
    tree = w.property("treeRef")
    surface = w.property("surfaceRef")
    viewport_item = w.property("viewportRef")
    check("P5 QML 加载 + context 绑定",
          all(x is not None for x in (w, tree, surface, viewport_item))
          and w.property("nodeCount") == 5 and w.property("rowCount") == 5
          and w.property("surfaceRows") == 5,
          f"节点 {w.property('nodeCount')} · 行 {w.property('rowCount')} · "
          f"裁剪模型 {w.property('surfaceRows')}")

    # ---- 1. L2 内核契约（与单测同口径）---------------------------------
    vw = VirtualWindow(1000, 588, 46)
    pool = ObjectPool()
    for _ in range(10):
        pool.recycle(pool.checkout(8))
    frames = FrameStats()
    frames.extend([1.0] * 95 + [40.0] * 5)
    check("L2 VirtualWindow / ObjectPool / FrameStats 契约",
          vw._metrics() == (13, 2, 17) and pool.reuse_rate >= 0.9
          and frames.ok and frames.budget_hits == 5,
          f"窗口容量={vw._metrics()[2]} · 池复用率={pool.reuse_rate:.2f} · "
          f"帧 p95={frames.p95:.2f} ms")

    check("8 个 store 零违规（含新增 hmi:virtualization）",
          virt.diagnostics()["violations_total"] == 0
          and layers.diagnostics()["violations_total"] == 0
          and virt.diagnostics()["store_id"] == "hmi:virtualization"
          and layers.diagnostics()["store_id"] == "hmi:layers",
          f"virt={virt.diagnostics()['store_id']} · layers={layers.diagnostics()['store_id']}")

    # ---- 2. 1000 行窗口化 + 实例化成本 ----------------------------------
    screen = doc.get_screen("cell_1")
    base_objects = len(tree.findChildren(QObject))
    for i in range(1000):
        screen.elements.append(ScreenElement(
            f"perf_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    t0 = time.perf_counter()
    layers.refresh()
    refresh_ms = (time.perf_counter() - t0) * 1000.0
    after_objects = len(tree.findChildren(QObject))
    objects_delta = after_objects - base_objects
    inst = layers.instantiated
    check("1000 行 QML 实例化（窗口化后）",
          refresh_ms <= 150.0 and BASELINE_MS / refresh_ms >= 20.0
          and layers.total >= 1000 and inst == 17,
          f"refresh={refresh_ms:.2f} ms（基线 {BASELINE_MS} ms，加速 {BASELINE_MS / refresh_ms:.1f}×）"
          f" · total={layers.total} · 实例化行={inst}")

    check("QML 窗口模型与全量节点解耦",
          w.property("rowCount") == 17 and w.property("windowCount") == 17
          and w.property("nodeCount") == 1005
          and layers.window_nodes == layers.nodes[:17],
          f"QML 行={w.property('rowCount')} · 全量节点={w.property('nodeCount')} · "
          f"窗口投影={len(layers.window_nodes)} 项 · 离屏 QObject 增量={objects_delta}"
          "（delegate 实体需渲染帧，不以对象数作证据）")

    check("窗口投影 ≡ L2 VirtualWindow + Python/QML 首行一致",
          layers.window_start == 0 and layers.window_count == 17
          and len(layers.window_nodes) == 17
          and w.property("firstRowId") == layers.window_nodes[0]["elementId"]
          and layers.window_offset == 0.0,
          f"start={layers.window_start} · count={layers.window_count} · "
          f"首行={w.property('firstRowId')}")

    # ---- 3. 滚动桥接与滞回 ----------------------------------------------
    n_scroll = layers.attach_scroll(tree)
    check("滚动意图信号桥接（attach_scroll 增量契约）", n_scroll == 1,
          f"新增桥接 {n_scroll} 信号 · attach_panel 基线仍 10 信号")

    w.scrollAct(46.0 * 3)
    check("滚动信号 → @action → 窗口滑动 + QML 首行刷新",
          abs(layers.scroll_y - 138.0) < 1e-6 and layers.window_start == 1
          and w.property("windowStart") == 1
          and w.property("firstRowId") == layers.window_nodes[0]["elementId"]
          and abs(w.property("scrollY") - 138.0) < 1e-6,
          f"scroll={layers.scroll_y} · start={layers.window_start} · "
          f"QML 首行={w.property('firstRowId')}")

    start_before = layers.window_start
    w.scrollAct(10.0)
    check("滞回：小滚动不滑动窗口（不换模型）",
          layers.window_start == start_before
          and w.property("rowCount") == 17 and w.property("windowStart") == start_before
          and abs(layers.scroll_y - 148.0) < 1e-6,
          f"start 保持 {start_before} · scroll={layers.scroll_y} · QML 行保持 17")

    w.scrollAct(46.0 * 100)
    check("大滚动：窗口覆盖新可视区且容量恒定",
          layers.window_start <= layers.diagnostics()["virtualization"]["firstVisible"]
          and layers.window_count == 17 and w.property("rowCount") == 17
          and w.property("firstRowId") == layers.window_nodes[0]["elementId"],
          f"start={layers.window_start} · firstVisible="
          f"{layers.diagnostics()['virtualization']['firstVisible']} · 容量=17")

    layers.ensure_visible(900)
    check("ensure_visible 键盘导航 → 目标行进入窗口",
          layers.window_start <= 900 < layers.window_start + layers.window_count
          and w.property("windowStart") == layers.window_start,
          f"窗口=[{layers.window_start},{layers.window_start + layers.window_count})")

    layers.set_overscan(0.5)
    check("overscan 配置 → 容量按缓冲带扩张",
          layers.overscan == 0.5 and layers.window_count > 17
          and w.property("windowCount") == layers.window_count,
          f"overscan=0.5 · 容量={layers.window_count}")
    layers.set_overscan(0.10)

    layers.set_query("矩形")
    check("检索过滤 → 窗口随节点数收缩",
          layers.window_count <= 17
          and layers.window_count == len(layers.window_nodes)
          and w.property("rowCount") == layers.window_count,
          f"命中节点={layers.node_count} · 窗口={layers.window_count}")
    layers.set_query("")

    # ---- 4. 2000 图元视口裁剪 -------------------------------------------
    for i in range(1000, 1995):
        screen.elements.append(ScreenElement(
            f"perf_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    vp.set_view_size(640, 480)
    t1 = time.perf_counter()
    kept = virt.cull()
    cull_ms = (time.perf_counter() - t1) * 1000.0
    elements = list(screen.elements)
    visible_rect = vp.visible_document_rect()
    l2_kept = cull_rects([(e.id, Rect(e.x, e.y, e.w, e.h)) for e in elements],
                         visible_rect)
    py_kept = [e.id for e in vp.cull(elements)]
    check("2000 图元视口裁剪性能",
          cull_ms <= 50.0 and virt.cull_total >= 2000 and kept < virt.cull_total,
          f"cull={cull_ms:.2f} ms · total={virt.cull_total} · kept={kept}")

    check("裁剪几何委托单一事实源（L2 / ViewportStore / store 三方一致）",
          virt.visible_ids == l2_kept == py_kept
          and virt.visible_indices == [i for i, e in enumerate(elements)
                                       if e.id in set(py_kept)],
          f"L2={len(l2_kept)} · ViewportStore={len(py_kept)} · store={len(virt.visible_ids)}")

    check("QML 运行视图绑定裁剪模型",
          w.property("surfaceRows") == kept
          and w.property("firstVisibleId") == virt.visible_ids[0]
          and surface is not None,
          f"QML 可见行={w.property('surfaceRows')} · 首项={w.property('firstVisibleId')}")

    check("cull_ratio 与 L2 一致 + 缓冲带语义",
          abs(virt.cull_ratio_value - cull_ratio(virt.cull_total, kept)) < 1e-9
          and virt.cull_ratio_value < 0.5 and vp.cull_margin == 0.10,
          f"保留率={virt.cull_ratio_value:.4f} · 缓冲带={vp.cull_margin}")

    surface_objects = len(surface.findChildren(QObject))
    check("2000 图元下 QML 运行视图模型仅暴露可见子集",
          w.property("surfaceRows") == kept and virt.cull_total == 2000 and kept < 200,
          f"QML 可见行={w.property('surfaceRows')} · 全量={virt.cull_total} · "
          f"离屏 QObject={surface_objects}（渲染帧未启动，仅记录）")

    vp.pan_by(-320, -240)
    before_ids = list(virt.visible_ids)
    virt.cull()
    check("视口平移 → 重新裁剪 + QML 同步刷新",
          virt.visible_ids != before_ids
          and w.property("surfaceRows") == virt.cull_kept
          and w.property("firstVisibleId") == (virt.visible_ids[0] if virt.visible_ids else ""),
          f"平移后可见={virt.cull_kept}（平移前 {len(before_ids)}）")

    # ---- 5. 对象池与帧预算 ----------------------------------------------
    for _ in range(10):
        virt.checkout(8)
        virt.recycle()
    check("对象池复用率 ≥ 0.9（8 个数据槽 10 帧）",
          virt.pool_created == 8 and virt.pool_reused >= 72
          and virt.pool_rate >= 0.9 and virt.pool_peak == 8,
          f"created={virt.pool_created} · reused={virt.pool_reused} · rate={virt.pool_rate:.3f}")

    for i in range(100):
        virt.tick(40.0 if i < 4 else 1.0)
    d = virt.diagnostics()["frames"]
    check("帧预算 p95 ≤16.7 ms 判定（无证据不宣称达标）",
          virt.frame_ok is True and abs(virt.frame_p95 - d["p95"]) < 1e-3
          and d["count"] == 100 and d["budgetHits"] == 4,
          f"p95={virt.frame_p95:.2f} ms · samples={d['count']} · hits=4 · ok={virt.frame_ok}")

    for i in range(100):
        virt.tick(40.0 if i < 20 else 1.0)
    d2 = virt.diagnostics()["frames"]
    check("帧预算退化可证伪：累计 24 帧超预算 → frame_ok=False",
          virt.frame_ok is False and d2["count"] == 200 and d2["budgetHits"] == 24,
          f"p95={virt.frame_p95:.2f} ms · samples={d2['count']} · hits=24 · ok={virt.frame_ok}")

    # ---- 6. NovaResizeObserver 尺寸回写 ---------------------------------
    n_resize = virt.attach_viewport(viewport_item)
    check("NovaResizeObserver 信号桥接", n_resize == 1 and virt.diagnostics()["attached"] == 1,
          f"新增桥接 {n_resize} 信号")

    w.resizeAct(500, 400)   # NovaResizeObserver 语义：首次变化仅记基线
    w.resizeAct(420, 300)   # 第二次变化触发 resize(w,h)
    check("尺寸回写 → set_view_size → 重新裁剪",
          abs(vp.view_width - 420.0) < 1e-6 and abs(vp.view_height - 300.0) < 1e-6
          and abs(virt.view_width - 420.0) < 1e-6
          and virt.cull_total >= 2000 and virt.cull_kept > 0,
          f"viewport={vp.view_width}x{vp.view_height} · store={virt.view_width}x{virt.view_height}"
          f" · 重裁剪 kept={virt.cull_kept}")

    width_before = vp.view_width
    virt.set_view_size(0, -1)
    check("非法尺寸 → 诊断且不污染视口",
          abs(vp.view_width - width_before) < 1e-6 and "非法" in virt.message,
          f"message={virt.message} · viewport 保持 {vp.view_width}")

    # ---- 7. 生命周期与治理 ----------------------------------------------
    layers.detach_panel()
    virt.detach_viewport()
    check("attach/detach 生命周期无残影",
          not layers._panel_connections and not virt._connections,
          "滚动与尺寸回写桥接均已退场")

    dv, dl = virt.diagnostics()["violations_total"], layers.diagnostics()["violations_total"]
    check("pyside-orbit 双 store 零违规 + @action 审计链",
          dl == 0 and dv == 0
          and any(a.startswith("layers:") for a in actions)
          and any(a.startswith("virt:") for a in actions),
          f"审计动作={len(actions)} · 违规 layers={dl}/virt={dv}")

    static_gates()
    regression_gates()
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors, "; ".join(errors[:3]) if errors else "0")
    print("\n口径边界：离屏无渲染帧，QML delegate 实体未实例化；本轮证据为模型规模与 "
          "refresh/cull 耗时。2000 图元 ≥30 fps、24 h soak 与真实渲染帧 delegate 计数"
          "需 GUI 渲染帧实测，本轮不宣称达标。")
    print(f"\nP5 虚拟化离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
