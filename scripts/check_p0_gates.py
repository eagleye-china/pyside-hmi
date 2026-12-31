# scripts/check_p0_gates.py
"""P0 图元库统一门禁：清单三向一致 · qmllint · Dogfooding · Nova 冻结面 · 离屏实跑 · API 冻结。

退出码：0 全绿；1 任一门禁失败。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
NOVA_ROOT = ROOT.parent / "pyside-nova"
QMLLINT = Path(sys.executable).parent / "Scripts" / "pyside6-qmllint.exe"

CHECKS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    CHECKS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def check_qmllint() -> None:
    qml_dir = ROOT / "src" / "pyside_hmi" / "qml"
    files = sorted((qml_dir / "Nova" / "HMI" / "Symbols").rglob("*.qml"))
    cmd = [str(QMLLINT), "-I", str(qml_dir), "-I", str(NOVA_ROOT / "src" / "pyside_nova" / "qml")]
    cmd += [str(f) for f in files]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    diag = (proc.stdout + proc.stderr).strip()
    record("qmllint 零 error 零 warning", proc.returncode == 0 and not diag,
           f"检查 {len(files)} 文件 · 诊断 {len(diag.splitlines())} 行")


def check_dogfooding() -> None:
    qml_symbols = ROOT / "src" / "pyside_hmi" / "qml" / "Nova" / "HMI" / "Symbols"
    hex_hits, layout_hits = [], []
    for qml in sorted(qml_symbols.rglob("*.qml")):
        text = qml.read_text(encoding="utf-8")
        if re.search(r'"#[0-9A-Fa-f]{6,8}"', text):
            hex_hits.append(qml.name)
        if "QtQuick.Layouts" in text:
            layout_hits.append(qml.name)
    record("Dogfooding 静态：零硬编码 hex / 零裸布局",
           not hex_hits and not layout_hits,
           f"hex={len(hex_hits)} · layouts={len(layout_hits)}")


def check_nova_freeze() -> None:
    api = NOVA_ROOT / "api" / "nova-api-2.0.0.json"
    if not api.is_file():
        record("pyside-nova 2.0.0 冻结面零漂移", False, "找不到冻结面文件")
        return
    data = json.loads(api.read_text(encoding="utf-8"))
    ok = data["counts"]["total"] == 161 and data["fingerprint"] == "4e1ffe57aa1352d7"
    record("pyside-nova 2.0.0 冻结面零漂移", ok,
           f"types={data['counts']['total']} · fingerprint={data['fingerprint']}")


def check_api_freeze() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from pyside_hmi.symbols import builtin_registry
    snap = builtin_registry().api_snapshot()
    saved = json.loads((ROOT / "api" / "hmi-api-1.0.0.json").read_text(encoding="utf-8"))
    ok = snap["fingerprint"] == saved["fingerprint"] and len(saved["types"]) == 21
    record("hmi-api-1.0.0.json 冻结面一致", ok,
           f"types={len(saved['types'])} · fingerprint={saved['fingerprint']}")


def check_unittest() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.run([PY, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    tail = [line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()][-3:]
    record("Python 契约单测", proc.returncode == 0, " | ".join(tail))


def check_offscreen_qml() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("QT_QUICK_BACKEND", "software")
    env.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    proc = subprocess.run([PY, str(ROOT / "scripts" / "p0_verify_qml.py")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    lines = [l for l in (proc.stdout + proc.stderr).splitlines() if l.strip()]
    record("离屏 QML 实例化 + 200 图元性能 + 配置驱动渲染",
           proc.returncode == 0, " ; ".join(lines[-5:]))


def main() -> int:
    check_qmllint()
    check_dogfooding()
    check_nova_freeze()
    check_api_freeze()
    check_unittest()
    check_offscreen_qml()
    failed = [name for name, ok, _ in CHECKS if not ok]
    print(f"\nP0 门禁汇总: {len(CHECKS) - len(failed)}/{len(CHECKS)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
