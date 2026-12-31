# scripts/p3_verify_macro.py
"""P3 受限宏切片 · 离屏实跑门禁（2026-12-31）。

验收方案 §6.3「事件 → 函数列表（SetTag / 切屏 / 弹窗 / 脚本）」中
``popup`` / ``macro``(受限 AST) 的落地，以及 §9.4「禁任意 eval / 写点权限与
二次确认不可关闭」的工业安全边界；同时复核 QML 控制台、资源冻结与全量回归。

退出码 0 全通过。**阶段账实校准**：本批是 §8 P3 的「受限宏后续切片」，
与 §8 P4 通信/RBAC 首切片并行推进，均非各自全阶段收官；§8 阶段表与 §9
边界条款不改写。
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

from PySide6.QtCore import QUrl, qInstallMessageHandler  # noqa: E402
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
    ACTION_KINDS, EXECUTABLE_KINDS, MACRO_ACTION_DEPTH_LIMIT,
    MACRO_DERIVED_LIMIT, MACRO_MAX_DEPTH, MACRO_MAX_STATEMENTS,
    MACRO_STEP_BUDGET, ActionPipeline, CommandStack, EngineeringValidator,
    MacroEngine, NhmPack, ProjectDocument,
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
    width: 360; height: 720
    property var consoleRef: consolePanel
    readonly property string gate: consolePanel.gate
    readonly property int statementCount: consolePanel.statementCount
    readonly property int expressionCount: consolePanel.expressionCount
    readonly property int actionCount: consolePanel.actionCount
    readonly property string message: consolePanel.message
    readonly property string limits: consolePanel.limits
    function fireSource(t) { consolePanel.macroSourceChanged(t) }
    function fireRun() { consolePanel.macroRunRequested() }
    function firePopup(t) { consolePanel.popupRequested(t) }
    MacroConsole { id: consolePanel; anchors.fill: parent; engineering: hmiEngineering }
}
""".encode("utf-8")


