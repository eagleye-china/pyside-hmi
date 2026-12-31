# scripts/p4_verify_communication.py
"""§8 P4 通信与安全首切片 · L2 内核门禁（2026-12-31）。

与 §8 P3「受限宏后续切片」**并行推进**的 P4 groundwork 验收。按 §9.3
「避免半成品入库」，只验收可独立单测的 L2 内核与静态边界，**不宣称 P4
全阶段收官**：真实 Modbus TCP / MQTT / OPC UA 协议适配器、报警确认历史、
``check_cve.py`` 依赖审计与 QML 通信面板仍属后续切片。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
NOVA_ROOT = ROOT.parent / "pyside-nova"
sys.path.insert(0, str(SRC))

from pyside_hmi.core import (  # noqa: E402
    CONNECTION_KINDS, CONNECTION_STATES, ROLE_ORDER, SECURITY_ROLES,
    AddressRegistry, Connection, ConnectionAdapter, ProjectDocument,
    TagVariable, WriteGuard,
)

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


def main() -> int:
    doc = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    before = doc.to_dict()

    # ---- 1. L2 零 Qt 与单一事实源 ----------------------------------------
    src = (SRC / "pyside_hmi" / "core" / "communication.py").read_text(encoding="utf-8")
    check("P4 内核零 Qt 依赖（L2 纯 Python）",
          "PySide6" not in src and "pyside_orbit" not in src
          and "from .document import" in src,
          "无 PySide6 / pyside_orbit 导入 · 复用 document 契约")
    check("契约常量单一事实源",
          set(ROLE_ORDER) == SECURITY_ROLES
          and "online" in CONNECTION_STATES
          and "modbus-tcp" in CONNECTION_KINDS
          and "opc-ua" in CONNECTION_KINDS,
          f"roles={ROLE_ORDER} · states={CONNECTION_STATES} · kinds={len(CONNECTION_KINDS)}")

    # ---- 2. 连接状态机 + 断线降级 ----------------------------------------
    a = ConnectionAdapter(Connection("plc1", "modbus-tcp", 20))
    a.mark_online()
    online = a.tick({"voltage": 4.10}, qualities={"voltage": "good"})
    check("在线状态传播传入质量码",
          online[0].quality == "good" and online[0].valid,
          f"quality={online[0].quality}")
    downgrade = {}
    for state in ("offline", "connecting", "degraded", "failed"):
        a.set_state(state)
        downgrade[state] = a.tick({"voltage": 4.10})[0].quality
    check("断线降级：灰显 + 数据无效",
          downgrade == {"offline": "bad", "connecting": "bad",
                        "degraded": "uncertain", "failed": "bad"}
          and a.invalid_count == 1,
          f"downgrade={downgrade} · invalid={a.invalid_count}")
    check("状态转移链可审计",
          a.diagnostics()["transitions"] == ["offline", "online", "offline",
                                             "connecting", "degraded", "failed"],
          f"transitions={a.diagnostics()['transitions']}")

    # ---- 3. 地址冲突检测 -------------------------------------------------
    reg = AddressRegistry(doc)
    check("参考工程地址无冲突",
          not reg.conflicts() and reg.owner("sim", "sim:voltage") == "voltage",
          f"addresses={reg.diagnostics()['addresses']}")
    probe = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    probe.variables.append(TagVariable(
        "voltage_dup", connection="sim", address="sim:voltage"))
    conflicts = AddressRegistry(probe).conflicts()
    check("地址冲突可定位到连接/地址/变量",
          len(conflicts) == 1 and conflicts[0].connection == "sim"
          and conflicts[0].address == "sim:voltage"
          and conflicts[0].variables == ("voltage", "voltage_dup"),
          f"conflict={conflicts[0].to_dict() if conflicts else None}")

    # ---- 4. RBAC 写授权与审计同事务 --------------------------------------
    guard = WriteGuard()
    denied = guard.authorize(role="operator", target="cmd_start", value=True,
                             required_role="engineer", confirm=True,
                             confirmed=False)
    granted = guard.authorize(role="engineer", target="cmd_start", value=True,
                              required_role="engineer", confirm=True,
                              confirmed=True)
    check("未授权写被拒且审计记录与业务同事务",
          not denied.ok and granted.ok
          and len(guard.entries) == 2
          and guard.to_dict_list()[0]["ok"] is False
          and guard.diagnostics()["denied"] == 1
          and guard.diagnostics()["granted"] == 1,
          f"denied={denied.reason} · granted={granted.reason}")
    check("二次确认不可关闭",
          "二次确认" in denied.reason or "无权写" in denied.reason,
          f"reason={denied.reason}")

    # ---- 5. 零副作用 + 冻结面 --------------------------------------------
    check("P4 内核不写文档（to_dict 零漂移）", doc.to_dict() == before,
          "参考工程快照一致")
    nova_api = json.loads((NOVA_ROOT / "api" / "nova-api-2.0.0.json").read_text(encoding="utf-8"))
    hmi_api = json.loads((ROOT / "api" / "hmi-api-1.0.0.json").read_text(encoding="utf-8"))
    check("冻结面零漂移",
          nova_api["counts"]["total"] == 161
          and nova_api["fingerprint"] == "4e1ffe57aa1352d7"
          and len(hmi_api["types"]) == 21
          and hmi_api["fingerprint"] == "485f322758ad",
          f"nova 161/{nova_api['fingerprint']} · hmi 21/{hmi_api['fingerprint']}")

    # ---- 6. 全量单测 + compileall ---------------------------------------
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    ut = subprocess.run([sys.executable, "-m", "unittest", "discover",
                         "-s", str(ROOT / "tests")],
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env)
    cc = subprocess.run([sys.executable, "-m", "compileall", "-q", str(SRC)],
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env)
    check("全量单测 + compileall", ut.returncode == 0 and cc.returncode == 0,
          f"unittest={'PASS' if ut.returncode == 0 else 'FAIL'} · "
          f"compileall={'PASS' if cc.returncode == 0 else 'FAIL'} · "
          f"{ut.stderr.strip().splitlines()[-1] if ut.stderr.strip() else ''}")

    print("\n阶段账实校准：本批为 §8 P4 通信/RBAC 的 L2 内核首切片，与 §8 P3 "
          "受限宏后续切片并行推进；真实协议适配器、报警确认历史、check_cve.py "
          "与 QML 通信面板仍属后续切片，不改写阶段表。")
    print(f"\nP4 通信内核门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
