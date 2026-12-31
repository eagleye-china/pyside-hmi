# scripts/p1_verify_runtime.py
"""P1 TagStore + Simulator + StateRule 运行视图离屏门禁。

验证链路：10 Hz SimulatorClock → SimulatorEngine 波形/帧合并 → TagRuntimeStore
死区/质量码 → RuntimeViewStore 白名单 AST 规则求值 → QML RuntimeSurface 单向绑定。
退出码 0 全通过；未实测指标一律不写作既成事实。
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
NOVA_ROOT = ROOT.parent / "pyside-nova"
sys.path.insert(0, str(SRC))

from pyside_hmi import init_hmi  # noqa: E402
from pyside_hmi.core import ProjectDocument  # noqa: E402
from pyside_hmi.core.simulator import SimulatorEngine  # noqa: E402
from pyside_hmi.runtime import RuntimeViewStore, SimulatorClock, TagRuntimeStore  # noqa: E402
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
import Nova.HMI.Symbols 1.0 as Hmi
Item {
    id: root
    width: 1280
    height: 720
    property var surfaceRef: rs
    property string sf: "fault"
    property string sw: "warning"
    property string so: "offline"
    property string sn: "normal"
    readonly property color tNeg: NovaTheme.negative
    readonly property color tWarn: NovaTheme.warning
    readonly property color tOff: NovaTheme.outlineStrong
    readonly property color tPos: NovaTheme.positive
    readonly property color tText: NovaTheme.textColor
    readonly property color palFault: Hmi.HmiSafetyPalette.stateColor(sf)
    readonly property color palWarn: Hmi.HmiSafetyPalette.stateColor(sw)
    readonly property color palOff: Hmi.HmiSafetyPalette.stateColor(so)
    readonly property color palOk: Hmi.HmiSafetyPalette.stateColor(sn)
    RuntimeSurface {
        id: rs
        anchors.fill: parent
        tags: hmiTags
        view: hmiRuntime
    }
    function tagVal(n) { return rs.tagValue(n) }
    function prop(id, k) { return rs.elementProp(id, k) }
    function stateCol(s) { return rs.stateColor(s) }
}
"""


def static_gates() -> None:
    qml = (QML_ROOT / "Nova" / "HMI" / "Canvas" / "RuntimeSurface.qml").read_text(encoding="utf-8")
    code = "\n".join(line.split("//", 1)[0] for line in qml.splitlines())
    hex_hits = re.findall(r'"#[0-9A-Fa-f]{6,8}"', code)
    bare = (len(re.findall(r"\bRectangle\s*\{", code))
            + len(re.findall(r"(?<!Nova)\bText\s*\{", code))
            + (1 if "QtQuick.Layouts" in code else 0))
    tokens = len(re.findall(r"Nova(?:Theme|Motion)\.[A-Za-z_]+", code))
    reuse = len(re.findall(r"Hmi\.Hmi(?:Rect|Text|Line)\s*\{", code))
    check("RuntimeSurface Dogfooding 静态",
          not hex_hits and bare == 0 and tokens >= 6 and reuse >= 3,
          f"hex={len(hex_hits)} · bare={bare} · Nova 令牌={tokens} · 自研图元复用={reuse}")

    qmllint = Path(sys.executable).parent / "Scripts" / "pyside6-qmllint.exe"
    files = sorted((QML_ROOT / "Nova" / "HMI").rglob("*.qml"))
    proc = subprocess.run([str(qmllint), "-I", str(QML_ROOT), "-I", str(NOVA_QML)]
                          + [str(f) for f in files],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    diag = (proc.stdout + proc.stderr).strip()
    check("HMI 全量 qmllint 零诊断", proc.returncode == 0 and not diag,
          f"检查 {len(files)} 文件 · 诊断 {len(diag.splitlines())} 行")

    compiled = (QML_ROOT / "resources_rc.py").read_text(encoding="utf-8", errors="replace")
    check("qrc ↔ qmldir ↔ resources_rc.py 同步",
          "RuntimeSurface.qml" in (QML_ROOT / "resources.qrc").read_text(encoding="utf-8")
          and "RuntimeSurface" in (QML_ROOT / "Nova" / "HMI" / "Canvas" / "qmldir").read_text(encoding="utf-8")
          and "RuntimeSurface" in compiled,
          "新组件已纳入 qrc / qmldir / 编译资源")

    nova_api = json.loads((NOVA_ROOT / "api" / "nova-api-2.0.0.json").read_text(encoding="utf-8"))
    hmi_api = json.loads((ROOT / "api" / "hmi-api-1.0.0.json").read_text(encoding="utf-8"))
    check("冻结面零漂移",
          nova_api["counts"]["total"] == 161 and nova_api["fingerprint"] == "4e1ffe57aa1352d7"
          and len(hmi_api["types"]) == 21 and hmi_api["fingerprint"] == "485f322758ad",
          f"nova 161/{nova_api['fingerprint']} · hmi 21/{hmi_api['fingerprint']}")


def regression_gates() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    scripts = ["check_p0_gates.py", "check_p1_document.py",
               "p1_verify_viewport.py", "p1_verify_selection.py"]
    results = []
    for name in scripts:
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / name)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        results.append((name, proc.returncode == 0))
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover",
                           "-s", str(ROOT / "tests")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    results.append(("unittest", proc.returncode == 0))
    ok = all(r for _, r in results)
    check("P0 / P1 既有门禁与全量单测回归", ok,
          " · ".join(f"{n}={'PASS' if r else 'FAIL'}" for n, r in results))


