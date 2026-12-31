# scripts/check_p1_document.py
"""P1 文档模型门禁：双样例一致性 · 序列化往返 · 2000 图元文档性能 · P0 无回归。

退出码：0 全绿；1 任一失败。
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import ProjectDocument, ScreenElement  # noqa: E402
from pyside_hmi.symbols import builtin_registry  # noqa: E402

CHECKS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    CHECKS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def main() -> int:
    reg = builtin_registry()
    examples = ROOT / "examples" / "electrolyzer"
    docs = {}
    for name in ("cell_1.json", "cell_1_full.json"):
        doc = ProjectDocument.load(examples / name)
        docs[name] = doc
        issues = doc.validate(reg)
        record(f"样例 {name} 一致性检查", not issues,
               f"screens={len(doc.screens)} · elements={sum(len(s.elements) for s in doc.screens)} · issues={len(issues)}"
               + (f" ({'; '.join(str(i) for i in issues[:3])})" if issues else ""))

    for name, doc in docs.items():
        ok = ProjectDocument.from_dict(doc.to_dict()).to_dict() == doc.to_dict()
        record(f"样例 {name} 序列化往返", ok, "to_dict → from_dict → to_dict 完全一致" if ok else "不一致")

    doc = docs["cell_1_full.json"]
    t0 = time.perf_counter()
    for idx in range(2000):
        doc.add_element("cell_1", ScreenElement(
            f"bulk_{idx}", "basic.hmi_rect", "1.0.0",
            x=idx % 1920, y=(idx // 1920) * 10, w=8, h=8,
        ), reg)
    t1 = time.perf_counter()
    errors = doc.errors(reg)
    t2 = time.perf_counter()
    add_ms, validate_ms = (t1 - t0) * 1000.0, (t2 - t1) * 1000.0
    record("2000 图元文档构造与校验", add_ms <= 300.0 and validate_ms <= 100.0 and not errors,
           f"add={add_ms:.1f} ms (<=300) · validate={validate_ms:.1f} ms (<=100) · errors={len(errors)}")

    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_p0_gates.py")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    summary = [l for l in (proc.stdout + proc.stderr).splitlines() if "P0 门禁汇总" in l]
    record("P0 全量门禁零回归", proc.returncode == 0, summary[-1] if summary else "未取得汇总")

    failed = [n for n, ok, _ in CHECKS if not ok]
    print(f"\nP1 document 门禁汇总: {len(CHECKS) - len(failed)}/{len(CHECKS)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
