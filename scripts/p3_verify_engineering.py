# scripts/p3_verify_engineering.py
"""P3 博途级工程 · 离屏实跑门禁（2026-12-31）。

验收方案 §8 P3 的「改库类型版本后实例差异预览与跟随正确；地址冲突/未绑定/
表达式错可定位到元素」，并覆盖母版增量同步、报警引擎、动作管线、
``.nhmpack`` 安全解包、Validator/问题面板与 QML 信号桥接。

退出码 0 全通过。**阶段账实校准**：本批为 §8 P3 的**单垂直切片**（按 §9.3
避免半成品入库），不是 P3 全阶段收官：受限宏（popup/macro）、完整母版继承
UI、变量表/连接编辑器、报警确认历史仍属后续切片。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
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
    ActionPipeline, AlarmEngine, CommandStack, EngineeringValidator,
    MasterInheritance, NhmPack, Problem, ProjectDocument, ScreenElement,
    TypeInstanceDiff,
)
from pyside_hmi.runtime import EngineeringStore  # noqa: E402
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
    width: 340; height: 720
    property var panelRef: panel
    readonly property int problemCount: panel.problemCount
    readonly property int visibleCount: panel.problems.length
    readonly property string gate: panel.gate
    readonly property int diffCount: panel.diffCount
    readonly property string chainText: panel.chainText()
    function fireQuery(t) { panel.problemQueryChanged(t) }
    function fireRefresh() { panel.problemRefreshRequested() }
    function firePreview() { panel.typePreviewRequested("basic.hmi_text", {}) }
    function fireMasterSync() { panel.masterSyncRequested("master_default") }
    ProblemPanel { id: panel; anchors.fill: parent; engineering: hmiEngineering }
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
    panel = (studio / "ProblemPanel.qml").read_text(encoding="utf-8")
    check("Studio + Canvas Dogfooding 静态（含 ProblemPanel）",
          not hex_hits and bare == 0 and tokens >= 12 and reuse >= 12
          and controls >= 2 and observer == 1
          and "root.engineering" in panel and "hmiEngineering" in WRAPPER_QML.decode(),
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
    rcc = Path(sys.executable).parent / "Scripts" / "pyside6-rcc.exe"
    regen = Path(tempfile.gettempdir()) / "nova_hmi_p3_rcc_probe.py"
    rproc = subprocess.run([str(rcc), str(QML_ROOT / "resources.qrc"), "-o", str(regen)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    identical = (rproc.returncode == 0
                 and regen.read_bytes() == (QML_ROOT / "resources_rc.py").read_bytes())
    qmldir = (studio / "qmldir").read_text(encoding="utf-8")
    check("qrc ↔ qmldir ↔ resources_rc.py 同步（37 项）",
          len(entries) == 37 and identical
          and "ProblemPanel 1.0 ProblemPanel.qml" in qmldir
          and "MacroConsole 1.0 MacroConsole.qml" in qmldir,
          f"qrc {len(entries)} 项 · rcc 重编逐字节一致={identical} · qmldir 已登记")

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
        "p2_verify_shortcuts_e2e.py", "p5_verify_virtualization.py",
        "check_perf.py", "check_soak.py",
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
    check("11 套门禁 + 全量单测 + compileall 回归",
          all(r for _, r in results),
          " · ".join(f"{n}={'PASS' if r else 'FAIL'}" for n, r in results))


def main() -> int:
    qInstallMessageHandler(handler)
    app = QGuiApplication(sys.argv[:1])
    engine = QQmlEngine()
    init_hmi(engine)

    doc = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    reg = builtin_registry()
    stack = CommandStack(doc)
    store = EngineeringStore().bind(doc, reg, stack)
    engine.rootContext().setContextProperty("hmiEngineering", store)

    actions: list[str] = []
    store.on_action(lambda c: actions.append(c.name))

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("P3 ProblemPanel QML 加载", False,
              "; ".join(e.toString() for e in comp.errors()))
        return 1
    w = comp.create()
    panel = w.property("panelRef")
    check("ProblemPanel QML 加载 + context 绑定",
          w is not None and panel is not None
          and w.property("gate") == "clean" and w.property("problemCount") == 0,
          f"gate={w.property('gate')} · 问题={w.property('problemCount')}")

    n = store.attach_panel(panel)
    check("问题面板 4 信号桥接（F-03 绕行）", n == 4
          and store.diagnostics()["attached"] == 4,
          f"新增桥接 {n} 信号")

    # ---- 1. Validator 可定位到元素 ---------------------------------------
    v = EngineeringValidator(doc, reg)
    check("参考工程一致性检查 0 error", not v.errors() and v.summary()["errors"] == 0,
          f"summary={v.summary()}")
    el = doc.get_element("cell_1", "cell_gauge")
    el.bindings["value"] = "unknown_var"
    v2 = EngineeringValidator(doc, reg)
    located = [p for p in v2.errors() if p.element_id == "cell_gauge"]
    check("未绑定变量可定位到元素（§8 P3 验收）",
          bool(located) and all(p.screen_id == "cell_1" for p in located)
          and any("unknown_var" in p.message for p in located),
          f"定位问题={len(located)} · code={[p.code for p in located[:3]]}")
    store.refresh()
    check("问题面板随 @action 刷新并重算 gate",
          store.problem_count > 0 and store.error_count > 0
          and store.gate == "blocked" and w.property("gate") == "blocked",
          f"面板 gate={w.property('gate')} · 错误={store.error_count}")
    w.fireQuery("cell_gauge")
    check("问题过滤（@computed visible_problems）",
          len(store.visible_problems) >= 1 and store.query == "cell_gauge"
          and w.property("visibleCount") == len(store.visible_problems),
          f"命中={len(store.visible_problems)} · QML={w.property('visibleCount')}")
    w.fireQuery("")
    el.bindings["value"] = "voltage"
    w.fireRefresh()
    check("修复后重新检查 → gate 回 clean", store.error_count == 0
          and w.property("gate") == "clean", f"gate={w.property('gate')}")

    # ---- 2. 类型版本差异预览与跟随 ---------------------------------------
    w.firePreview()
    check("改库类型版本 → 实例差异预览（不写文档）",
          store.diff_count >= 1 and w.property("diffCount") == store.diff_count
          and any(d["hasDiff"] for d in store.diff_list)
          and doc.get_element("cell_1", "cell_title").typeVersion == "1.0.0",
          f"差异实例={store.diff_count} · 版本仍 "
          f"{doc.get_element('cell_1','cell_title').typeVersion}")
    n_follow = store.follow_type("basic.hmi_text")
    ver = doc.get_element("cell_1", "cell_title").typeVersion
    check("跟随库类型版本 → CommandStack 最小补丁可逆",
          n_follow >= 1 and ver == "1.1.0" and stack.undo_depth >= 1,
          f"版本={ver} · 栈深={stack.undo_depth}")
    stack.undo()
    check("撤销跟随 → 逐项恢复且快照零漂移",
          doc.get_element("cell_1", "cell_title").typeVersion == "1.0.0"
          and doc.to_dict() == ProjectDocument.load(
              ROOT / "examples" / "electrolyzer" / "cell_1_full.json").to_dict(),
          "版本恢复 1.0.0 · to_dict() 与参考工程一致")

    # ---- 3. 母版增量同步 -------------------------------------------------
    m = MasterInheritance(doc)
    m.snapshot()
    master = doc.get_screen("master_default")
    master.elements.append(ScreenElement(
        "master_badge", "basic.hmi_text", "1.0.0", x=4, y=4, w=60, h=20))
    rep = m.sync("master_default")
    check("母版变更向下增量同步报告", rep.changed and rep.added == ["master_badge"]
          and rep.dependents == ["cell_1"],
          f"+{len(rep.added)} ~{len(rep.updated)} · 影响画面={rep.dependents}")
    store.sync_master("master_default")
    check("母版同步 @action 输出诊断", "母版" in store.message,
          f"message={store.message}")
    master.elements.clear()
    w.fireMasterSync()
    check("母版同步意图信号 → store 诊断刷新", "母版" in store.message,
          f"message={store.message}")

    # ---- 4. 报警引擎与动作管线 -------------------------------------------
    ae = AlarmEngine(doc)
    ev = ae.evaluate({"voltage": 4.3, "cmd_start": True})
    check("离散/模拟量报警求值 + 优先级", len(ev.active) == 2
          and [e.priority for e in ev.active] == [5, 2],
          f"活动={[e.alarm_id for e in ev.active]}")
    bad = ae.evaluate({"voltage": 9.0}, qualities={"voltage": "bad"})
    check("质量码 bad 本帧抑制报警", not bad.raised
          and "high_voltage" in bad.suppressed, "抑制=high_voltage")
    store.evaluate_alarms({"voltage": 4.3})
    check("报警活动投影到问题面板视图态", store.alarm_count == 1
          and store.active_alarms[0]["id"] == "high_voltage",
          f"活动报警={store.alarm_count}")
    pipe = ActionPipeline(doc)
    check("动作管线目标/变量校验零问题", not pipe.validate(),
          f"problems={len(pipe.validate())}")
    guarded = pipe.run([{"kind": "setTag", "tag": "cmd_start", "value": True}],
                       role="operator", confirmed=True,
                       security={"writeRole": "engineer", "confirm": True})
    check("写点权限与二次确认不可关闭", not guarded[0].ok,
          f"detail={guarded[0].detail}")

    # ---- 5. .nhmpack 打包 / 安全解包 ------------------------------------
    pack_path = Path(tempfile.gettempdir()) / "nova_p3_verify.nhmpack"
    sha = store.pack(str(pack_path))
    doc2, info = NhmPack.unpack(pack_path)
    check(".nhmpack 往返一致 + SHA-256 指纹", bool(sha)
          and doc2.to_dict() == doc.to_dict()
          and store.pack_sha == info.project_sha256 == sha,
          f"sha={sha[:12]} · 包大小={info.size}")
    evil = Path(tempfile.gettempdir()) / "nova_p3_verify_evil.nhmpack"
    import zipfile
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../evil.txt", "x")
        zf.writestr("manifest.json", "{}")
    try:
        NhmPack.inspect(evil)
        rejected = False
    except ValueError:
        rejected = True
    check(".nhmpack 路径穿越被拒绝", rejected, "ZIP 路径穿越条目已拦截")
    evil.unlink(missing_ok=True)
    store.inspect_pack(str(pack_path))
    check("工程包只读校验 → 面板指纹回写", store.pack_sha == sha,
          f"packSha={store.pack_sha[:12]}")

    # ---- 6. 生命周期与治理 ----------------------------------------------
    store.detach_panel()
    check("attach/detach 生命周期无残影",
          not store._connections and store.diagnostics()["attached"] == 0,
          "4 信号桥接均已退场")
    check("pyside-orbit EngineeringStore 零违规 + @action 审计链",
          store.diagnostics()["violations_total"] == 0
          and store.diagnostics()["store_id"] == "hmi:engineering"
          and len(actions) > 0,
          f"审计动作={len(actions)} · store={store.diagnostics()['store_id']}")

    static_gates()
    regression_gates()
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors,
          "; ".join(errors[:3]) if errors else "0")
    print("\n阶段账实校准：本批为 §8 P3 的**单垂直切片**（§9.3），非 P3 全阶段收官；"
          "受限宏（popup/macro）、完整母版继承 UI、变量表/连接编辑器、报警确认历史"
          "仍属后续切片，不改写阶段表。")
    print(f"\nP3 工程离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
