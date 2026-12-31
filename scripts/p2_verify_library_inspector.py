# scripts/p2_verify_library_inspector.py
"""P2 阶段一离屏实跑门禁：图元库拖拽 + 属性检查器 × pyside-orbit × QML。

验证链路：QML 面板信号 → Python @action 受控写 → L2 规划/字段内核 →
共享 CommandStack 最小补丁命令 → NovaStore 单向绑定 → QML 卡片/分组/虚影刷新。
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

from PySide6.QtCore import QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
QML_ROOT = SRC / "pyside_hmi" / "qml"
NOVA_QML = ROOT.parent / "pyside-nova" / "src" / "pyside_nova" / "qml"
sys.path.insert(0, str(SRC))

from pyside_hmi import init_hmi  # noqa: E402
from pyside_hmi.core import (  # noqa: E402
    CommandStack,
    InspectorController,
    ProjectDocument,
    ScreenElement,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.runtime import (  # noqa: E402
    InspectorStore, LibraryStore, SelectionStore, ViewportStore,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402

MESSAGES: list[str] = []
FAILURES: list[str] = []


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
import Nova.Services
Item {
    id: root
    width: 1280
    height: 720
    property var panelRef: panel
    property var inspectorRef: insp
    property var ghostRef: ghost
    property var viewportRef: vp
    readonly property int cardCount: panel.items.length
    readonly property int groupCount: insp.groups.length
    readonly property int fieldCount: insp.fieldList.length
    readonly property string inspectorTitle: insp.title
    readonly property bool ghostActive: ghost.active
    readonly property bool ghostValid: ghost.valid
    function search(q) { panel.searchChanged(q) }
    function pickKind(k) { panel.kindSelected(k) }
    function pickCategory(c) { panel.categorySelected(c) }
    function favorite(id) { panel.favoriteToggled(id) }
    function startDrag(id) { panel.dragStarted(id) }
    // 由面板局部坐标经 dropTarget(=Viewport) 映射到视图坐标后上报
    function dragFromPanel(px, py) {
        const p = panel.toDropXY(panel, px, py)
        panel.dragMoved(p.x, p.y)
        return p.x
    }
    function dropFromPanel(px, py) {
        const p = panel.toDropXY(panel, px, py)
        panel.dragDropped(p.x, p.y)
    }
    function cancelDrag() { panel.dragCancelled() }
    function activate(id) { panel.itemActivated(id) }
    function editField(name, value) { insp.fieldEdited(name, value) }
    function bindProp(prop, varId) { insp.bindingChanged(prop, varId) }
    function inspUndo() { insp.inspectorUndo() }
    function inspRedo() { insp.inspectorRedo() }

    SymbolLibraryPanel {
        id: panel
        x: 0; y: 0; width: 260; height: 720
        library: hmiLibrary
        dropTarget: vp
    }
    Viewport {
        id: vp
        x: 260; y: 0; width: 760; height: 720
        zoom: hmiViewport.zoom
        offsetX: hmiViewport.offset_x
        offsetY: hmiViewport.offset_y
        canvasWidth: hmiViewport.canvas_width
        canvasHeight: hmiViewport.canvas_height
        DropGhost {
            id: ghost
            anchors.fill: parent
            library: hmiLibrary
            zoom: vp.zoom
        }
    }
    PropertyInspector {
        id: insp
        x: 1020; y: 0; width: 260; height: 720
        inspector: hmiInspector
    }
}
""".encode("utf-8")


