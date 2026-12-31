# scripts/p3_verify_layers_screens.py
"""图层树 + 多画面标签离屏实跑门禁（用户口语「P3」；方案 §8 的 P2 阶段二）。

验证链路：QML 面板信号 → Python @action 受控写 → L2 领域内核 →
共享 CommandStack 最小补丁命令 → NovaStore 单向绑定 → QML 节点行/标签刷新；
并验证切屏编排、关闭护栏、全量撤销重做与冻结面零漂移。退出码 0 全通过。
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
    CommandStack,
    InspectorController,
    LayerController,
    ProjectDocument,
    ScreenElement,
    ScreenTabController,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.runtime import (  # noqa: E402
    InspectorStore, LayerStore, LibraryStore, ScreenTabsStore,
    SelectionStore, ViewportStore,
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
Item {
    id: root
    width: 1100
    height: 720
    property var treeRef: tree
    property var barRef: bar
    readonly property int nodeCount: tree.nodes.length
    readonly property int tabCount: bar.tabs.length
    readonly property int hiddenCount: tree.hiddenCount
    readonly property int lockedCount: tree.lockedCount
    readonly property int selectedCount: tree.selectedIds.length
    readonly property string treeScreen: tree.screenId
    readonly property string activeTab: bar.activeId
    readonly property string barMessage: bar.message
    readonly property string treeMessage: tree.message
    readonly property string firstNodeName: tree.nodes.length > 0 ? tree.nodes[0].name : ""
    readonly property string firstNodeId: tree.nodes.length > 0 ? tree.nodes[0].elementId : ""
    readonly property int firstNodeZ: tree.nodes.length > 0 ? tree.nodes[0].z : -1
    readonly property string firstTabName: bar.tabs.length > 0 ? bar.tabs[0].name : ""
    readonly property string firstTabId: bar.tabs.length > 0 ? bar.tabs[0].id : ""

    function layerSearchAct(q) { tree.layerQueryChanged(q) }
    function layerGroupAct(m) { tree.layerGroupChanged(m) }
    function layerSelectAct(id, additive) { tree.layerSelected(id, additive) }
    function layerVisibleAct(id) { tree.layerVisibilityToggled(id) }
    function layerLockAct(id) { tree.layerLockToggled(id) }
    function layerRenameAct(id, n) { tree.layerRenamed(id, n) }
    function layerReorderAct(id, a) { tree.layerReordered(id, a) }
    function layerDeleteAct(id) { tree.layerDeleted(id) }
    function layersUndoAct() { tree.layersUndo() }
    function layersRedoAct() { tree.layersRedo() }

    function tabActivateAct(id) { bar.tabActivated(id) }
    function tabCreateAct(n, k) { bar.tabCreated(n, k) }
    function tabDuplicateAct(id) { bar.tabDuplicated(id) }
    function tabCloseAct(id) { bar.tabClosed(id) }
    function tabRenameAct(id, n) { bar.tabRenamed(id, n) }
    function tabKindAct(id, k) { bar.tabKindChanged(id, k) }
    function tabMoveAct(id, i) { bar.tabMoved(id, i) }
    function screensUndoAct() { bar.screensUndo() }
    function screensRedoAct() { bar.screensRedo() }

    LayerTreePanel {
        id: tree
        x: 0; y: 0; width: 300; height: 720
        layers: hmiLayers
    }
    ScreenTabBar {
        id: bar
        x: 300; y: 0; width: 800; height: 120
        screens: hmiScreens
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
    layers = LayerStore().bind(doc, reg, sel, vp, stack=stack,
                               controller=LayerController(doc, reg, stack))
    tabs = ScreenTabsStore().bind(doc, reg, vp, sel, stack=stack,
                                  controller=ScreenTabController(doc, reg, stack),
                                  layers=layers, inspector=insp, library=lib)
    ctx = engine.rootContext()
    for name, obj in (("hmiViewport", vp), ("hmiSelection", sel), ("hmiLibrary", lib),
                      ("hmiInspector", insp), ("hmiLayers", layers), ("hmiScreens", tabs)):
        ctx.setContextProperty(name, obj)

    actions: list[str] = []
    layers.on_action(lambda c: actions.append(f"layers:{c.name}"))
    tabs.on_action(lambda c: actions.append(f"screens:{c.name}"))

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("P2 阶段二 Studio QML 加载", False,
              "; ".join(e.toString() for e in comp.errors()))
        return 1
    w = comp.create()
    tree = w.property("treeRef")
    bar = w.property("barRef")
    check("QML 加载 + context 绑定（图层树 / 标签栏）",
          all(x is not None for x in (w, tree, bar))
          and w.property("nodeCount") == 5 and w.property("tabCount") == 3
          and w.property("treeScreen") == "cell_1"
          and w.property("activeTab") == "cell_1",
          f"节点 {w.property('nodeCount')}/5 · 标签 {w.property('tabCount')}/3 · "
          f"画面 {w.property('treeScreen')}")

    n_layers = layers.attach_panel(tree)
    n_tabs = tabs.attach_panel(bar)
    check("QML 信号 → @action 受控桥接", n_layers == 10 and n_tabs == 9,
          f"图层树 {n_layers} 信号 · 标签栏 {n_tabs} 信号")

    # 1. 图层检索 / 分组
    w.layerSearchAct("yxyb")
    check("拼音检索信号 → QML 节点过滤",
          w.property("nodeCount") == 1 and layers.query == "yxyb"
          and w.property("firstNodeName") == "槽电压",
          f"query={layers.query} · 节点 {w.property('nodeCount')}")
    w.layerSearchAct("")
    w.layerGroupAct("category")
    check("分组模式信号 → 分类分组",
          layers.group_by == "category"
          and all(g["name"] != "工业" for g in layers.groups)
          and w.property("nodeCount") == 5,
          f"groups={[g['name'] for g in layers.groups]}")
    w.layerGroupAct("kind")

    # 2. 图层选中 → 画布 + 检查器联动
    eid = w.property("firstNodeId")
    el = doc.get_element("cell_1", eid)
    w.layerSelectAct(eid, False)
    check("图层行选中 → 画布选中 + 检查器联动",
          list(sel.selected_ids) == [eid] and insp.element_id == eid
          and w.property("selectedCount") == 1,
          f"eid={eid} · insp={insp.element_id} · selected={w.property('selectedCount')}")

    # 3. 显隐 / 锁定 / 重命名 / 重排
    w.layerVisibleAct(eid)
    check("显隐切换 → 文档 + QML + 选中裁剪",
          el is not None and not el.visible and w.property("hiddenCount") == 1
          and list(sel.selected_ids) == [] and insp.element_id == ""
          and doc.errors(reg) == [],
          f"visible={el.visible} · hiddenCount={w.property('hiddenCount')} · sel={list(sel.selected_ids)}")
    w.layerVisibleAct(eid)
    w.layerLockAct(eid)
    check("锁定切换 → 文档 + QML 锁定计数",
          el.locked and w.property("lockedCount") == 1 and doc.errors(reg) == [],
          f"locked={el.locked} · lockedCount={w.property('lockedCount')}")
    w.layerLockAct(eid)
    w.layerRenameAct(eid, "主槽体")
    check("重命名 → 文档 name + QML 节点名",
          el.name == "主槽体" and w.property("firstNodeName") == "主槽体",
          f"name={el.name} · QML={w.property('firstNodeName')}")
    before_z = el.z
    w.layerReorderAct(eid, "front")
    check("Z 序重排 → 文档 z + QML 行序",
          el.z > before_z and w.property("firstNodeId") == eid
          and w.property("firstNodeZ") == el.z,
          f"z {before_z}→{el.z} · 首行={w.property('firstNodeId')}")

    # 4. 删除 + 撤销/重做（QML 信号，共用 CommandStack）
    depth = stack.undo_depth
    w.layerDeleteAct(eid)
    check("图层删除信号 → 一次命令",
          doc.get_element("cell_1", eid) is None and stack.undo_depth == depth + 1,
          f"undoDepth={stack.undo_depth}")
    w.layersUndoAct()
    check("图层撤销信号 → 精确恢复",
          doc.get_element("cell_1", eid) is not None
          and doc.get_element("cell_1", eid).name == "主槽体",
          f"undoDepth={stack.undo_depth}")
    w.layersRedoAct()
    check("图层重做信号 → 再次移除", doc.get_element("cell_1", eid) is None,
          f"undoDepth={stack.undo_depth}")
    w.layersUndoAct()

    # 5. 多画面：新建 + 切屏编排
    w.tabCreateAct("系列总览", "base")
    new_id = tabs.last_created
    check("标签新建 → 画面 + 激活 + 视口/图层树同步",
          new_id == "screen_1" and doc.get_screen(new_id) is not None
          and w.property("tabCount") == 4 and w.property("activeTab") == new_id
          and vp.active_screen == new_id and w.property("treeScreen") == new_id
          and w.property("nodeCount") == 0,
          f"id={new_id} · tabs={w.property('tabCount')} · active={w.property('activeTab')} · "
          f"树画面={w.property('treeScreen')}")
    w.tabActivateAct("cell_1")
    check("标签激活 → 五处视图态一致",
          tabs.active_id == "cell_1" and vp.active_screen == "cell_1"
          and w.property("treeScreen") == "cell_1" and layers.screen_id == "cell_1"
          and w.property("nodeCount") == 5,
          f"active={tabs.active_id} · 树节点={w.property('nodeCount')}")

    # 6. 复制 / 关闭护栏 / 关闭
    w.tabDuplicateAct("cell_1")
    dup_id = tabs.last_created
    check("标签复制 → 元素与 ID 自洽",
          dup_id == "screen_2" and len(doc.get_screen(dup_id).elements) == 5
          and doc.errors(reg) == [] and w.property("tabCount") == 5,
          f"id={dup_id} · elements={len(doc.get_screen(dup_id).elements)} · tabs={w.property('tabCount')}")
    w.tabCloseAct("master_default")
    check("关闭护栏（母版被引用）→ 拒绝 + 诊断",
          doc.get_screen("master_default") is not None
          and "引用" in str(w.property("barMessage")) and len(tabs.references) > 0,
          f"message={str(w.property('barMessage'))[:60]} · refs={len(tabs.references)}")
    w.tabCloseAct(dup_id)
    check("关闭无引用画面 → 标签减少 + 激活相邻",
          doc.get_screen(dup_id) is None and w.property("tabCount") == 4
          and doc.get_screen(tabs.active_id) is not None,
          f"tabs={w.property('tabCount')} · active={tabs.active_id}")

    # 7. 重命名 / 类型 / 排序
    w.tabRenameAct("screen_1", "系列总览 2#")
    check("标签重命名 → 文档 + QML 标签名",
          doc.get_screen("screen_1").name == "系列总览 2#",
          f"name={doc.get_screen('screen_1').name}")
    w.tabKindAct("screen_1", "popup")
    check("标签改类型 → kindLabel 投影",
          doc.get_screen("screen_1").kind == "popup"
          and any(t["id"] == "screen_1" and t["kindLabel"] == "弹出画面"
                  for t in tabs.tabs),
          f"kind={doc.get_screen('screen_1').kind}")
    w.tabMoveAct("screen_1", 0)
    check("标签排序 → 数组顺序即标签顺序",
          w.property("firstTabId") == "screen_1"
          and [t["id"] for t in tabs.tabs][0] == "screen_1",
          f"first={w.property('firstTabId')}")

    # 8. 全量撤销 / 重做 + 保存重载一致
    snapshot = copy.deepcopy(doc.to_dict())
    depth = stack.undo_depth
    for _ in range(depth):
        w.screensUndoAct()
    check("全量撤销 → 回到初始工程",
          [s.id for s in doc.screens] == ["master_default", "cell_1", "popup_alarm"]
          and w.property("tabCount") == 3 and doc.errors(reg) == [],
          f"tabs={w.property('tabCount')} · screens={[s.id for s in doc.screens]}")
    for _ in range(depth):
        w.screensRedoAct()
    check("全量重做 → 快照一致 + 视图态同步",
          doc.to_dict() == snapshot and ProjectDocument.from_dict(doc.to_dict()).to_dict() == snapshot
          and doc.errors(reg) == [] and w.property("tabCount") == 4
          and doc.get_screen(tabs.active_id) is not None,
          f"tabs={w.property('tabCount')} · active={tabs.active_id} · errors=0")

    # 9. 大文档图层派生性能
    screen = doc.get_screen("cell_1")
    for i in range(1000):
        screen.elements.append(ScreenElement(
            f"perf_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    t0 = time.perf_counter()
    snap = layers._require_controller().describe("cell_1", query="矩形")
    ms = (time.perf_counter() - t0) * 1000.0
    check("1000 元素 L2 图层派生（含检索）性能", ms <= 50.0 and snap.total >= 1000,
          f"describe={ms:.2f} ms (<=50) · total={snap.total} · hits={len(snap.nodes)}")
    # QML 全量行实例化的成本单列实测：与 P2「规划」门禁同口径，不计入 L2 派生指标；
    # 1000 行 delegate（NovaInput + 自研图元）属 P5 虚拟化优化项，此处如实记录不做宣称。
    t1 = time.perf_counter()
    layers.refresh()
    qml_ms = (time.perf_counter() - t1) * 1000.0
    check("QML 全量行实例化成本（如实记录，非 L2 口径）",
          qml_ms <= 5000.0 and layers.total >= 1000,
          f"refresh+1000 delegate={qml_ms:.2f} ms · nodes={layers.node_count}")

    # 10. orbit 视图态与共享栈诊断
    d_layers, d_tabs = layers.diagnostics(), tabs.diagnostics()
    check("pyside-orbit 双 store 零违规 + 共享 CommandStack",
          d_layers["violations_total"] == 0 and d_tabs["violations_total"] == 0
          and d_layers["store_id"] == "hmi:layers"
          and d_tabs["store_id"] == "hmi:screens"
          and d_layers["subscribed"] == 2 and d_tabs["subscribed"] == 1
          and d_layers["controller"]["documentRevision"]
          == d_tabs["controller"]["documentRevision"],
          f"layers={d_layers['store_id']} · screens={d_tabs['store_id']} · "
          f"actions={len(actions)} · revision={d_tabs['controller']['documentRevision']}")

    layers.detach_panel()
    tabs.detach_panel()
    check("attach/detach 生命周期",
          not layers._panel_connections and not tabs._panel_connections,
          "退场无悬挂信号连接")

    static_dogfooding()
    api_freeze(reg)
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors, "; ".join(errors[:3]) if errors else "0")
    print(f"\nP2 阶段二离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
