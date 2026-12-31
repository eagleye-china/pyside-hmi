# tests/test_runtime_core.py
"""P1 TagStore + Simulator + StateRule 运行视图：L2 纯 Python 契约单测。

覆盖：四波形与确定性、帧合并、质量码通道、死区、scale、命令写、
白名单 AST 表达式、规则优先级合并、绑定解析、报警求值、质量码护栏与文档隔离。
"""
from __future__ import annotations

import copy
import unittest
from pathlib import Path

from pyside_hmi.core import ProjectDocument
from pyside_hmi.core.expression import ExpressionCompiler, ExpressionError
from pyside_hmi.core.simulator import SimSample, SimulatorEngine, SimulatorError
from pyside_hmi.core.state_rules import StateRuleEngine
from pyside_hmi.core.tags import TagError, TagStore
from pyside_hmi.symbols import builtin_registry

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"


def wave_doc() -> ProjectDocument:
    """自建最小工程：四波形 + 一个无 sim 的 bool 命令变量。"""
    return ProjectDocument.from_dict({
        "schemaVersion": "1.0.0",
        "manifest": {"id": "wave", "name": "波形测试", "theme": "deepspace",
                     "canvasBase": {"width": 1920, "height": 1080}},
        "connections": [{"id": "sim", "kind": "simulator", "pollHz": 10}],
        "variables": [
            {"id": "s", "type": "float", "value": 50.0, "connection": "sim",
             "address": "sim:s", "sim": {"wave": "sine", "min": 0, "max": 100, "period": 10}},
            {"id": "r", "type": "float", "value": 50.0, "connection": "sim",
             "address": "sim:r", "sim": {"wave": "random", "min": 0, "max": 100, "step": 1}},
            {"id": "st", "type": "float", "value": 0.0, "connection": "sim",
             "address": "sim:st", "sim": {"wave": "step", "min": 0, "max": 100, "period": 1}},
            {"id": "m", "type": "float", "value": 7.0, "connection": "sim",
             "address": "sim:m", "sim": {"wave": "manual", "min": 0, "max": 100}},
            {"id": "b", "type": "bool", "value": False, "connection": "sim", "address": "sim:b"},
        ],
        "screens": [{"id": "s1", "name": "画面", "kind": "base", "elements": []}],
    })


class SimulatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = wave_doc()
        self.sim = SimulatorEngine(seed=42)
        self.sim.bind(self.doc)

    def test_sine_bounds_and_phase(self) -> None:
        values = []
        for _ in range(20):
            for s in self.sim.tick(0.5):
                if s.tag == "s":
                    values.append(s.value)
        self.assertTrue(all(0.0 <= v <= 100.0 for v in values))
        # t=2.5 (period/4) 应达到峰值
        s2 = SimulatorEngine(seed=1)
        s2.bind(self.doc)
        peaks = [s.value for f in [s2.tick(0.5) for _ in range(5)] for s in f if s.tag == "s"]
        self.assertAlmostEqual(peaks[-1], 100.0, places=6)

    def test_step_wave(self) -> None:
        got = []
        for _ in range(4):
            for s in self.sim.tick(0.5):
                if s.tag == "st":
                    got.append(s.value)
        # period=1：t=0.5 属 [0,1) → min；t=1.0/1.5 属 [1,2) → max；t=2.0 → min
        self.assertEqual(got, [0.0, 100.0, 100.0, 0.0])

    def test_random_walk_is_deterministic_and_bounded(self) -> None:
        def walk(seed: int) -> list[float]:
            s = SimulatorEngine(seed=seed)
            s.bind(self.doc)
            return [x.value for f in [s.tick(0.1) for _ in range(30)]
                    for x in f if x.tag == "r"]
        a, b = walk(42), walk(42)
        self.assertEqual(a, b)
        self.assertNotEqual(a, walk(7))
        self.assertTrue(all(0.0 <= v <= 100.0 for v in a))
        # 步长上限为量程 1/4（此处 span=100 → 25），实际 step=1
        self.assertTrue(all(abs(a[i + 1] - a[i]) <= 1.0 + 1e-9 for i in range(len(a) - 1)))

    def test_manual_wave_only_via_injection(self) -> None:
        frames = [self.sim.tick(0.1) for _ in range(3)]
        mvals = [s.value for f in frames for s in f if s.tag == "m"]
        self.assertEqual(mvals, [7.0, 7.0, 7.0])
        self.sim.inject("m", 33.0)
        f = self.sim.tick(0.1)
        self.assertEqual([s.value for s in f if s.tag == "m"], [33.0])
        self.assertEqual(self.sim.current("m"), (33.0, "good"))

    def test_frame_merging_and_injection_priority(self) -> None:
        self.sim.inject("s", 11.0)
        self.sim.inject("s", 22.0)  # 同帧覆盖，合并为最终值
        frame = self.sim.tick(0.1)
        by_tag = {s.tag: s.value for s in frame}
        self.assertEqual(by_tag["s"], 22.0)
        self.assertEqual(len(frame), len({s.tag for s in frame}))
        self.assertGreaterEqual(self.sim.diagnostics()["merged"], 1)

    def test_quality_channel_flip_emits_sample(self) -> None:
        self.sim.set_quality("m", "bad")
        f = self.sim.tick(0.1)
        self.assertIn(("m", "bad"), [(s.tag, s.quality) for s in f])
        self.assertEqual([s.value for s in f if s.tag == "m"], [7.0])
        self.sim.set_quality("m", "good")
        f2 = self.sim.tick(0.1)
        self.assertIn(("m", "good"), [(s.tag, s.quality) for s in f2])

    def test_invalid_calls_rejected(self) -> None:
        with self.assertRaises(SimulatorError):
            self.sim.tick(0.0)
        with self.assertRaises(SimulatorError):
            self.sim.inject("nope", 1)
        with self.assertRaises(SimulatorError):
            self.sim.set_quality("m", "broken")
        with self.assertRaises(SimulatorError):
            self.sim.inject("m", float("nan"))


class TagStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = wave_doc()
        self.tags = TagStore()
        self.tags.bind(self.doc)

    def test_deadband_suppression(self) -> None:
        self.tags.apply([SimSample("s", 50.1, "good")], timestamp=0.1)
        # 默认 deadband=0，微小变化也发布；显式设置死区做验证
        self.tags._tags["s"].deadband = 0.5
        changed = self.tags.apply([SimSample("s", 50.2, "good")], timestamp=0.2)
        self.assertEqual(changed, ())
        self.assertAlmostEqual(self.tags.value("s"), 50.1)
        changed = self.tags.apply([SimSample("s", 50.8, "good")], timestamp=0.3)
        self.assertEqual(changed, ("s",))
        self.assertAlmostEqual(self.tags.value("s"), 50.8)
        self.assertGreaterEqual(self.tags.diagnostics()["suppressed"], 1)

    def test_quality_change_overrides_deadband(self) -> None:
        self.tags._tags["s"].deadband = 100.0
        changed = self.tags.apply([SimSample("s", 50.1, "bad")], timestamp=0.1)
        self.assertEqual(changed, ("s",))
        self.assertEqual(self.tags.quality("s"), "bad")

    def test_scale_and_values_dict(self) -> None:
        self.tags._tags["s"].scale = 2.0
        self.tags.write("s", 10.0)
        self.assertEqual(self.tags.value("s"), 20.0)
        self.assertEqual(self.tags.raw_value("s"), 10.0)
        self.assertEqual(self.tags.values_dict()["s"], 20.0)
        self.assertEqual(self.tags.units_dict()["s"], "")

    def test_write_bypasses_deadband(self) -> None:
        self.tags._tags["s"].deadband = 1000.0
        self.assertTrue(self.tags.write("b", True))
        self.assertEqual(self.tags.changed_tags(), ("b",))
        self.assertTrue(self.tags.value("b"))
        self.assertEqual(self.tags.diagnostics()["writes"], 1)

    def test_unknown_tag_rejected(self) -> None:
        with self.assertRaises(TagError):
            self.tags.value("missing")
        with self.assertRaises(TagError):
            self.tags.write("missing", 1)


class ExpressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = ExpressionCompiler()

    def test_arithmetic_compare_boolean(self) -> None:
        ctx = {"voltage": 4.3, "temperature": 960.0, "cmd_start": True}
        self.assertTrue(self.c.evaluate_bool("voltage > 4.2 && cmd_start == true", ctx))
        self.assertTrue(self.c.evaluate_bool("voltage >= 4.0 && voltage <= 4.2 || !cmd_start", ctx) is False)
        self.assertEqual(self.c.evaluate("(temperature - 900) / 60", ctx), 1.0)
        self.assertTrue(self.c.evaluate_bool("voltage > 4.2 and temperature < 965", ctx))
        self.assertEqual(self.c.evaluate("voltage > 4.2 && temperature <= 965 || cmd_start == true", ctx).__class__, bool)

    def test_operator_normalization_preserves_strings(self) -> None:
        compiled = self.c.compile('voltage > 4.2 && label == "a && b"')
        self.assertEqual(compiled.names, ("label", "voltage"))
        self.assertTrue(compiled.evaluate_bool({"voltage": 4.3, "label": "a && b"}))

    def test_forbidden_nodes_and_tokens(self) -> None:
        bad = ["__import__('os')", "obj.attr", "a[0]", "eval('1')", "(lambda: 1)()",
               "f'{x}'", "x if y else z", "[x for x in y]", "a := 1", "obj.method()"]
        for src in bad:
            with self.subTest(src=src), self.assertRaises(ExpressionError):
                self.c.compile(src)
        self.assertGreaterEqual(self.c.diagnostics()["failures"], len(bad))

    def test_unknown_variable_and_referenced_names(self) -> None:
        with self.assertRaises(ExpressionError):
            self.c.evaluate_bool("unknown > 1", {})
        self.assertEqual(self.c.referenced_names("voltage > 4.2 && temperature < 965"),
                         ("temperature", "voltage"))


class StateRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = ProjectDocument.load(SAMPLE)
        self.reg = builtin_registry()
        self.engine = StateRuleEngine()
        self.errors = self.engine.bind(self.doc, self.reg)

    def _values(self, voltage: float, *, started: bool = False) -> dict:
        return {"voltage": voltage, "temperature": 960.0, "cmd_start": started}

    def test_compile_clean(self) -> None:
        self.assertEqual(self.errors, [])

    def test_rule_priority_and_overrides(self) -> None:
        r = self.engine.evaluate("cell_1", self._values(4.4))
        self.assertEqual(r.resolved["cell_tower"]["stateSlot"], "fault")  # priority 20 胜出
        self.assertEqual(r.resolved["cell_symbol"]["statusText"], "电压偏高")
        r = self.engine.evaluate("cell_1", self._values(4.25))
        self.assertEqual(r.resolved["cell_tower"]["stateSlot"], "warning")
        r = self.engine.evaluate("cell_1", self._values(4.1))
        self.assertEqual(r.resolved["cell_tower"]["stateSlot"], "normal")
        self.assertEqual(r.resolved["cell_symbol"]["statusText"], "运行正常")

    def test_binding_resolution(self) -> None:
        r = self.engine.evaluate("cell_1", self._values(4.27))
        self.assertEqual(r.resolved["cell_gauge"]["value"], 4.27)
        self.assertEqual(r.resolved["cell_symbol"]["voltage"], 4.27)
        self.assertEqual(r.resolved["cell_symbol"]["temperature"], 960.0)
        self.assertEqual(len(r.resolved), 5)

    def test_alarm_evaluation(self) -> None:
        self.assertEqual(self.engine.evaluate("cell_1", self._values(4.25)).active_alarms,
                         ["high_voltage"])
        self.assertIn("cell_started", self.engine.evaluate(
            "cell_1", self._values(4.1, started=True)).active_alarms)
        self.assertEqual(self.engine.evaluate("cell_1", self._values(4.1)).active_alarms, [])

    def test_bad_quality_guard(self) -> None:
        r = self.engine.evaluate("cell_1", self._values(4.4), qualities={"voltage": "bad"})
        self.assertEqual(r.hits, [])
        self.assertEqual(r.active_alarms, [])
        self.assertGreater(r.skipped_quality, 0)
        self.assertEqual(r.resolved["cell_tower"]["stateSlot"], "normal")

    def test_referenced_variables_and_diagnostics(self) -> None:
        self.assertEqual(self.engine.referenced_variables(), {"voltage", "cmd_start"})
        self.engine.evaluate("cell_1", self._values(4.25))
        d = self.engine.diagnostics()
        self.assertIn("compiler", d)
        self.assertGreater(d["evaluations"], 0)
        self.assertIsNotNone(d["last"])

    def test_compile_errors_collected(self) -> None:
        doc = ProjectDocument.from_dict(copy.deepcopy(self.doc.to_dict()))
        el = doc.get_element("cell_1", "cell_tower")
        assert el is not None
        el.stateRules[0].when = "__import__('os')"
        eng = StateRuleEngine()
        errors = eng.bind(doc, self.reg)
        self.assertEqual(len(errors), 1)
        self.assertIn("__", errors[0])

    def test_document_not_mutated(self) -> None:
        before = self.doc.to_dict()
        rev = self.doc.revision
        self.engine.evaluate("cell_1", self._values(4.4))
        self.assertEqual(self.doc.to_dict(), before)
        self.assertEqual(self.doc.revision, rev)


if __name__ == "__main__":
    unittest.main()
