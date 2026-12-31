# tests/test_p3_macro.py
"""P3 受限宏切片 L2 内核契约单测（纯 Python 零 Qt）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import (  # noqa: E402
    ACTION_KINDS, EXECUTABLE_KINDS, MACRO_ACTION_DEPTH_LIMIT,
    MACRO_DERIVED_LIMIT, MACRO_LOCALS_LIMIT, MACRO_MAX_DEPTH,
    MACRO_MAX_STATEMENTS, MACRO_STEP_BUDGET, ActionPipeline,
    EngineeringValidator, MacroEngine, MacroError, ProjectDocument, script_of,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402

EXAMPLES = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"


def load_doc() -> ProjectDocument:
    return ProjectDocument.load(EXAMPLES)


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


class CompileTests(unittest.TestCase):
    def setUp(self):
        self.eng = MacroEngine()

    def test_compile_structured_ast(self):
        prog = self.eng.compile(shutdown_script(), "shutdown")
        self.assertEqual(prog.name, "shutdown")
        self.assertEqual(prog.statement_count, 6)
        self.assertEqual(prog.expression_count, 2)
        self.assertEqual(prog.max_depth, 2)
        self.assertEqual(prog.diagnostics()["ops"],
                         ["if", "let", "noop"])

    def test_run_produces_derived_actions_only(self):
        prog = self.eng.compile(shutdown_script())
        run = self.eng.run(prog, {"voltage": 4.3})
        self.assertTrue(run.ok)
        self.assertEqual(run.steps, 5)
        self.assertEqual(run.branches, 1)
        self.assertEqual(run.locals["v2"], 8.6)
        self.assertEqual([a["kind"] for a in run.actions], ["setTag", "popup"])
        self.assertEqual(run.to_dict()["halted"], "")

    def test_if_else_branch(self):
        run = self.eng.run(shutdown_script(), {"voltage": 1.0})
        self.assertEqual([a["kind"] for a in run.actions], ["navigate"])
        self.assertEqual(run.actions[0]["target"], "cell_1")

    def test_whitelist_rejects_unknown_op(self):
        self.assertIn("未知宏语句 op", self.eng.validate([{"op": "while", "when": "true"}])[0])

    def test_forbidden_tokens_and_ast_nodes(self):
        for expr in ("__import__('os')", "open('x')", "eval('1')",
                     "voltage.real", "min(voltage, 4)"):
            bad = [{"op": "let", "name": "x", "expr": expr}]
            self.assertTrue(self.eng.validate(bad), f"应拒绝: {expr}")

    def test_identifier_lexical_contract(self):
        bad = [{"op": "let", "name": "1x", "expr": "voltage"}]
        self.assertIn("标识符非法", self.eng.validate(bad)[0])

    def test_literal_type_contract(self):
        bad = [{"op": "setTag", "tag": "cmd_start", "value": {"a": 1}}]
        self.assertIn("字面量类型非法", self.eng.validate(bad)[0])

    def test_statement_and_depth_budgets(self):
        many = [{"op": "noop"} for _ in range(MACRO_MAX_STATEMENTS + 1)]
        self.assertIn("语句数超出预算", self.eng.validate(many)[0])
        nested = {"op": "if", "when": "true", "then": []}
        for _ in range(MACRO_MAX_DEPTH):
            nested = {"op": "if", "when": "true", "then": [nested]}
        self.assertIn("嵌套深度超出预算", self.eng.validate([nested])[0])

    def test_expression_length_budget(self):
        bad = [{"op": "let", "name": "x", "expr": "1 + " * 100 + "1"}]
        self.assertIn("表达式长度超出预算", self.eng.validate(bad)[0])

    def test_compile_error_type(self):
        with self.assertRaises(MacroError):
            self.eng.compile([{"op": "bogus"}])


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.eng = MacroEngine()

    def test_step_budget_is_falsifiable(self):
        prog = self.eng.compile([{"op": "noop"} for _ in range(10)])
        run = self.eng.run(prog, step_budget=5)
        self.assertFalse(run.ok)
        self.assertEqual(run.halted, "step_budget")
        self.assertIn("步数预算耗尽", run.errors[0])

    def test_budget_upper_bound_guard(self):
        prog = self.eng.compile([{"op": "noop"}])
        with self.assertRaises(MacroError):
            self.eng.run(prog, step_budget=MACRO_STEP_BUDGET + 1)

    def test_locals_budget(self):
        stmts = [{"op": "let", "name": f"v{i}", "expr": "1"}
                 for i in range(MACRO_LOCALS_LIMIT + 1)]
        run = self.eng.run(stmts)
        self.assertFalse(run.ok)
        self.assertEqual(run.halted, "locals_budget")

    def test_derived_budget(self):
        stmts = [{"op": "navigate", "target": "cell_1"}
                 for _ in range(MACRO_DERIVED_LIMIT + 1)]
        run = self.eng.run(stmts)
        self.assertFalse(run.ok)
        self.assertEqual(run.halted, "derived_budget")

    def test_expression_failure_is_reported(self):
        run = self.eng.run([{"op": "let", "name": "x", "expr": "unknown + 1"}])
        self.assertFalse(run.ok)
        self.assertEqual(run.halted, "macro_error")


class PipelineTests(unittest.TestCase):
    def test_executable_kinds_cover_action_kinds(self):
        self.assertEqual(set(EXECUTABLE_KINDS), ACTION_KINDS)

    def test_popup_target_kind(self):
        pipe = ActionPipeline(load_doc())
        self.assertTrue(pipe.run([{"kind": "popup", "target": "popup_alarm"}])[0].ok)
        self.assertFalse(pipe.run([{"kind": "popup", "target": "cell_1"}])[0].ok)
        self.assertFalse(pipe.run([{"kind": "popup", "target": "missing"}])[0].ok)

    def test_macro_derived_actions_guarded(self):
        pipe = ActionPipeline(load_doc())
        macro = {"kind": "macro", "name": "shutdown", "script": shutdown_script()}
        sec = {"writeRole": "engineer", "confirm": True}
        denied = pipe.run([macro], role="operator", confirmed=True,
                          security=sec, macro_context={"voltage": 4.3})
        self.assertEqual([r.kind for r in denied], ["macro", "setTag", "popup"])
        self.assertFalse(denied[0].ok)
        self.assertIn("无权写", denied[1].detail)
        allowed = pipe.run([macro], role="engineer", confirmed=True,
                           security=sec, macro_context={"voltage": 4.3})
        self.assertTrue(all(r.ok for r in allowed))
        writes = []
        pipe.run([macro], role="engineer", confirmed=True, security=sec,
                 writer=lambda t, v: writes.append((t, v)),
                 macro_context={"voltage": 4.3})
        self.assertEqual(writes, [("cmd_start", False)])

    def test_confirm_required_for_macro(self):
        pipe = ActionPipeline(load_doc())
        r = pipe.run([{"kind": "macro", "script": shutdown_script()}],
                     confirmed=False, security={"confirm": True})
        self.assertEqual(len(r), 1)
        self.assertTrue(r[0].requires_confirm)

    def test_macro_action_depth_limit(self):
        pipe = ActionPipeline(load_doc())
        r = pipe.run([{"kind": "macro", "script": [{"op": "noop"}]}],
                     _depth=MACRO_ACTION_DEPTH_LIMIT)
        self.assertFalse(r[0].ok)
        self.assertIn("宏递归深度超出预算", r[0].detail)

    def test_bad_macro_does_not_execute(self):
        pipe = ActionPipeline(load_doc())
        r = pipe.run([{"kind": "macro", "script": [{"op": "while"}]}])
        self.assertFalse(r[0].ok)
        self.assertIn("受限宏编译失败", r[0].detail)

    def test_pipeline_diagnostics(self):
        d = ActionPipeline(load_doc()).diagnostics()
        self.assertTrue(d["kindsCovered"])
        self.assertEqual(d["macro"]["actionDepth"], MACRO_ACTION_DEPTH_LIMIT)
        self.assertEqual(d["macro"]["limits"]["maxStatements"], MACRO_MAX_STATEMENTS)


class ValidationTests(unittest.TestCase):
    def test_reference_project_clean(self):
        doc = load_doc()
        v = EngineeringValidator(doc, builtin_registry())
        self.assertEqual(v.errors(), [])
        self.assertEqual(v.summary()["total"], 0)

    def test_macro_ast_problem_located_to_element(self):
        doc = load_doc()
        el = doc.get_element("cell_1", "cell_symbol")
        el.actions = {"clicked": [{"kind": "macro", "script": [{"op": "while"}]}]}
        v = EngineeringValidator(doc, builtin_registry())
        codes = {p.code for p in v.errors()}
        self.assertIn("ACTION_MACRO_OP", codes)
        self.assertIn("ACTION_MACRO_AST", codes)
        located = [p for p in v.errors() if p.code == "ACTION_MACRO_AST"]
        self.assertEqual(located[0].screen_id, "cell_1")
        self.assertEqual(located[0].element_id, "cell_symbol")

    def test_popup_problem_deduplicated(self):
        doc = load_doc()
        el = doc.get_element("cell_1", "cell_symbol")
        el.actions = {"clicked": [{"kind": "popup", "target": "cell_1"}]}
        v = EngineeringValidator(doc, builtin_registry())
        hits = [p for p in v.errors() if p.code == "ACTION_POPUP_TARGET"]
        self.assertEqual(len(hits), 1)

    def test_macro_shape_problem(self):
        doc = load_doc()
        el = doc.get_element("cell_1", "cell_symbol")
        el.actions = {"clicked": [{"kind": "macro", "script": "not-an-array"}]}
        v = EngineeringValidator(doc, builtin_registry())
        self.assertIn("ACTION_MACRO_SHAPE", {p.code for p in v.errors()})

    def test_script_of_helper(self):
        action = {"kind": "macro", "script": [{"op": "noop"}]}
        self.assertEqual(script_of(action), action["script"])
        self.assertEqual(script_of([{"op": "noop"}]), [{"op": "noop"}])


if __name__ == "__main__":
    unittest.main()