def shutdown_script() -> list[dict]:
    return [
        {"op": "let", "name": "v2", "expr": "voltage * 2"},
        {"op": "if", "when": "v2 >= 8.0", "then": [
            {"op": "setTag", "tag": "cmd_start", "value": False},
            {"op": "popup", "target": "popup_alarm"},
        ], "else": [
            {"op": "navigate", "target": "cell_1"},
        ]},
        {"op": "noop"},
    ]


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
    console_qml = (studio / "MacroConsole.qml").read_text(encoding="utf-8")
    check("Studio + Canvas Dogfooding 静态（含 MacroConsole）",
          not hex_hits and bare == 0 and tokens >= 12 and reuse >= 12
          and controls >= 2 and observer == 1
          and "root.engineering" in console_qml
          and "macroSourceChanged" in console_qml
          and "hmiEngineering" in WRAPPER_QML.decode(),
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
    regen = Path(tempfile.gettempdir()) / "nova_hmi_p3macro_rcc_probe.py"
    rproc = subprocess.run([str(rcc), str(QML_ROOT / "resources.qrc"), "-o", str(regen)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    identical = (rproc.returncode == 0
                 and regen.read_bytes() == (QML_ROOT / "resources_rc.py").read_bytes())
    qmldir = (studio / "qmldir").read_text(encoding="utf-8")
    check("qrc ↔ qmldir ↔ resources_rc.py 同步（37 项）",
          len(entries) == 37 and identical
          and "MacroConsole 1.0 MacroConsole.qml" in qmldir
          and "Nova/HMI/Studio/MacroConsole.qml" in qrc,
          f"qrc {len(entries)} 项 · rcc 重编逐字节一致={identical} · qmldir 已登记")

    doc_src = (SRC / "pyside_hmi" / "core" / "document.py").read_text(encoding="utf-8")
    macro_src = (SRC / "pyside_hmi" / "core" / "macro.py").read_text(encoding="utf-8")
    expr_src = (SRC / "pyside_hmi" / "core" / "expression.py").read_text(encoding="utf-8")
    check("递延警告已撤销 + 禁任意 eval/exec 静态证据",
          "ACTION_MACRO_DEFERRED" not in doc_src
          and "MACRO_OPS" in doc_src and "MACRO_STEP_BUDGET" in doc_src
          and "ast.parse" in expr_src
          and "eval(" not in macro_src.replace("# 禁任意 eval/exec", "")
          and "exec(" not in macro_src,
          "document 无 ACTION_MACRO_DEFERRED · macro 无 eval/exec 调用")

    nova_api = json.loads((NOVA_ROOT / "api" / "nova-api-2.0.0.json").read_text(encoding="utf-8"))
    hmi_api = json.loads((ROOT / "api" / "hmi-api-1.0.0.json").read_text(encoding="utf-8"))
    check("冻结面零漂移",
          nova_api["counts"]["total"] == 161
          and nova_api["fingerprint"] == "4e1ffe57aa1352d7"
          and len(hmi_api["types"]) == 21
          and hmi_api["fingerprint"] == "485f322758ad",
          f"nova 161/{nova_api['fingerprint']} · hmi 21/{hmi_api['fingerprint']}")


def regression_gates() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    scripts = [
        "check_p0_gates.py", "check_p1_document.py", "p1_verify_viewport.py",
        "p1_verify_selection.py", "p1_verify_runtime.py",
        "p2_verify_library_inspector.py", "p3_verify_layers_screens.py",
        "p2_verify_shortcuts_e2e.py", "p5_verify_virtualization.py",
        "check_perf.py", "check_soak.py", "p3_verify_engineering.py",
        "p4_verify_communication.py",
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
    check("13 套门禁 + 全量单测 + compileall 回归",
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

    effects: list = []
    store.attach_effects(writer=lambda t, v: effects.append(("write", t, v)),
                         navigator=lambda t: effects.append(("nav", t)),
                         popup_handler=lambda t: effects.append(("popup", t)))
    actions: list[str] = []
    store.on_action(lambda c: actions.append(c.name))

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("P3 MacroConsole QML 加载", False,
              "; ".join(e.toString() for e in comp.errors()))
        return 1
    w = comp.create()
    panel = w.property("consoleRef")
    check("MacroConsole QML 加载 + context 绑定",
          w is not None and panel is not None
          and w.property("gate") == "clean"
          and w.property("statementCount") == 0,
          f"gate={w.property('gate')} · 语句={w.property('statementCount')}")

    n = store.attach_macro_console(panel)
    check("受限宏控制台 3 信号桥接（F-03 绕行）", n == 3
          and store.diagnostics()["attached"] == 3,
          f"新增桥接 {n} 信号")

    # ---- 1. 编译期：结构化 AST + 白名单 ---------------------------------
    check("EXECUTABLE_KINDS 覆盖 ACTION_KINDS 全集",
          set(EXECUTABLE_KINDS) == ACTION_KINDS,
          f"kinds={sorted(EXECUTABLE_KINDS)}")
    eng = MacroEngine()
    prog = eng.compile(shutdown_script(), "shutdown")
    check("受限宏编译为结构化 AST（无源码解析）",
          prog.statement_count == 6 and prog.expression_count == 2
          and prog.max_depth == 2,
          f"语句={prog.statement_count} · 表达式={prog.expression_count} · 深度={prog.max_depth}")
    rejected = eng.validate([{"op": "let", "name": "x", "expr": "__import__('os')"}])
    check("禁止记号 / 任意调用在编译期被拒（禁 eval）",
          bool(rejected) and ("禁止记号" in rejected[0] or "编译失败" in rejected[0]),
          f"诊断={rejected}")
    many = [{"op": "noop"} for _ in range(MACRO_MAX_STATEMENTS + 1)]
    nested = {"op": "if", "when": "true", "then": []}
    for _ in range(MACRO_MAX_DEPTH):
        nested = {"op": "if", "when": "true", "then": [nested]}
    check("编译期语句数 / 嵌套深度预算",
          "语句数超出预算" in eng.validate(many)[0]
          and "嵌套深度超出预算" in eng.validate([nested])[0],
          f"maxStatements={MACRO_MAX_STATEMENTS} · maxDepth={MACRO_MAX_DEPTH}")
    run_budget = eng.run([{"op": "noop"} for _ in range(10)], step_budget=5)
    check("运行期步数预算可证伪", not run_budget.ok
          and run_budget.halted == "step_budget",
          f"halted={run_budget.halted} · steps={run_budget.steps}")

    # ---- 2. QML 意图 → 编译校验 -----------------------------------------
    w.fireSource(json.dumps(shutdown_script()))
    check("宏源意图信号 → @action 即时编译校验",
          w.property("statementCount") == 6
          and w.property("expressionCount") == 2
          and w.property("gate") == "clean"
          and store.macro_statements == 6,
          f"语句={w.property('statementCount')} · gate={w.property('gate')}")
    check("解释器预算诊断回写控制台",
          "maxStatements" in w.property("limits")
          and str(MACRO_STEP_BUDGET) in w.property("limits"),
          f"limits 片段={str(w.property('limits'))[:90]}")
    w.fireSource('[{"op":"while"}]')
    check("非法宏源 → 控制台 gate 阻断且不执行",
          w.property("gate") == "blocked" and store.macro_gate == "blocked"
          and store.macro_errors and not effects,
          f"错误={store.macro_errors}")

    # ---- 3. QML 意图 → 运行 + 派生动作经权限守卫 -------------------------
    w.fireSource(json.dumps(shutdown_script()))
    w.fireRun()
    check("运行意图 → 派生动作 + 步数/分支回写",
          w.property("actionCount") == 2
          and store.macro_steps == 5 and store.macro_branches == 1
          and w.property("gate") == "clean",
          f"派生={w.property('actionCount')} · 步数={store.macro_steps} · "
          f"分支={store.macro_branches} · message={w.property('message')}")
    check("派生动作由宿主回调产生副作用（L4 不自行 I/O）",
          ("write", "cmd_start", False) in effects and ("popup", "popup_alarm") in effects,
          f"effects={effects}")

    denied = store.run_macro(role="operator", confirmed=True,
                             security={"writeRole": "engineer", "confirm": True},
                             macro_context={"voltage": 4.3})
    check("宏派生写动作仍受 writeRole 守卫（权限不可绕过）",
          denied == 2 and not store.macro_ok
          and any("无权写" in e for e in store.macro_errors),
          f"gate={store.macro_gate} · errors={store.macro_errors}")
    store.run_macro(role="engineer", confirmed=False,
                    security={"confirm": True}, macro_context={"voltage": 4.3})
    check("二次确认不可关闭", not store.macro_ok
          and store.macro_gate == "blocked",
          f"gate={store.macro_gate} · errors={store.macro_errors[:1]}")
    store.run_macro(role="engineer", confirmed=True, macro_context={"voltage": 4.3})
    check("合法角色 + 确认后恢复 clean", store.macro_ok
          and store.macro_gate == "clean", f"gate={store.macro_gate}")

    pipe = ActionPipeline(doc)
    depth_r = pipe.run([{"kind": "macro", "script": [{"op": "noop"}]}],
                       _depth=MACRO_ACTION_DEPTH_LIMIT)
    check("宏动作递归深度上限", not depth_r[0].ok
          and "宏递归深度超出预算" in depth_r[0].detail,
          f"limit={MACRO_ACTION_DEPTH_LIMIT}")

    # ---- 4. 弹窗动作 ----------------------------------------------------
    w.firePopup("popup_alarm")
    check("弹窗意图信号 → popup 目标校验通过",
          store.message == "弹窗已下发"
          and ("popup", "popup_alarm") in effects,
          f"message={store.message}")
    check("非 popup 画面被弹窗目标校验拒绝",
          not store.run_popup("cell_1") and "非 popup" in store.message,
          f"message={store.message}")
    check("参考工程动作管线 0 问题", not pipe.validate(),
          f"problems={len(pipe.validate())}")
    probe = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    probe.get_element("cell_1", "cell_symbol").actions = {
        "clicked": [{"kind": "popup", "target": "cell_1"}]}
    check("popup 目标 kind 校验进入一致性检查",
          any(p.code == "ACTION_POPUP_TARGET"
              for p in ActionPipeline(probe).validate()),
          "非 popup 画面被 ACTION_POPUP_TARGET 拒绝")

    # ---- 5. Validator 可定位到元素 --------------------------------------
    v = EngineeringValidator(doc, reg)
    check("参考工程一致性检查 0 error", not v.errors()
          and v.summary()["total"] == 0, f"summary={v.summary()}")
    el = doc.get_element("cell_1", "cell_symbol")
    el.actions = {"clicked": [{"kind": "macro", "script": [{"op": "while"}]},
                              {"kind": "popup", "target": "cell_1"}]}
    v2 = EngineeringValidator(doc, reg)
    codes = {p.code for p in v2.errors()}
    located = [p for p in v2.errors() if p.code == "ACTION_MACRO_AST"]
    check("非法宏脚本可定位到元素（§8 P3 验收②）",
          {"ACTION_MACRO_OP", "ACTION_MACRO_AST", "ACTION_POPUP_TARGET"} <= codes
          and bool(located)
          and located[0].screen_id == "cell_1"
          and located[0].element_id == "cell_symbol",
          f"codes={sorted(codes)} · 定位={len(located)}")
    dup = [p for p in v2.errors() if p.code == "ACTION_POPUP_TARGET"]
    check("文档层/工程层同一问题去重", len(dup) == 1,
          f"重复计数={len(dup)}")
    store.refresh()
    check("问题面板随宏校验刷新为 blocked", store.gate == "blocked"
          and store.error_count > 0, f"gate={store.gate} · 错误={store.error_count}")
    el.actions = {}

    # ---- 6. .nhmpack 含宏动作往返 ---------------------------------------
    doc2 = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    macro_act = {"kind": "macro", "name": "shutdown", "script": shutdown_script()}
    doc2.get_element("cell_1", "cell_symbol").actions["clicked"] = [
        {"kind": "navigate", "target": "popup_alarm"}, macro_act]
    pack_path = Path(tempfile.gettempdir()) / "nova_p3macro_verify.nhmpack"
    NhmPack.pack(doc2, pack_path)
    doc3, info = NhmPack.unpack(pack_path)
    check(".nhmpack 含受限宏动作往返一致",
          doc3.to_dict() == doc2.to_dict()
          and doc3.get_element("cell_1", "cell_symbol").actions["clicked"][1]
          == macro_act,
          f"sha={info.project_sha256[:12]} · 包={info.size} B")

    # ---- 7. 生命周期与治理 ----------------------------------------------
    store.detach_panel()
    check("attach/detach 生命周期无残影",
          not store._connections and store.diagnostics()["attached"] == 0,
          "3 信号桥接均已退场")
    d = store.diagnostics()
    check("pyside-orbit EngineeringStore 零违规 + @action 审计链",
          d["violations_total"] == 0 and d["store_id"] == "hmi:engineering"
          and len(actions) >= 8 and d["macro"]["limits"]["maxDerived"] == MACRO_DERIVED_LIMIT,
          f"审计动作={len(actions)} · store={d['store_id']}")

    static_gates()
    regression_gates()
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors,
          "; ".join(errors[:3]) if errors else "0")
    print("\n阶段账实校准：本批为 §8 P3「受限宏后续切片」；与 §8 P4 通信/RBAC "
          "首切片并行推进，均非各自全阶段收官，不改写阶段表。")
    print(f"\nP3 受限宏离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
