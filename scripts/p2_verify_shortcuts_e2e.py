# scripts/p2_verify_shortcuts_e2e.py
"""P2 收官离屏实跑门禁：快捷键全覆盖 + 从空白工程拖出电解槽画面端到端验收。

链路：QML 键盘/面板信号 → Python @action → L2 core.shortcuts 解析 →
跨 store 分发 → 共享 CommandStack 最小补丁命令 → NovaStore 单向绑定 → QML 刷新。

验收标准（方案 §8 的 P2 出口条件）：
1. 快捷键全覆盖：§6.1 明确列举的按键与 2 种指针手势全部落地且实测可触发；
   命令面板覆盖当前已实现的全部菜单/工具条动作（62 个 / 8 分组）。
2. 从空白工程拖出完整电解槽画面：5 次完整拖放链路 + 检查器几何/属性/绑定对齐，
   与参考工程 ``cell_1_full.json`` 的 cell_1 画面语义一致。
3. 保存/重载一致；Ctrl+Z/Y 全量撤销重做 100% 可逆（回到空白、再回到最终快照）。
4. qmllint 零诊断、QML 运行时 ERROR 0、冻结面零漂移、各 store 零违规。
退出码 0 全通过。
"""
from __future__ import annotations

import copy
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
    ACTION_CATALOG, ACTION_CATEGORIES, CommandPalette, CommandStack,
    InspectorController, LayerController, ProjectDocument, ScreenTabController,
    ShortcutMap,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.runtime import (  # noqa: E402
    InspectorStore, LayerStore, LibraryStore, ScreenTabsStore, SelectionStore,
    ShortcutStore, ViewportStore,
)
from pyside_hmi.runtime.shortcut_store import _DISPATCH  # noqa: E402
from pyside_hmi.symbols import builtin_registry  # noqa: E402

MESSAGES: list[str] = []
FAILURES: list[str] = []
SAVE_PATH = Path(os.environ.get("TMP", os.environ.get("TEMP", "."))) / "nova_hmi_p2_e2e.hmi.json"


def handler(_mode, _ctx, message: str) -> None:
    MESSAGES.append(message)


