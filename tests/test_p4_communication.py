# tests/test_p4_communication.py
"""§8 P4 通信与安全首切片 L2 内核契约单测（纯 Python 零 Qt）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import (  # noqa: E402
    CONNECTION_KINDS, CONNECTION_STATES, ROLE_ORDER, SECURITY_ROLES,
    AddressRegistry, AuditEntry, CommunicationError, Connection,
    ConnectionAdapter, ProjectDocument, QualitySample, TagVariable, WriteGuard,
)

EXAMPLES = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"


def load_doc() -> ProjectDocument:
    return ProjectDocument.load(EXAMPLES)


class AdapterTests(unittest.TestCase):
    def test_state_machine(self):
        a = ConnectionAdapter(Connection("plc1", "modbus-tcp", 20))
        self.assertEqual(a.state, "offline")
        self.assertFalse(a.online)
        self.assertEqual(a.mark_online(), "online")
        self.assertTrue(a.online)
        a.mark_degraded()
        a.mark_offline()
        a.mark_failed()
        self.assertEqual(a.diagnostics()["transitions"],
                         ["offline", "online", "degraded", "offline", "failed"])
        self.assertEqual(a.kind, "modbus-tcp")
        self.assertEqual(a.diagnostics()["pollHz"], 20)

    def test_invalid_state_and_kind(self):
        with self.assertRaises(CommunicationError):
            ConnectionAdapter("x").set_state("bogus")
        with self.assertRaises(CommunicationError):
            ConnectionAdapter("x", "bogus-kind")

    def test_all_kinds_accepted(self):
        for kind in CONNECTION_KINDS:
            self.assertEqual(ConnectionAdapter(kind, kind).kind, kind)

    def test_online_uses_incoming_quality(self):
        a = ConnectionAdapter("sim")
        a.mark_online()
        samples = a.tick({"voltage": 4.1, "temperature": 960.0},
                         qualities={"temperature": "uncertain"})
        self.assertEqual([s.quality for s in samples], ["good", "uncertain"])
        self.assertEqual(a.invalid_count, 1)

    def test_disconnect_forces_bad_quality(self):
        a = ConnectionAdapter("sim")
        a.mark_online()
        for state in ("offline", "connecting", "failed"):
            a.set_state(state)
            samples = a.tick({"voltage": 4.1}, qualities={"voltage": "good"})
            self.assertEqual(samples[0].quality, "bad")
            self.assertFalse(samples[0].valid)
            self.assertEqual(a.invalid_count, 1)

    def test_degraded_forces_uncertain(self):
        a = ConnectionAdapter("sim")
        a.mark_degraded()
        self.assertEqual(a.tick({"voltage": 4.1})[0].quality, "uncertain")
        self.assertEqual(
            a.tick({"voltage": 4.1}, qualities={"voltage": "bad"})[0].quality,
            "bad")

    def test_invalid_incoming_quality_rejected(self):
        a = ConnectionAdapter("sim")
        a.mark_online()
        with self.assertRaises(CommunicationError):
            a.tick({"v": 1}, qualities={"v": "nonsense"})

    def test_quality_sample_contract(self):
        self.assertEqual(QualitySample("v", 1, "good").to_dict()["valid"], True)
        with self.assertRaises(CommunicationError):
            QualitySample("v", 1, "bogus")


class AddressTests(unittest.TestCase):
    def test_reference_project_no_conflict(self):
        reg = AddressRegistry(load_doc())
        self.assertEqual(reg.conflicts(), [])
        self.assertEqual(reg.owner("sim", "sim:voltage"), "voltage")
        self.assertEqual(reg.diagnostics()["conflicts"], [])

    def test_conflict_detection(self):
        doc = load_doc()
        doc.variables.append(TagVariable(
            "voltage_dup", connection="sim", address="sim:voltage"))
        reg = AddressRegistry(doc)
        conflicts = reg.conflicts()
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0].connection, "sim")
        self.assertEqual(conflicts[0].address, "sim:voltage")
        self.assertEqual(conflicts[0].variables, ("voltage", "voltage_dup"))
        self.assertIsNone(reg.owner("sim", "sim:voltage"))

    def test_bind_replaces_mapping(self):
        reg = AddressRegistry([TagVariable("v1", connection="c", address="1")])
        self.assertEqual(reg.diagnostics()["addresses"], 1)
        reg.bind([TagVariable("v2", connection="c2", address="2")])
        self.assertEqual(reg.owner("c", "1"), None)
        self.assertEqual(reg.owner("c2", "2"), "v2")


class WriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = WriteGuard()

    def test_role_order_single_source(self):
        self.assertEqual(tuple(r for r in ROLE_ORDER if r in SECURITY_ROLES),
                         ROLE_ORDER)
        self.assertEqual(set(ROLE_ORDER), SECURITY_ROLES)
        self.assertIn("online", CONNECTION_STATES)

    def test_role_hierarchy(self):
        self.assertFalse(self.guard.authorize(
            role="guest", target="cmd_start", required_role="engineer").ok)
        self.assertFalse(self.guard.authorize(
            role="operator", target="cmd_start", required_role="engineer").ok)
        self.assertTrue(self.guard.authorize(
            role="engineer", target="cmd_start", required_role="engineer").ok)

    def test_confirm_not_bypassable(self):
        denied = self.guard.authorize(role="engineer", target="cmd_start",
                                      confirm=True, confirmed=False)
        self.assertFalse(denied.ok)
        self.assertIn("二次确认", denied.reason)
        granted = self.guard.authorize(role="engineer", target="cmd_start",
                                       confirm=True, confirmed=True)
        self.assertTrue(granted.ok)

    def test_audit_same_transaction(self):
        denied = self.guard.authorize(role="guest", target="cmd_start",
                                      required_role="engineer", value=True)
        self.assertFalse(denied.ok)
        self.assertIsInstance(denied, AuditEntry)
        self.assertEqual(len(self.guard.entries), 1)
        self.assertEqual(self.guard.diagnostics()["denied"], 1)
        self.assertEqual(self.guard.to_dict_list()[0]["seq"], 1)
        self.guard.authorize(role="engineer", target="cmd_start")
        d = self.guard.diagnostics()
        self.assertEqual((d["total"], d["granted"], d["denied"]), (2, 1, 1))

    def test_unknown_role_audited(self):
        e = self.guard.authorize(role="root", target="cmd_start")
        self.assertFalse(e.ok)
        self.assertIn("非法", e.reason)


class NoSideEffectTests(unittest.TestCase):
    def test_p4_kernel_does_not_touch_document(self):
        doc = load_doc()
        before = doc.to_dict()
        a = ConnectionAdapter("sim")
        a.mark_degraded()
        a.tick({"voltage": 4.1})
        AddressRegistry(doc).conflicts()
        WriteGuard().authorize(role="engineer", target="cmd_start")
        self.assertEqual(doc.to_dict(), before)


if __name__ == "__main__":
    unittest.main()
