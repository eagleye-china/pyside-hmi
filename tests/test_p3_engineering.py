# tests/test_p3_engineering.py
"""P3 博途级工程 L2 内核契约单测（纯 Python 零 Qt）。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import (  # noqa: E402
    ActionPipeline, AlarmEngine, CommandStack, EngineeringValidator,
    MasterInheritance, NhmPack, NhmPackError, Problem, ProjectDocument,
    ScreenElement, TypeInstanceDiff,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402

EXAMPLES = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"


def load_doc() -> ProjectDocument:
    return ProjectDocument.load(EXAMPLES)


class MasterTests(unittest.TestCase):
    def test_chain_and_dependents(self):
        doc = load_doc()
        m = MasterInheritance(doc)
        self.assertEqual(m.chain("cell_1"), ["cell_1", "master_default"])
        self.assertEqual(m.chain("master_default"), ["master_default"])
        self.assertEqual(m.dependents("master_default"), ["cell_1"])
        self.assertEqual(m.cycles(), [])

    def test_cycle_detection(self):
        doc = load_doc()
        doc.screens[0].masterId = "cell_1"   # master_default -> cell_1 -> master_default
        m = MasterInheritance(doc)
        cycles = m.cycles()
        self.assertTrue(cycles)
        self.assertIn("master_default", cycles[0])

    def test_inherited_elements_projection(self):
        doc = load_doc()
        master = doc.get_screen("master_default")
        master.elements.append(ScreenElement(
            "m_title", "basic.hmi_text", "1.0.0", x=10, y=10, w=100, h=30))
        m = MasterInheritance(doc)
        inh = m.inherited_elements("cell_1")
        self.assertEqual(len(inh), 1)
        self.assertEqual(inh[0].source_screen, "master_default")
        self.assertEqual(inh[0].element.id, "m_title")
        self.assertEqual(inh[0].depth, 1)

    def test_incremental_sync(self):
        doc = load_doc()
        m = MasterInheritance(doc)
        self.assertEqual(m.snapshot(), 0)
        self.assertFalse(m.sync("master_default").changed)
        master = doc.get_screen("master_default")
        master.elements.append(ScreenElement(
            "m_new", "basic.hmi_text", "1.0.0", x=0, y=0, w=50, h=20))
        rep = m.sync("master_default")
        self.assertTrue(rep.changed)
        self.assertEqual(rep.added, ["m_new"])
        self.assertEqual(rep.dependents, ["cell_1"])
        master.elements[0].w = 200
        rep2 = m.sync("master_default")
        self.assertEqual(rep2.updated, ["m_new"])
        master.elements.clear()
        self.assertEqual(m.sync("master_default").removed, ["m_new"])


class TypeInstanceTests(unittest.TestCase):
    def setUp(self):
        self.doc = load_doc()
        self.reg = builtin_registry()
        self.diff = TypeInstanceDiff(self.doc, self.reg)
        self.target = self.reg.get("basic.hmi_text").to_dict()
        self.target["version"] = "1.1.0"
        self.target["properties"] = dict(self.target["properties"])
        self.target["properties"]["newProp"] = {"type": "string", "default": "x"}

    def test_preview_writes_nothing(self):
        before = self.doc.to_dict()
        diffs = self.diff.preview("basic.hmi_text", self.target)
        self.assertEqual(len(diffs), 1)
        self.assertIn("newProp", diffs[0].added)
        self.assertTrue(diffs[0].has_diff)
        self.assertEqual(self.doc.to_dict(), before)

    def test_follow_is_reversible(self):
        stack = CommandStack(self.doc)
        diffs = self.diff.follow("basic.hmi_text", self.target, stack)
        self.assertEqual(len(diffs), 1)
        self.assertEqual(self.doc.get_element("cell_1", "cell_title").typeVersion,
                         "1.1.0")
        self.assertEqual(stack.undo_depth, 1)
        stack.undo()
        self.assertEqual(self.doc.get_element("cell_1", "cell_title").typeVersion,
                         "1.0.0")
        self.assertEqual(self.doc.to_dict(), load_doc().to_dict())

    def test_detach_instances_not_followed(self):
        el = self.doc.get_element("cell_1", "cell_title")
        el.symbolMode = "detach"
        diffs = self.diff.preview("basic.hmi_text", self.target)
        self.assertEqual(diffs, [])


class AlarmTests(unittest.TestCase):
    def test_analog_and_discrete(self):
        eng = AlarmEngine(load_doc())
        ev = eng.evaluate({"voltage": 4.3, "cmd_start": True})
        ids = {e.alarm_id for e in ev.raised}
        self.assertEqual(ids, {"high_voltage", "cell_started"})
        self.assertEqual(len(ev.active), 2)
        self.assertEqual(eng.active_ids, ["cell_started", "high_voltage"])

    def test_bad_quality_suppressed(self):
        eng = AlarmEngine(load_doc())
        ev = eng.evaluate({"voltage": 9.0}, qualities={"voltage": "bad"})
        self.assertEqual(ev.raised, [])
        self.assertIn("high_voltage", ev.suppressed)

    def test_clear_transition(self):
        eng = AlarmEngine(load_doc())
        eng.evaluate({"voltage": 4.3})
        ev = eng.evaluate({"voltage": 4.0})
        self.assertIn("high_voltage", ev.cleared)
        self.assertEqual(ev.active, [])

    def test_priority_order(self):
        eng = AlarmEngine(load_doc())
        ev = eng.evaluate({"voltage": 4.3, "cmd_start": True})
        self.assertEqual([e.priority for e in ev.active], [5, 2])


class ActionTests(unittest.TestCase):
    def test_validate_clean_reference(self):
        self.assertEqual(ActionPipeline(load_doc()).validate(), [])

    def test_validate_bad_target_and_tag(self):
        doc = load_doc()
        el = doc.get_element("cell_1", "cell_symbol")
        el.actions = {"clicked": [
            {"kind": "navigate", "target": "missing"},
            {"kind": "setTag", "tag": "missing"},
            {"kind": "bogus"},
        ]}
        problems = ActionPipeline(doc).validate()
        codes = {p.code for p in problems}
        self.assertEqual(codes, {"ACTION_TARGET", "ACTION_TAG", "ACTION_KIND"})
        self.assertTrue(all(p.element_id == "cell_symbol" for p in problems))

    def test_confirm_and_role_gate(self):
        pipe = ActionPipeline(load_doc())
        acts = [{"kind": "setTag", "tag": "cmd_start", "value": True}]
        sec = {"writeRole": "engineer", "confirm": True}
        self.assertFalse(pipe.run(acts, security=sec)[0].ok)
        self.assertFalse(pipe.run(acts, role="operator", confirmed=True,
                                  security=sec)[0].ok)
        self.assertTrue(pipe.run(acts, role="engineer", confirmed=True,
                                 security=sec)[0].ok)

    def test_macro_executable_and_guarded(self):
        """P3 受限宏切片后：macro 可执行，但派生动作仍受同一权限/确认守卫。"""
        pipe = ActionPipeline(load_doc())
        macro = {"kind": "macro", "script": [
            {"op": "setTag", "tag": "cmd_start", "value": True}]}
        sec = {"writeRole": "engineer", "confirm": True}
        denied = pipe.run([macro], role="operator", confirmed=True, security=sec)
        self.assertFalse(denied[0].ok)
        self.assertIn("无权写", denied[1].detail)
        allowed = pipe.run([macro], role="engineer", confirmed=True, security=sec)
        self.assertTrue(all(r.ok for r in allowed))
        self.assertEqual([r.kind for r in allowed], ["macro", "setTag"])

    def test_popup_target_kind_validation(self):
        doc = load_doc()
        pipe = ActionPipeline(doc)
        self.assertTrue(pipe.run([{"kind": "popup", "target": "popup_alarm"}])[0].ok)
        self.assertFalse(pipe.run([{"kind": "popup", "target": "cell_1"}])[0].ok)
        el = doc.get_element("cell_1", "cell_symbol")
        el.actions = {"clicked": [{"kind": "popup", "target": "cell_1"}]}
        self.assertIn("ACTION_POPUP_TARGET", {p.code for p in pipe.validate()})


class ValidatorTests(unittest.TestCase):
    def test_reference_project_clean(self):
        doc = load_doc()
        v = EngineeringValidator(doc, builtin_registry())
        self.assertEqual(v.errors(), [])
        self.assertEqual(v.summary()["errors"], 0)

    def test_located_problem(self):
        doc = load_doc()
        el = doc.get_element("cell_1", "cell_gauge")
        el.bindings["value"] = "unknown_var"
        v = EngineeringValidator(doc, builtin_registry())
        errs = v.errors()
        self.assertTrue(errs)
        self.assertTrue(any(p.element_id == "cell_gauge" for p in errs))

    def test_summary_counts(self):
        doc = load_doc()
        v = EngineeringValidator(doc, builtin_registry())
        s = v.summary()
        self.assertEqual(s["total"], s["errors"] + s["warnings"])


class PackTests(unittest.TestCase):
    def setUp(self):
        self.doc = load_doc()
        self.path = Path(tempfile.gettempdir()) / "nova_p3_test.nhmpack"

    def tearDown(self):
        if self.path.exists():
            os.remove(self.path)

    def test_roundtrip(self):
        info = NhmPack.pack(self.doc, self.path)
        doc2, info2 = NhmPack.unpack(self.path)
        self.assertEqual(doc2.to_dict(), self.doc.to_dict())
        self.assertEqual(info.project_sha256, info2.project_sha256)
        self.assertEqual(info2.count, 1)

    def test_path_traversal_rejected(self):
        evil = Path(tempfile.gettempdir()) / "nova_p3_evil_test.nhmpack"
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("../evil.txt", "x")
            zf.writestr("manifest.json", "{}")
        try:
            with self.assertRaises(NhmPackError):
                NhmPack.inspect(evil)
        finally:
            evil.unlink(missing_ok=True)

    def test_tamper_rejected(self):
        NhmPack.pack(self.doc, self.path)
        with zipfile.ZipFile(self.path, "r") as zf:
            entries = {n: zf.read(n) for n in zf.namelist()}
        entries["project.hmi.json"] += b" "
        tam = Path(tempfile.gettempdir()) / "nova_p3_tamper_test.nhmpack"
        with zipfile.ZipFile(tam, "w", zipfile.ZIP_DEFLATED) as zf:
            for n, b in entries.items():
                zf.writestr(n, b)
        try:
            with self.assertRaises(NhmPackError):
                NhmPack.unpack(tam)
        finally:
            tam.unlink(missing_ok=True)

    def test_memory_pack(self):
        buf = NhmPack.roundtrip_bytes(self.doc)
        self.assertGreater(len(buf.getvalue()), 100)


if __name__ == "__main__":
    unittest.main()
