# scripts/p0_verify_qml.py
"""离屏实跑 P0 QML 门禁：21 图元实例化 + 200 图元加载耗时 + JSON 配置驱动渲染。

退出码：0 全通过；1 存在 QML ERROR 或渲染断言失败。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtCore import QObject, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from pyside_hmi import QML_ROOT, init_hmi  # noqa: E402
from pyside_hmi.symbols import builtin_registry  # noqa: E402

MESSAGES: list[str] = []
TOKENS: dict[str, object] = {}
HOLDER = QObject()


def handler(_mode, _ctx, message: str) -> None:
    MESSAGES.append(message)


def qml_errors() -> list[str]:
    return [m for m in MESSAGES if "ERROR" in m or "Error:" in m]


def load_tokens(engine: QQmlEngine) -> None:
    """从 QML 引擎真实单例读取令牌色，避免 Python 侧重复维护色表。"""
    qml = b"""
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi
QtObject {
    readonly property var colors: ({
        "NovaTheme.primary": NovaTheme.primary,
        "NovaTheme.negative": NovaTheme.negative,
        "NovaTheme.warning": NovaTheme.warning,
        "NovaTheme.positive": NovaTheme.positive,
        "NovaTheme.info": NovaTheme.info,
        "NovaTheme.surface": NovaTheme.surface,
        "NovaTheme.surfaceAlt": NovaTheme.surfaceAlt,
        "NovaTheme.outline": NovaTheme.outline,
        "NovaTheme.outlineStrong": NovaTheme.outlineStrong,
        "NovaTheme.textColor": NovaTheme.textColor,
        "NovaTheme.textMuted": NovaTheme.textMuted,
        "Hmi.HmiSafetyPalette.ok": Hmi.HmiSafetyPalette.ok,
        "Hmi.HmiSafetyPalette.warning": Hmi.HmiSafetyPalette.warning,
        "Hmi.HmiSafetyPalette.alarm": Hmi.HmiSafetyPalette.alarm,
        "Hmi.HmiSafetyPalette.offline": Hmi.HmiSafetyPalette.offline,
        "Hmi.HmiSafetyPalette.info": Hmi.HmiSafetyPalette.info
    })
}
"""
    comp = QQmlComponent(engine)
    comp.setData(qml, QUrl())
    if comp.isError():
        raise RuntimeError("令牌探针加载失败: " + "; ".join(e.toString() for e in comp.errors()))
    probe = comp.create()
    colors = probe.property("colors")
    TOKENS.update(colors.toVariant() if hasattr(colors, "toVariant") else colors)


def resolve(value: object) -> object:
    if isinstance(value, str) and value in TOKENS:
        return TOKENS[value]
    return value


def create_symbol(engine: QQmlEngine, qml_component: str, props: dict | None = None):
    path = Path(QML_ROOT) / qml_component
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(path)))
    if component.isError():
        raise RuntimeError("; ".join(e.toString() for e in component.errors()))
    obj = component.create()
    if obj is None:
        raise RuntimeError(f"实例化失败: {qml_component}")
    obj.setParent(HOLDER)
    for key, value in (props or {}).items():
        resolved = resolve(value)
        if not obj.setProperty(key, resolved):
            raise RuntimeError(f"属性不可写: {qml_component}.{key} <- {value!r}")
    return obj


def main() -> int:
    from PySide6.QtCore import qInstallMessageHandler
    qInstallMessageHandler(handler)

    app = QGuiApplication(sys.argv[:1])
    engine = QQmlEngine()
    init_hmi(engine)
    load_tokens(engine)
    reg = builtin_registry()

    failures: list[str] = []

    # 1. 21 图元逐一离屏实例化
    for manifest in reg.all():
        try:
            create_symbol(engine, manifest.qmlComponent, manifest.defaults())
        except Exception as exc:  # noqa: BLE001
            failures.append(f"[{manifest.id}] {exc}")
            print("FAIL:", failures[-1])
    print(f"[QML] 21 图元实例化: {21 - len([f for f in failures if f.startswith('[') and 'render' not in f])}/21")

    # 2. 200 图元加载耗时（目标 <= 600 ms）
    t0 = time.perf_counter()
    for idx in range(200):
        create_symbol(engine, "Nova/HMI/Symbols/Primitives/HmiRect.qml", {"radius": idx % 8})
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"[PERF] 200 图元加载耗时: {elapsed_ms:.1f} ms (目标 <= 600 ms)")
    if elapsed_ms > 600.0:
        failures.append(f"200 图元加载耗时超限: {elapsed_ms:.1f} ms")

    # 3. JSON 配置驱动渲染 1# 电解槽画面（0 行业务 QML）
    doc = json.loads((ROOT / "examples" / "electrolyzer" / "cell_1.json").read_text(encoding="utf-8"))
    variables = {v["id"]: v.get("value") for v in doc["variables"]}
    screen = doc["screens"][0]
    rendered: dict[str, object] = {}
    for element in screen["elements"]:
        manifest = reg.get(element["typeId"])
        if manifest.version != element["typeVersion"]:
            failures.append(f"类型版本不匹配: {element['id']}")
            continue
        props = dict(manifest.defaults())
        props.update(element.get("props", {}))
        for prop_name, var_id in element.get("bindings", {}).items():
            if var_id not in variables:
                failures.append(f"绑定变量不存在: {element['id']}.{prop_name} -> {var_id}")
                continue
            props[prop_name] = variables[var_id]
        try:
            rendered[element["id"]] = create_symbol(engine, manifest.qmlComponent, props)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"[render {element['id']}] {exc}")
            print("FAIL:", failures[-1])

    cell = rendered.get("cell_symbol")
    if cell is not None:
        v = cell.property("voltage")
        t = cell.property("temperature")
        print(f"[CONFIG] 1# 电解槽配置驱动: voltage={v} V, temperature={t} °C")
        if abs(float(v) - 4.10) > 1e-6 or abs(float(t) - 960.0) > 1e-6:
            failures.append("电解槽绑定变量未正确落到 QML 属性")

    gauge = rendered.get("cell_gauge")
    if gauge is not None:
        gv = float(gauge.property("value"))
        print(f"[CONFIG] 槽电压仪表配置驱动: value={gv}")
        if abs(gv - 4.10) > 1e-6:
            failures.append("仪表绑定变量未正确落到 QML 属性")

    errors = qml_errors()
    if errors:
        failures.extend("QML ERROR: " + e for e in errors[:10])

    print(f"[QML] 运行时 ERROR: {len(errors)}")
    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("[PASS] P0 离屏 QML 全部门禁通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