def check(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


WRAPPER_QML = """
import QtQuick
import Nova.HMI.Studio
Item {
    id: root
    width: 1440; height: 820
    property var handlerRef: handler
    property var paletteRef: palette
    property var libraryRef: libPanel
    property var inspectorRef: inspPanel
    property var treeRef: treePanel
    property var barRef: tabBar
    property var ghostRef: ghost
    readonly property bool paletteOpen: palette.open
    readonly property int paletteResults: palette.resultCount
    readonly property string paletteQuery: palette.query
    readonly property string paletteMessage: palette.message
    readonly property string chord: palette.activeChord
    readonly property int firstResultCount: palette.results.length

    function keyAct(c) { handler.emitKey(c) }
    function zoomAct(f, x, y) { handler.emitZoom(f, x, y) }
    function panAct(dx, dy) { handler.emitPan(dx, dy) }
    function queryAct(q) { palette.paletteQueryChanged(q) }
    function triggerAct(id) { palette.actionTriggered(id) }
    function closeAct() { palette.paletteClosed() }

    StudioShortcutHandler { id: handler; anchors.fill: parent; focus: true }
    SymbolLibraryPanel { id: libPanel; x: 0; y: 0; width: 260; height: 820; library: hmiLibrary }
    ScreenTabBar { id: tabBar; x: 260; y: 0; width: 700; height: 96; screens: hmiScreens }
    DropGhost { id: ghost; x: 260; y: 96; width: 700; height: 724; library: hmiLibrary }
    LayerTreePanel { id: treePanel; x: 960; y: 0; width: 240; height: 420; layers: hmiLayers }
    PropertyInspector { id: inspPanel; x: 960; y: 420; width: 240; height: 400; inspector: hmiInspector }
    CommandPalette { id: palette; x: 470; y: 140; width: 500; height: 580; shortcuts: hmiShortcuts }
}
""".encode("utf-8")


def blank_document(ref: dict) -> ProjectDocument:
    """与参考工程同 manifest/变量/连接，但画面为空（P2 验收起点）。"""
    return ProjectDocument.from_dict({
        "schemaVersion": "1.0.0",
        "manifest": ref["manifest"],
        "connections": ref["connections"],
        "symbolTypes": ref["symbolTypes"],
        "variables": ref["variables"],
        "alarms": [],
        "screens": [{"id": "cell_1", "name": "1# 电解槽", "kind": "base",
                     "grid": {"size": 10, "visible": True, "snap": True},
                     "elements": []}],
    })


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
    check("Studio Dogfooding 静态",
          not hex_hits and bare == 0 and tokens >= 8 and reuse >= 6 and nova_controls >= 2,
          f"{len(texts)} 组件 · hex={len(hex_hits)} · bare={bare} · Nova 令牌={tokens} · "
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


def align_element(sel: SelectionStore, insp: InspectorStore,
                  eid: str, target: dict) -> int:
    """用检查器 @action 把拖入元素对齐到参考语义；返回提交命令数（按返回值粗计）。

    检查器是「选中即联动」：set_field / set_binding 作用于当前选中元素，
    故对齐每个元素前必须先经 SelectionStore.select 选中它（真实交互语义）。
    """
    sel.select([eid])
    el = insp._require_controller()._element("cell_1", eid)
    n = 0
    for key in ("x", "y", "w", "h", "z"):
        if el.geometry[key] != target[key]:
            insp.set_field("geometry." + key, target[key])
            n += 1
    for key, value in target.get("props", {}).items():
        insp.set_field("props." + key, value)
        n += 1
    for prop, var_id in target.get("bindings", {}).items():
        insp.set_binding(prop, var_id)
        n += 1
    return n


def main() -> int:
    qInstallMessageHandler(handler)
    app = QGuiApplication(sys.argv[:1])
    engine = QQmlEngine()
    init_hmi(engine)

    ref = json.loads((ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
                     .read_text(encoding="utf-8"))
    ref_elements = copy.deepcopy(ref["screens"][1]["elements"])
    reg = builtin_registry()
    doc = blank_document(ref)
    stack = CommandStack(doc)
    vp = ViewportStore()
    vp.sync_from_document(doc, fit=False)
    sel = SelectionStore().bind(doc, reg, vp, controller=SelectionController(doc, reg, stack))
    lib = LibraryStore().bind(doc, reg, vp, sel, stack=stack)
    insp = InspectorStore().bind(doc, reg, sel, controller=InspectorController(doc, reg, stack))
    layers = LayerStore().bind(doc, reg, sel, vp, stack=stack,
                               controller=LayerController(doc, reg, stack))
    tabs = ScreenTabsStore().bind(doc, reg, vp, sel, stack=stack,
                                  controller=ScreenTabController(doc, reg, stack),
                                  layers=layers, inspector=insp, library=lib)
    sc = ShortcutStore().bind(doc, reg, stack=stack, viewport=vp, selection=sel,
                              library=lib, inspector=insp, layers=layers,
                              screens=tabs, save_path=str(SAVE_PATH))
    ctx = engine.rootContext()
    for name, obj in (("hmiViewport", vp), ("hmiSelection", sel), ("hmiLibrary", lib),
                      ("hmiInspector", insp), ("hmiLayers", layers),
                      ("hmiScreens", tabs), ("hmiShortcuts", sc)):
        ctx.setContextProperty(name, obj)

    actions: list[str] = []
    sc.on_action(lambda c: actions.append(c.name))
    blank_snapshot = copy.deepcopy(doc.to_dict())

    # ---- 1. L2 目录与快捷键覆盖（静态契约）--------------------------------
    smap = ShortcutMap()
    cat = CommandPalette()
    diag = smap.diagnostics()
    check("动作目录完整性与 chord 零冲突",
          len(ACTION_CATALOG) == diag["actions"] == cat.diagnostics()["actions"]
          and diag["categories"] == len(ACTION_CATEGORIES)
          and diag["bindings"] >= 30 and diag["gestures"] == 2
          and len(_DISPATCH) == len({a.target for a in ACTION_CATALOG}),
          f"{diag['actions']} 动作 / {diag['bindings']} 绑定 / 8 分组 / "
          f"{diag['gestures']} 手势 / {len(_DISPATCH)} 分发器")
    labels = {label for a in ACTION_CATALOG for label in smap.labels(a.id)}
    spec = ("Ctrl+K", "G", "Ctrl+D", "Up", "Down", "Left", "Right", "Tab",
            "Ctrl+Z", "Ctrl+Y", "F5", "Ctrl+S", "Ctrl+N", "Delete", "Ctrl+A",
            "Escape", "Ctrl+0", "Ctrl+=", "Ctrl+-", "Shift+G", "Ctrl+Shift+D",
            "Ctrl+W", "Ctrl+Tab", "F1", "F7")
    check("§6.1 快捷键全覆盖", all(k in labels for k in spec),
          f"{len(spec)} 组按键全部落地 · 缺 {[k for k in spec if k not in labels]}")

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("P2 收官 Studio 全组件 QML 加载", False,
              "; ".join(e.toString() for e in comp.errors()))
        return 1
    w = comp.create()
    bridges = (sc.attach_handler(w.property("handlerRef"), w.property("paletteRef")),
               lib.attach_panel(w.property("libraryRef")),
               insp.attach_panel(w.property("inspectorRef")),
               layers.attach_panel(w.property("treeRef")),
               tabs.attach_panel(w.property("barRef")))
    check("7 组件 QML 加载 + 全信号桥接",
          w is not None and bridges == (6, 9, 4, 10, 9)
          and all(w.property(k) is not None for k in
                  ("handlerRef", "paletteRef", "libraryRef", "inspectorRef",
                   "treeRef", "barRef", "ghostRef")),
          f"handler/palette={bridges[0]} · library={bridges[1]} · inspector={bridges[2]} "
          f"· layers={bridges[3]} · screens={bridges[4]}")

    # ---- 2. 命令面板与快捷键（段 A：空白工程上的交互覆盖）------------------
    w.keyAct("Ctrl+K")
    check("Ctrl+K → 命令面板打开（QML 信号 → @action）",
          sc.palette_open and w.property("paletteOpen") is True
          and w.property("paletteResults") == len(ACTION_CATALOG)
          and sc.last_action == "file.command_palette",
          f"results={w.property('paletteResults')} · last={sc.last_action}")
    w.queryAct("cx")
    check("命令面板拼音检索 cx → 撤销",
          sc.query == "cx" and sc.result_count == 1
          and w.property("firstResultCount") == 1
          and sc.results[0]["id"] == "edit.undo",
          f"results={[r['id'] for r in sc.results]}")
    w.triggerAct("edit.undo")
    check("when 上下文守卫：空白工程撤销被拒",
          stack.undo_depth == 0 and "当前不可用" in sc.message,
          f"message={sc.message[:50]}")
    w.queryAct("")
    w.keyAct("Ctrl+K")
    check("Ctrl+K 再次 → 命令面板关闭（toggle）", not sc.palette_open,
          f"palette_open={sc.palette_open}")

    w.keyAct("G")
    check("G → 网格关闭且落点吸附同步", not sc.grid_on and lib._grid_size == 0.0,
          f"grid_on={sc.grid_on} · gridSize={lib._grid_size}")
    w.keyAct("G")
    w.keyAct("Shift+G")
    check("Shift+G → 智能吸附开关", not sc.snap_on, f"snap_on={sc.snap_on}")
    w.keyAct("Shift+G")
    w.keyAct("F5")
    check("F5 → 设计/预览切换", vp.mode == "preview", f"mode={vp.mode}")
    w.keyAct("F5")
    z0 = vp.zoom
    w.keyAct("Ctrl+=")
    check("Ctrl+= → 放大", vp.zoom > z0, f"zoom {z0} → {vp.zoom}")
    w.keyAct("Ctrl+-")
    check("Ctrl+- → 缩小还原", abs(vp.zoom - z0) < 1e-9, f"zoom={vp.zoom}")
    w.zoomAct(1.2, 320, 240)
    check("Ctrl+滚轮手势 → 锚点缩放", abs(vp.zoom - 1.2) < 1e-9,
          f"zoom={vp.zoom}")
    o0 = (vp.offset_x, vp.offset_y)
    w.panAct(24, -12)
    check("Space+拖拽手势 → 平移", (vp.offset_x, vp.offset_y) != o0,
          f"offset {o0} → {(vp.offset_x, vp.offset_y)}")
    w.keyAct("Ctrl+0")
    w.keyAct("F1")
    check("F1 快捷键速查回执保留", "快捷键速查" in sc.message, f"message={sc.message[:50]}")
    w.keyAct("F7")
    check("F7 一致性检查（空白工程自洽）", "0 个错误" in sc.message,
          f"message={sc.message[:50]}")
    vp.reset_view()  # 视图态复位（不经命令栈），保证段 B 视图坐标 == 文档坐标
    check("视图态复位 → 缩放/偏移还原", vp.zoom == 1.0 and vp.offset_x == 0.0,
          f"zoom={vp.zoom} · offset=({vp.offset_x},{vp.offset_y})")

    n0 = len(doc.screens)
    w.keyAct("Ctrl+N")
    check("Ctrl+N → 新建画面并激活",
          len(doc.screens) == n0 + 1 and tabs.active_id == "screen_1"
          and vp.active_screen == "screen_1",
          f"screens={[s.id for s in doc.screens]} · active={tabs.active_id}")
    w.keyAct("Ctrl+Shift+D")
    check("Ctrl+Shift+D → 复制画面（关闭引用护栏就绪）",
          len(doc.screens) == n0 + 2 and tabs.last_created != "",
          f"screens={[s.id for s in doc.screens]}")
    active_before = tabs.active_id
    w.keyAct("Ctrl+Tab")
    check("Ctrl+Tab → 下一画面（循环到首画面）",
          tabs.active_id != active_before and vp.active_screen == tabs.active_id,
          f"{active_before} → {tabs.active_id}")
    w.keyAct("Ctrl+Shift+Tab")
    w.keyAct("Ctrl+W")
    check("Ctrl+W → 关闭当前画面并回写视口",
          len(doc.screens) == n0 + 1
          and doc.get_screen(tabs.active_id) is not None,
          f"screens={[s.id for s in doc.screens]} · active={tabs.active_id}")
    w.keyAct("Ctrl+1")
    check("Ctrl+1 → 激活首个画面 cell_1", tabs.active_id == "cell_1"
          and vp.active_screen == "cell_1", f"active={tabs.active_id}")

    # ---- 3. 段 B：从空白工程拖出完整电解槽画面 ---------------------------
    # 其中一个图元由命令面板动作触发，其余经 ShortcutStore.place_symbol 完整拖放链路
    w.keyAct("Ctrl+K")
    w.queryAct("yibiao")
    w.triggerAct("symbol.place_gauge")
    gauge_from_palette = lib.last_dropped
    check("命令面板动作 → 完整拖放链路放置仪表",
          gauge_from_palette != "" and doc.get_element("cell_1", gauge_from_palette) is not None
          and lib._require_controller().stack is stack,
          f"id={gauge_from_palette} · ghosts 清空={lib.ghost == {}}")
    w.closeAct()

    placed: dict[str, str] = {"industry.hmi_gauge": gauge_from_palette}
    for target in ref_elements:
        tid = target["typeId"]
        if tid in placed:
            continue
        cx = target["x"] + target["w"] / 2.0
        cy = target["y"] + target["h"] / 2.0
        placed[tid] = sc.place_symbol(tid, cx, cy)
    check("5 次完整拖放链路 → 5 个图元入画",
          len(doc.get_screen("cell_1").elements) == 5
          and all(eid for eid in placed.values())
          and set(placed) == {e["typeId"] for e in ref_elements}
          and doc.errors(reg) == [],
          f"ids={list(placed.values())} · errors={len(doc.errors(reg))}")

    edits = 0
    for target in ref_elements:
        edits += align_element(sel, insp, placed[target["typeId"]], target)
    check("检查器 @action 对齐几何/属性/绑定",
          edits >= 25 and doc.errors(reg) == [],
          f"{edits} 次字段/绑定提交 · errors=0")

    semantic = []
    for target in ref_elements:
        el = doc.get_element("cell_1", placed[target["typeId"]])
        semantic.append(
            el is not None
            and el.typeId == target["typeId"]
            and all(el.geometry[k] == target[k] for k in ("x", "y", "w", "h", "z"))
            and el.props == target.get("props", {})
            and el.bindings == target.get("bindings", {}))
    check("重建画面语义与参考工程 cell_1 一致",
          all(semantic) and len(semantic) == 5 and doc.errors(reg) == [],
          f"{sum(semantic)}/5 元素 · 几何/props/bindings 逐项对齐 · errors=0")

    # ---- 4. 需选中快捷键（段 B 续，全部进入共享命令栈）--------------------
    w.keyAct("Ctrl+A")
    check("Ctrl+A → 全选 5 个图元", len(sel.selected_ids) == 5,
          f"selected={len(sel.selected_ids)}")
    before = list(sel.selected_ids)
    w.keyAct("Tab")
    check("Tab → 遍历选中", list(sel.selected_ids) != before,
          f"{before[0]} → {list(sel.selected_ids)[0]}")
    el = doc.get_element("cell_1", list(sel.selected_ids)[0])
    y0 = el.y
    w.keyAct("Up")
    check("↑ → 方向键微调（经 CommandStack）", el.y < y0,
          f"y {y0} → {el.y} · undoDepth={stack.undo_depth}")
    w.keyAct("Down")
    n_before = len(doc.get_screen("cell_1").elements)
    w.keyAct("Ctrl+D")
    check("Ctrl+D → 偏移复制（一次命令）",
          len(doc.get_screen("cell_1").elements) == n_before + 1
          and len(sel.selected_ids) == 1,
          f"elements={len(doc.get_screen('cell_1').elements)}")
    w.keyAct("Delete")
    check("Delete → 删除选中（一次命令）",
          len(doc.get_screen("cell_1").elements) == n_before,
          f"elements={len(doc.get_screen('cell_1').elements)}")

    # ---- 5. 保存/重载 + 全量 Ctrl+Z/Y 100% 可逆 --------------------------
    w.keyAct("Ctrl+S")
    loaded = ProjectDocument.load(SAVE_PATH)
    check("Ctrl+S 保存 / 重载一致",
          loaded.to_dict() == doc.to_dict() and SAVE_PATH.exists()
          and doc.errors(reg) == [],
          f"{SAVE_PATH.name} · screens={len(loaded.screens)} · errors=0")
    final_snapshot = copy.deepcopy(doc.to_dict())
    depth = stack.undo_depth
    check("共享命令栈深度覆盖全链路", 20 <= depth < stack.max_depth,
          f"undoDepth={depth} · maxDepth={stack.max_depth}")

    t0 = time.perf_counter()
    for _ in range(depth):
        w.keyAct("Ctrl+Z")
    undo_ms = (time.perf_counter() - t0) * 1000.0
    check("全量 Ctrl+Z → 回到空白工程",
          doc.to_dict() == blank_snapshot
          and [s.id for s in doc.screens] == ["cell_1"]
          and len(doc.get_screen("cell_1").elements) == 0
          and doc.errors(reg) == [],
          f"{undo_ms:.1f} ms · screens={[s.id for s in doc.screens]} · elements=0")
    t1 = time.perf_counter()
    for _ in range(depth):
        w.keyAct("Ctrl+Y")
    redo_ms = (time.perf_counter() - t1) * 1000.0
    check("全量 Ctrl+Y → 最终快照一致（100% 可逆）",
          doc.to_dict() == final_snapshot
          and ProjectDocument.from_dict(doc.to_dict()).to_dict() == final_snapshot
          and doc.errors(reg) == []
          and doc.get_screen(tabs.active_id) is not None,
          f"{redo_ms:.1f} ms · screens={[s.id for s in doc.screens]} · errors=0")

    # ---- 6. 全目录分发可达性 + 性能 --------------------------------------
    # 探针会执行 file.save 等动作，隔离到独立临时路径，避免覆盖第 5 段验收产物
    sc._save_path = str(SAVE_PATH.with_suffix(".probe.hmi.json"))
    t2 = time.perf_counter()
    hard = []
    for action in ACTION_CATALOG:
        sc.run_action(action.id)
        if any(flag in sc.message for flag in ("未接入分发器", "未知动作", "执行被拒绝")):
            hard.append((action.id, sc.message))
    dispatch_ms = (time.perf_counter() - t2) * 1000.0
    check("62 动作全目录分发可达（无硬失败）", not hard,
          f"{dispatch_ms:.1f} ms · hard failures={hard[:2]}")
    # 注：上一步为可达性探针，会继续编辑文档；可逆性结论已在第 5 段以最终快照坐实。

    # ---- 7. orbit 视图态、冻结面、静态与运行时 ---------------------------
    d = sc.diagnostics()
    check("pyside-orbit ShortcutStore 零违规 + 共享栈",
          d["violations_total"] == 0 and d["store_id"] == "hmi:shortcuts"
          and d["subscribed"] == 2 and d["actions"] == len(ACTION_CATALOG)
          and d["dispatched"] == len(_DISPATCH)
          and all(s.diagnostics()["violations_total"] == 0
                  for s in (vp, sel, lib, insp, layers, tabs)),
          f"store={d['store_id']} · actions={d['actions']} · subscribed={d['subscribed']} "
          f"· @action 审计={len(actions)}")

    sc.detach_handler()
    lib.detach_panel()
    insp.detach_panel()
    layers.detach_panel()
    tabs.detach_panel()
    check("attach/detach 生命周期无残影",
          not sc._connections and not lib._panel_connections
          and not insp._panel_connections and not layers._panel_connections
          and not tabs._panel_connections,
          "7 组件全部退场，无悬挂信号连接")

    static_dogfooding()
    api_freeze(reg)
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m or "TypeError" in m]
    check("QML 运行时 ERROR 零", not errors,
          "; ".join(errors[:3])[:220] if errors else f"0（共 {len(MESSAGES)} 条消息）")
    print(f"\nP2 收官离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