def main() -> int:
    qInstallMessageHandler(handler)
    app = QGuiApplication(sys.argv[:1])
    engine = QQmlEngine()
    init_hmi(engine)

    doc = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    reg = builtin_registry()
    tags = TagRuntimeStore()
    tags.bind(doc, seed=42)
    view = RuntimeViewStore().bind(doc, tags, reg)
    engine.rootContext().setContextProperty("hmiTags", tags)
    engine.rootContext().setContextProperty("hmiRuntime", view)

    comp = QQmlComponent(engine)
    comp.setData(WRAPPER_QML, QUrl())
    if comp.isError():
        check("RuntimeSurface QML 加载", False, "; ".join(e.toString() for e in comp.errors()))
        return 1
    w = comp.create()
    rs = w.property("surfaceRef")

    # 1. QML 加载 + 四态安全色与 Nova 令牌一致
    check("RuntimeSurface QML 加载 + 四态安全色令牌",
          rs is not None
          and w.property("palFault") == w.property("tNeg")
          and w.property("palWarn") == w.property("tWarn")
          and w.property("palOff") == w.property("tOff")
          and w.property("palOk") == w.property("tPos")
          and w.stateCol("fault") == w.property("tNeg"),
          "fault=negative · warning=warning · offline=outlineStrong · normal=positive")

    # 2. 初始帧 Python↔QML 一致
    check("初始帧 Python↔QML 一致",
          abs(float(w.tagVal("voltage")) - tags.value("voltage")) < 1e-9
          and w.prop("cell_tower", "stateSlot") == view.prop("cell_tower", "stateSlot")
          and sorted(view.resolved) == sorted(view.element_ids)
          and view.compile_errors == [],
          f"voltage={tags.value('voltage')} · elements={view.element_count} · compileErrors={len(view.compile_errors)}")

    # 3. 10 Hz 时钟帧合并 + 文档隔离 + @action 审计
    actions: list[str] = []
    tags.on_action(lambda ctx: actions.append(ctx.name))
    clock = SimulatorClock(tags, view)
    rev = doc.revision
    frame0 = tags.frame
    clock.pump(20)
    check("10 Hz 时钟帧合并 + 文档零写入",
          clock.interval_ms == 100 and tags.frame == frame0 + 20
          and view.frame == 21 and doc.revision == rev
          and len(actions) == 20 and tags.diagnostics()["violations_total"] == 0,
          f"interval={clock.interval_ms}ms · tagFrame={tags.frame} · viewFrame={view.frame} "
          f"· @action={len(actions)} · doc.revision={doc.revision}")

    # 4. 死区过滤
    td = tags.diagnostics()["tags"]
    check("死区过滤生效",
          td["suppressed"] > 0 and td["suppressedByTag"]["temperature"] > 0,
          f"suppressed={td['suppressed']} · temperature deadband=0.5")

    # 5. QML 单向绑定随 patch 刷新
    check("QML 单向绑定随 NovaStore.patch 刷新",
          "帧 20" in str(rs.property("statusText"))
          and abs(float(w.tagVal("voltage")) - tags.value("voltage")) < 1e-9
          and str(rs.property("qualitySummary")) == "good"
          and rs.property("statusTextColor") == w.property("tText"),
          f"statusText={rs.property('statusText')}")

    # 6. 状态规则优先级 + 报警求值
    def set_voltage(v: float) -> None:
        tags.inject("voltage", v)
        view.refresh()

    set_voltage(4.4)
    r_fault = (view.prop("cell_tower", "stateSlot"), list(view.active_alarms))
    set_voltage(4.25)
    r_warn = (view.prop("cell_tower", "stateSlot"), list(view.active_alarms),
              view.prop("cell_symbol", "statusText"))
    set_voltage(4.1)
    r_ok = (view.prop("cell_tower", "stateSlot"), list(view.active_alarms),
            view.prop("cell_symbol", "statusText"))
    check("StateRule 优先级合并 + 报警求值",
          r_fault == ("fault", ["high_voltage"])
          and r_warn == ("warning", ["high_voltage"], "电压偏高")
          and r_ok == ("normal", [], "运行正常"),
          f"4.4→{r_fault[0]} · 4.25→{r_warn[0]}/{r_warn[2]} · 4.1→{r_ok[0]}/{r_ok[2]}")

    # 7. Python↔QML 规则结果一致
    check("规则结果 Python↔QML 一致",
          w.prop("cell_tower", "stateSlot") == view.prop("cell_tower", "stateSlot")
          and w.stateCol(str(view.prop("cell_tower", "stateSlot"))) == w.property("tPos"),
          f"QML slot={w.prop('cell_tower', 'stateSlot')} · stateColor(normal)=positive")

    # 8. 手动注入与命令写（setTag 等价）
    tags.write("cmd_start", True)
    view.refresh()
    check("手动注入优先 + 命令写",
          tags.value("cmd_start") is True
          and "cell_started" in view.active_alarms
          and tags.diagnostics()["simulator"]["injections"] >= 3,
          f"cmd_start={tags.value('cmd_start')} · alarms={view.active_alarms}")

    # 9. 质量码降级：先复位命令变量，隔离出电压坏质量的独立影响
    tags.write("cmd_start", False)
    view.refresh()
    tags.set_quality("voltage", "bad")
    view.refresh()
    check("质量码降级 + 数据无效护栏",
          str(rs.property("qualitySummary")) == "degraded:voltage"
          and rs.property("statusTextColor") == w.property("tNeg")
          and view.hit_count == 0 and view.alarm_count == 0
          and view.quality_skips > 0 and tags.quality("voltage") == "bad",
          f"summary={rs.property('qualitySummary')} · hits={view.hit_count} · skips={view.quality_skips}")

    tags.set_quality("voltage", "good")
    view.refresh()
    check("质量码恢复", str(rs.property("qualitySummary")) == "good"
          and rs.property("statusTextColor") == w.property("tText"),
          f"summary={rs.property('qualitySummary')}")

    # 10. 确定性（同 seed 同 dt 序列）
    def walk(seed: int) -> list[float]:
        s = SimulatorEngine(seed=seed)
        s.bind(doc)
        return [round(x.value, 6) for f in [s.tick(0.1) for _ in range(20)]
                for x in f if x.tag == "voltage"]
    check("模拟器确定性", walk(99) == walk(99) and walk(99) != walk(7),
          "同 seed 序列一致 · 异 seed 序列可分")

    # 11. orbit store 诊断
    check("pyside-orbit 视图态诊断零违规",
          tags.diagnostics()["store_id"] == "hmi:tags"
          and view.diagnostics()["store_id"] == "hmi:runtime"
          and view.diagnostics()["violations_total"] == 0
          and view.diagnostics()["fields"] == 12
          and view.diagnostics()["computed"] == 3,
          f"tags={tags.diagnostics()['fields']}字段/{tags.diagnostics()['computed']}computed · "
          f"view={view.diagnostics()['fields']}字段/{view.diagnostics()['computed']}computed")

    # 12. 100 帧性能
    t0 = time.perf_counter()
    clock.pump(100)
    ms = (time.perf_counter() - t0) * 1000.0
    check("100 帧 10 Hz 刷新性能", ms <= 500.0,
          f"{ms:.1f} ms / 100 帧 = {ms / 100:.2f} ms/帧（门禁 5 ms/帧）")

    static_gates()
    regression_gates()
    errors = [m for m in MESSAGES if "ERROR" in m or "Error:" in m]
    check("QML 运行时 ERROR 零", not errors, "; ".join(errors[:3]) if errors else "0")
    print(f"\nP1 Runtime 离屏门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