def static_dogfooding() -> None:
    studio = QML_ROOT / "Nova" / "HMI" / "Studio"
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(studio.glob("*.qml"))}
    code = "\n".join("\n".join(line.split("//", 1)[0] for line in t.splitlines())
                     for t in texts.values())
    hex_hits = re.findall(r'"#[0-9A-Fa-f]{6,8}"', code)
    bare = (len(re.findall(r"\bRectangle\s*\{", code))
            + len(re.findall(r"(?<!Nova)\bText\s*\{", code))
            + (1 if "QtQuick.Layouts" in code else 0))
    tokens = len(re.findall(r"Nova(?:Theme|Motion)\.[A-Za-z_]+", code))
    reuse = len(re.findall(r"Hmi\.Hmi(?:Rect|Line|Text)\s*\{", code))
    nova_controls = len(re.findall(r"\bNova(?:Input|Select)\s*\{", code))
    check("P2 Studio Dogfooding 静态",
          not hex_hits and bare == 0 and tokens >= 8 and reuse >= 6 and nova_controls >= 2,
          f"3 组件 · hex={len(hex_hits)} · bare={bare} · Nova 令牌={tokens} · "
          f"自研图元={reuse} · Nova.Controls 输入控件={nova_controls}")

    qmllint = Path(sys.executable).parent / "Scripts" / "pyside6-qmllint.exe"
    files = sorted((QML_ROOT / "Nova" / "HMI").rglob("*.qml"))
    proc = subprocess.run([str(qmllint), "-I", str(QML_ROOT), "-I", str(NOVA_QML)]
                          + [str(f) for f in files],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    diag = (proc.stdout + proc.stderr).strip()
    check("HMI 全量 qmllint 零诊断", proc.returncode == 0 and not diag,
          f"检查 {len(files)} 文件 · 诊断 {len(diag.splitlines())} 行")


def api_freeze(reg) -> None:
    snap = reg.api_snapshot()
    baseline = json.loads((ROOT / "api" / "hmi-api-1.0.0.json").read_text(encoding="utf-8"))
    check("hmi-api 冻结面零漂移",
          snap["fingerprint"] == baseline.get("fingerprint")
          and len(snap["types"]) == len(baseline.get("types", {})),
          f"{len(snap['types'])} 类型 · {snap['fingerprint']} = {baseline.get('fingerprint')}")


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
    lib = LibraryStore().bind(doc, reg, vp, sel, stack=stack)
    insp = InspectorStore().bind(doc, reg, sel,
                                 controller=InspectorController(doc, reg, stack))
    ctx = engine.rootContext()
    ctx.setContextProperty("hmiViewport", vp)
    ctx.setContextProperty("hmiSelection", sel)
    ctx.setContextProperty("hmiLibrary", lib)
    ctx.setContextProperty("hmiInspector", insp)

    actions: list[str] = []
    lib.on_action(lambda c: actions.append(f"lib:{c.name}"))
    insp.on_action(lambda c: actions.append(f"insp:{c.name}"))

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("P2 Studio QML 加载", False, "; ".join(e.toString() for e in comp.errors()))
        return 1
    wrapper = comp.create()
    panel = wrapper.property("panelRef")
    inspector = wrapper.property("inspectorRef")
    ghost = wrapper.property("ghostRef")
    check("P2 Studio QML 加载 + context 绑定",
          all(x is not None for x in (wrapper, panel, inspector, ghost))
          and wrapper.property("cardCount") == 21
          and panel.property("library") is not None,
          f"3 组件实例化 · QML 卡片 {wrapper.property('cardCount')}/21")

    n_lib = lib.attach_panel(panel)
    n_insp = insp.attach_panel(inspector)
    check("QML 信号 → @action 受控桥接", n_lib == 9 and n_insp == 4,
          f"图元库 {n_lib} 信号 · 检查器 {n_insp} 信号")

    # 1. 检索 / 分类 / 收藏（QML 信号 → store → QML 单向绑定刷新）
    wrapper.search("yxyb")
    check("拼音检索信号 → QML 卡片刷新",
          wrapper.property("cardCount") == 1 and lib.result_count == 1
          and lib.items[0]["displayName"] == "圆形仪表",
          f"query={lib.query} · 卡片 {wrapper.property('cardCount')}")
    wrapper.pickKind("Industrial")
    wrapper.search("")
    check("层级筛选信号 + 21→8 项",
          wrapper.property("cardCount") == 8 and lib.kind == "Industrial",
          f"kind={lib.kind} · 卡片 {wrapper.property('cardCount')}")
    wrapper.pickKind("")
    wrapper.search("")
    wrapper.favorite("industry.hmi_gauge")
    check("收藏切换 + 收藏夹排序",
          lib.favorites == ["industry.hmi_gauge"]
          and any(i.get("favorite") for i in lib.items),
          f"favorites={lib.favorites}")

    # 2. 拖拽虚影 + 跨面板坐标映射（面板局部 → Viewport 视图坐标 → 文档坐标）
    wrapper.startDrag("industry.hmi_gauge")
    mapped_x = wrapper.dragFromPanel(760.0, 300.0)
    check("拖放起始 + 跨面板坐标映射 + QML 虚影",
          lib.dragging and lib.drag_type_id == "industry.hmi_gauge"
          and abs(mapped_x - 500.0) < 1e-6
          and wrapper.property("ghostActive") and wrapper.property("ghostValid")
          and lib.ghost.get("x") == 420.0 and lib.ghost.get("y") == 220.0
          and doc.revision == 0,
          f"mappedX={mapped_x} · ghost=({lib.ghost.get('x')},{lib.ghost.get('y')}) · "
          f"doc.revision={doc.revision}")

    # 3. 松手提交 + 选中/检查器联动
    wrapper.dropFromPanel(760.0, 300.0)
    eid = lib.last_dropped
    el = doc.get_element("cell_1", eid)
    check("落点提交一次命令 + 选中即联动检查器",
          eid == "hmi_gauge_1" and el is not None
          and abs(el.x - 420.0) < 1e-6 and abs(el.y - 220.0) < 1e-6
          and list(sel.selected_ids) == [eid]
          and insp.element_id == eid and wrapper.property("groupCount") == 6
          and wrapper.property("fieldCount") == 24
          and stack.undo_depth == 1 and doc.errors(reg) == [],
          f"eid={eid} · doc=({el.x},{el.y}) · 分组 {wrapper.property('groupCount')} · "
          f"字段 {wrapper.property('fieldCount')} · undoDepth={stack.undo_depth}")

    # 4. 属性编辑 / 绑定（检查器信号 → 最小补丁命令 → QML values 刷新）
    wrapper.editField("props.title", "槽温表")
    wrapper.editField("geometry.x", 123.0)
    wrapper.editField("security.writeRole", "engineer")
    check("检查器字段编辑信号 → 文档 + 视图态",
          el.props.get("title") == "槽温表" and abs(el.x - 123.0) < 1e-6
          and el.security.writeRole == "engineer"
          and insp.values.get("props.title") == "槽温表"
          and insp.message == "",
          f"props={el.props} · x={el.x} · role={el.security.writeRole} · msg={insp.message}")
    wrapper.bindProp("value", "voltage")
    check("绑定槽信号 → 文档 + 检查器绑定视图",
          el.bindings == {"value": "voltage"} and insp.bindings == {"value": "voltage"},
          f"bindings={el.bindings} · insp={insp.bindings}")
    # 5. Undo/Redo 经检查器信号，共用 CommandStack
    import copy
    snapshot = copy.deepcopy(doc.to_dict())
    depth = stack.undo_depth
    wrapper.inspUndo()
    check("检查器撤销信号 → 一次回退 + QML 联动",
          stack.undo_depth == depth - 1 and el.bindings == {}
          and wrapper.property("fieldCount") == 24,
          f"undoDepth={stack.undo_depth} · bindings={el.bindings}")
    wrapper.inspRedo()
    check("检查器重做信号 → 精确还原",
          stack.undo_depth == depth and el.bindings == {"value": "voltage"},
          f"undoDepth={stack.undo_depth} · bindings={el.bindings}")
    for _ in range(stack.undo_depth):
        wrapper.inspUndo()
    check("全量撤销移除拖入图元 + 检查器空态",
          doc.get_element("cell_1", eid) is None
          and wrapper.property("groupCount") == 0,
          "拖入 + 3 次字段编辑 + 1 次绑定全部回退")
    for _ in range(depth):
        wrapper.inspRedo()
    check("全量重做与保存/重载一致",
          ProjectDocument.from_dict(doc.to_dict()).to_dict() == snapshot
          and doc.errors(reg) == [],
          f"doc.revision={doc.revision} · 快照一致 · errors=0")

    # 6. 无效落点零写入 + 双击画布中心放置
    wrapper.startDrag("basic.hmi_rect")
    wrapper.dragFromPanel(760.0, 300.0)
    wrapper.cancelDrag()
    check("取消拖拽零写入 + 虚影退场",
          not lib.dragging and lib.ghost == {} and not wrapper.property("ghostActive"),
          f"dragging={lib.dragging} · ghost={lib.ghost}")
    rev = doc.revision
    try:
        lib.begin_drag("unknown.type")
    except ValueError:
        pass
    check("未知图元禁止发起拖拽", lib.drag_type_id == "" and doc.revision == rev,
          f"reason={lib.message}")
    wrapper.activate("basic.hmi_text")
    centered = doc.get_element("cell_1", lib.last_dropped)
    check("双击激活 → 画布中心快捷放置",
          centered is not None and centered.typeId == "basic.hmi_text"
          and abs(centered.x - (1920 - 160) / 2.0) < 1e-6
          and list(sel.selected_ids) == [lib.last_dropped],
          f"id={lib.last_dropped} · x={centered.x if centered else None} · recent={lib.recent[:2]}")

    # 用带 token 字段的图元验证「颜色优先令牌」的即时诊断
    wrapper.activate("basic.hmi_rect")
    rect_id = lib.last_dropped
    wrapper.editField("props.fill", "#FF0000")
    check("裸 hex 令牌即时诊断（拒绝写入）",
          "裸 hex" in insp.message and "编辑被拒绝" in insp.message
          and doc.get_element("cell_1", rect_id).props == {}
          and doc.errors(reg) == [],
          f"message={insp.message[:70]}")
    insp.refresh()

    # 7. 大文档拖放规划性能
    screen = doc.get_screen("cell_1")
    for i in range(1000):
        screen.elements.append(ScreenElement(
            f"perf_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    t0 = time.perf_counter()
    lib.begin_drag("industry.hmi_gauge")
    lib.update_drag(500.0, 300.0)
    plan = lib._plan_at(500.0, 300.0)
    ms = (time.perf_counter() - t0) * 1000.0
    lib.cancel_drag()
    check("1000 元素拖放规划 + 信号往返性能", ms <= 50.0 and plan.valid,
          f"begin+move+plan={ms:.2f} ms (<=50) · doc errors={len(doc.errors(reg))}")

    # 8. orbit 视图态与共享栈诊断
    d_lib, d_insp = lib.diagnostics(), insp.diagnostics()
    check("pyside-orbit 双 store 零违规 + 共享 CommandStack",
          d_lib["violations_total"] == 0 and d_insp["violations_total"] == 0
          and d_lib["store_id"] == "hmi:library"
          and d_insp["store_id"] == "hmi:inspector"
          and d_insp["subscribed"]
          and d_lib["controller"]["documentRevision"] == d_insp["controller"]["documentRevision"],
          f"lib={d_lib['store_id']} · insp={d_insp['store_id']} · "
          f"actions={len(actions)} · revision={d_lib['controller']['documentRevision']}")

    lib.detach_panel()
    insp.detach_panel()
    check("attach/detach 生命周期",
          not lib._panel_connections and not insp._panel_connections,
          "退场无悬挂信号连接")

    static_dogfooding()
    api_freeze(reg)
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors, "; ".join(errors[:3]) if errors else "0")
    print(f"\nP2 阶段一离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
