# tests/test_p2_library_inspector.py
"""P2 阶段一契约单测：图元库拖放 + 属性检查器（L2 纯 Python，零 Qt 依赖）。"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core.commands import (  # noqa: E402
    MISSING,
    BindingPatchCommand,
    CommandStack,
    PropertyPatchCommand,
    SecurityPatchCommand,
)
from pyside_hmi.core.document import (  # noqa: E402
    MAX_ELEMENTS_PER_SCREEN,
    DocumentError,
    ProjectDocument,
    ScreenElement,
)
from pyside_hmi.core.inspector import (  # noqa: E402
    GROUP_ORDER,
    InspectorController,
    InspectorError,
)
from pyside_hmi.core.library import (  # noqa: E402
    FAVORITES_KIND,
    RECENT_KIND,
    LibraryDropController,
    SymbolLibrary,
    normalize_query,
    pinyin_initials,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402

SAMPLE = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"
SCREEN = "cell_1"


def sample_doc() -> ProjectDocument:
    return ProjectDocument.load(SAMPLE)


class TestSymbolLibrary(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = builtin_registry()
        self.lib = SymbolLibrary(self.reg)

    def test_catalog_projection(self) -> None:
        self.assertEqual(len(self.lib.items), 21)
        self.assertEqual(len({i.id for i in self.lib.items}), 21)
        self.assertEqual(self.lib.kinds(), ["Primitive", "Industrial", "Composite"])
        self.assertEqual(len(self.lib.categories()), 6)
        item = self.lib.get("industry.hmi_gauge")
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item.kindLabel, "工业")
        self.assertEqual((item.defaultSize["w"], item.defaultSize["h"]), (160, 160))
        self.assertIn("value", item.bindSlots)
        self.assertEqual(self.lib.diagnostics()["count"], 21)

    def test_chinese_pinyin_english_tag_search(self) -> None:
        cases = {
            "圆形仪表": "圆形仪表", "djcdy": "电解槽单元", "yxyb": "圆形仪表",
            "qf": "球阀", "gauge": "圆形仪表", "工业仪表": "圆形仪表",
            "椭圆": "椭圆", "dtdssqs": "多通道实时趋势", "gyztan": "工业状态按钮",
        }
        for query, expected in cases.items():
            hits = self.lib.search(query)
            self.assertIn(expected, [i.displayName for i in hits], f"query={query}")
        self.assertEqual(self.lib.search(""), list(self.lib.items))
        # 多词 AND
        self.assertEqual([i.displayName for i in self.lib.search("djcdy 电解")], ["电解槽单元"])
        self.assertEqual(self.lib.search("不存在的图元xyz"), [])

    def test_pinyin_helpers(self) -> None:
        self.assertEqual(pinyin_initials("电解槽单元").split()[0], "djcdy")
        self.assertEqual(normalize_query("  Djcdy   电解 "), ["djcdy", "电解"])
        self.assertEqual(normalize_query("   "), [])

    def test_kind_category_favorites_recent(self) -> None:
        primitive = self.lib.search(kind="Primitive")
        self.assertTrue(primitive and all(i.kind == "Primitive" for i in primitive))
        self.assertTrue(all(i.category == "工艺流程" for i in self.lib.search(category="工艺流程")))
        fav = self.lib.search(kind=FAVORITES_KIND,
                              favorites=["industry.hmi_gauge", "basic.hmi_rect"])
        self.assertEqual([i.displayName for i in fav], ["圆形仪表", "矩形"])
        rec = self.lib.search(kind=RECENT_KIND,
                              recent=["basic.hmi_text", "industry.hmi_pump"])
        self.assertEqual([i.id for i in rec], ["basic.hmi_text", "industry.hmi_pump"])
        self.assertEqual(self.lib.search(kind="__all__"), list(self.lib.items))


class TestDropPlanning(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.reg = builtin_registry()
        self.ctrl = LibraryDropController(self.doc, self.reg)

    def test_center_snap_grid_z(self) -> None:
        rev = self.doc.revision
        plan = self.ctrl.plan(SCREEN, "industry.hmi_gauge", 500, 300, grid_size=10)
        self.assertTrue(plan.valid)
        self.assertEqual((plan.x, plan.y, plan.w, plan.h), (420.0, 220.0, 160.0, 160.0))
        self.assertEqual(plan.z, max(e.z for e in self.doc.get_screen(SCREEN).elements) + 1)
        self.assertEqual(plan.typeVersion, self.reg.get("industry.hmi_gauge").version)
        self.assertEqual(plan.knownProperties,
                         tuple(sorted(self.reg.get("industry.hmi_gauge").properties)))
        self.assertEqual(plan.element_id, "hmi_gauge_1")
        self.assertEqual(self.doc.revision, rev, "规划阶段不得写文档")
        self.assertEqual(plan.to_dict()["valid"], True)

    def test_no_snap_and_top_left_mode(self) -> None:
        plan = self.ctrl.plan(SCREEN, "industry.hmi_gauge", 503.0, 307.0,
                              grid_size=0, snap=False, center_on_pointer=False)
        self.assertEqual((plan.x, plan.y), (503.0, 307.0))
        snapped = self.ctrl.plan(SCREEN, "industry.hmi_gauge", 503.0, 307.0,
                                 grid_size=10, snap=True, center_on_pointer=False)
        self.assertEqual((snapped.x, snapped.y), (500.0, 310.0))

    def test_canvas_clamp(self) -> None:
        lo = self.ctrl.plan(SCREEN, "industry.hmi_gauge", -5000, -5000, grid_size=10)
        hi = self.ctrl.plan(SCREEN, "industry.hmi_gauge", 99999, 99999, grid_size=10)
        self.assertEqual((lo.x, lo.y), (0.0, 0.0))
        self.assertEqual((hi.x, hi.y), (1920.0 - 160.0, 1080.0 - 160.0))

    def test_unique_id_z_order(self) -> None:
        first = self.ctrl.plan(SCREEN, "industry.hmi_gauge", 500, 300, grid_size=0)
        self.ctrl.commit(first)
        second = self.ctrl.plan(SCREEN, "industry.hmi_gauge", 700, 400, grid_size=0)
        self.assertEqual(second.element_id, "hmi_gauge_2")
        self.assertEqual(second.z, first.z + 1)

    def test_invalid_type_and_budget(self) -> None:
        bad = self.ctrl.plan(SCREEN, "unknown.type", 100, 100)
        self.assertFalse(bad.valid)
        self.assertIn("未知图元类型", bad.reason)
        with self.assertRaises(DocumentError):
            bad.to_element()
        with self.assertRaises(DocumentError):
            self.ctrl.commit(bad)
        # 单类型实例预算
        screen = self.doc.get_screen(SCREEN)
        limit = self.reg.get("industry.hmi_multi_trend").perf["maxInstances"]
        for n in range(limit):
            screen.elements.append(ScreenElement(
                f"trend_{n}", "industry.hmi_multi_trend", "1.0.0",
                x=0, y=0, w=100, h=60))
        capped = self.ctrl.plan(SCREEN, "industry.hmi_multi_trend", 100, 100)
        self.assertFalse(capped.valid)
        self.assertIn("实例数", capped.reason)
        # 单屏总预算
        while len(screen.elements) < MAX_ELEMENTS_PER_SCREEN:
            screen.elements.append(ScreenElement(
                f"bulk_{len(screen.elements)}", "basic.hmi_rect", "1.0.0",
                x=0, y=0, w=10, h=10))
        self.assertFalse(self.ctrl.plan(SCREEN, "basic.hmi_text", 100, 100).valid)


class TestDropCommit(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.reg = builtin_registry()
        self.ctrl = LibraryDropController(self.doc, self.reg)

    def test_commit_undo_redo_and_audit(self) -> None:
        rev = self.doc.revision
        eid, cmd = self.ctrl.place(SCREEN, "industry.hmi_gauge", 500, 300, grid_size=10)
        self.assertEqual(cmd.name, "add_elements")
        self.assertEqual(self.doc.revision, rev + 1)
        el = self.doc.get_element(SCREEN, eid)
        self.assertIsNotNone(el)
        self.assertEqual((el.x, el.y), (420.0, 220.0))
        self.assertEqual(self.ctrl.diagnostics()["undoDepth"], 1)
        self.assertEqual(self.doc.errors(self.reg), [])
        self.ctrl.stack.undo()
        self.assertIsNone(self.doc.get_element(SCREEN, eid))
        self.ctrl.stack.redo()
        self.assertEqual(self.doc.get_element(SCREEN, eid).x, 420.0)
        audit = self.ctrl.stack.audit_log()
        self.assertEqual([a["action"] for a in audit], ["execute", "undo", "redo"])
        self.assertEqual([a["name"] for a in audit], ["add_elements"] * 3)

    def test_save_reload_consistency(self) -> None:
        eid, _ = self.ctrl.place(SCREEN, "industry.electrolytic_cell", 600, 400,
                                 grid_size=10)
        restored = ProjectDocument.from_dict(self.doc.to_dict())
        a = self.doc.get_element(SCREEN, eid).to_dict()
        b = restored.get_element(SCREEN, eid).to_dict()
        self.assertEqual(a, b)
        self.assertEqual(restored.errors(self.reg), [])


class TestInspectorSchema(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.reg = builtin_registry()
        stack = CommandStack(self.doc)
        self.drop = LibraryDropController(self.doc, self.reg, stack)
        self.eid, _ = self.drop.place(SCREEN, "industry.hmi_gauge", 500, 300, grid_size=10)
        self.ctrl = InspectorController(self.doc, self.reg, stack)

    def test_six_groups_and_fields(self) -> None:
        schema = self.ctrl.describe(SCREEN, self.eid)
        self.assertEqual(schema.displayName, "圆形仪表")
        self.assertEqual([g["name"] for g in schema.groups], list(GROUP_ORDER))
        names = [f.name for f in schema.fields]
        for key in ("x", "y", "w", "h", "z"):
            self.assertIn(f"geometry.{key}", names)
        self.assertIn("props.title", names)
        self.assertIn("security.writeRole", names)
        self.assertEqual(schema.field("props.title").type, "string")
        self.assertEqual(schema.field("geometry.x").value, 420.0)
        self.assertEqual(schema.field("type.mode").readonly, True)
        self.assertEqual(schema.variables, tuple(sorted(v.id for v in self.doc.variables)))

    def test_binding_metadata(self) -> None:
        schema = self.ctrl.describe(SCREEN, self.eid)
        bindable = [f for f in schema.fields if f.bindable]
        self.assertIn("props.value", [f.name for f in bindable])
        self.assertEqual(schema.bindings(), {})
        self.ctrl.set_binding(SCREEN, self.eid, "value", "voltage")
        schema2 = self.ctrl.describe(SCREEN, self.eid)
        self.assertEqual(schema2.bindings(), {"value": "voltage"})
        self.assertEqual(schema2.field("props.value").binding, "voltage")
        self.assertEqual(schema2.to_dict()["variables"], list(schema2.variables))

    def test_empty_selection(self) -> None:
        with self.assertRaises(InspectorError):
            self.ctrl.describe(SCREEN, "missing_element")


class TestInspectorEditing(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.reg = builtin_registry()
        self.stack = CommandStack(self.doc)
        self.drop = LibraryDropController(self.doc, self.reg, self.stack)
        self.eid, _ = self.drop.place(SCREEN, "industry.hmi_gauge", 500, 300, grid_size=10)
        self.ctrl = InspectorController(self.doc, self.reg, self.stack)
        self.el = self.doc.get_element(SCREEN, self.eid)

    def test_prop_geometry_security_writes(self) -> None:
        c1 = self.ctrl.set_field(SCREEN, self.eid, "props.title", "槽温表")
        self.assertEqual(c1.name, "set_property")
        self.assertEqual(self.el.props, {"title": "槽温表"})
        c2 = self.ctrl.set_field(SCREEN, self.eid, "geometry.x", 123.0)
        self.assertEqual(c2.name, "edit_geometry")
        self.assertEqual(self.el.x, 123.0)
        c3 = self.ctrl.set_field(SCREEN, self.eid, "security.writeRole", "engineer")
        self.assertEqual(c3.name, "set_security")
        self.assertEqual(self.el.security.writeRole, "engineer")
        self.ctrl.set_field(SCREEN, self.eid, "security.confirm", True)
        self.assertTrue(self.el.security.confirm)
        self.assertEqual(self.doc.errors(self.reg), [])

    def test_binding_and_all_undo(self) -> None:
        self.ctrl.set_field(SCREEN, self.eid, "props.title", "槽温表")
        self.ctrl.set_binding(SCREEN, self.eid, "value", "voltage")
        self.assertEqual(self.el.bindings, {"value": "voltage"})
        self.ctrl.set_binding(SCREEN, self.eid, "value", None)
        self.assertEqual(self.el.bindings, {})
        depth = self.stack.undo_depth
        for _ in range(depth):
            self.stack.undo()
        self.assertEqual(self.el.props, {})
        self.assertEqual(self.el.bindings, {})
        self.assertIsNone(self.doc.get_element(SCREEN, self.eid))
        for _ in range(depth):
            self.stack.redo()
        # redo 会重新物化元素对象，须从文档重新取引用
        restored = self.doc.get_element(SCREEN, self.eid)
        self.assertEqual(restored.props, {"title": "槽温表"})
        self.assertEqual(restored.bindings, {})

    def test_validation_rejections(self) -> None:
        # 颜色/令牌字段必须拒绝裸 hex（与 ProjectDocument.validate 的 COLOR_HEX 同口径）
        rect_id, _ = self.drop.place(SCREEN, "basic.hmi_rect", 800, 600, grid_size=10)
        with self.assertRaises(InspectorError):
            self.ctrl.set_field(SCREEN, rect_id, "props.fill", "#FF0000")
        self.ctrl.set_field(SCREEN, rect_id, "props.stroke", "NovaTheme.outline")
        with self.assertRaises(InspectorError):
            self.ctrl.set_field(SCREEN, self.eid, "type.id", "x")
        with self.assertRaises(InspectorError):
            self.ctrl.set_field(SCREEN, self.eid, "unknown.field", 1)
        with self.assertRaises(InspectorError):
            self.ctrl.set_field(SCREEN, self.eid, "geometry.w", -1)
        with self.assertRaises(InspectorError):
            self.ctrl.set_field(SCREEN, self.eid, "geometry.x", "abc")
        with self.assertRaises(InspectorError):
            self.ctrl.set_binding(SCREEN, self.eid, "notASlot", "voltage")
        with self.assertRaises(InspectorError):
            self.ctrl.set_binding(SCREEN, self.eid, "value", "no_such_var")

    def test_enum_and_bool_coercion(self) -> None:
        self.ctrl.set_field(SCREEN, self.eid, "security.writeRole", "guest")
        self.assertEqual(self.el.security.writeRole, "guest")
        self.ctrl.set_field(SCREEN, self.eid, "security.confirm", "true")
        self.assertTrue(self.el.security.confirm)
        with self.assertRaises(InspectorError):
            self.ctrl.set_field(SCREEN, self.eid, "security.writeRole", "root")


class TestPatchCommands(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.stack = CommandStack(self.doc)
        self.eid = self.doc.get_screen(SCREEN).elements[0].id

    def test_property_missing_sentinel(self) -> None:
        el = self.doc.get_element(SCREEN, self.eid)
        prop = "cellName"
        before = el.props.get(prop, MISSING)
        cmd = PropertyPatchCommand(SCREEN, {self.eid: {prop: (before, "新槽名")}})
        self.stack.execute(cmd)
        self.assertEqual(el.props[prop], "新槽名")
        self.stack.undo()
        self.assertNotIn(prop, el.props)
        self.stack.redo()
        self.assertEqual(el.props[prop], "新槽名")

    def test_property_merge(self) -> None:
        el = self.doc.get_element(SCREEN, self.eid)
        prop = "cellName"
        before = el.props.get(prop, MISSING)
        a = PropertyPatchCommand(SCREEN, {self.eid: {prop: (before, "A")}},
                                 merge_key="inspect:title")
        b = PropertyPatchCommand(SCREEN, {self.eid: {prop: (MISSING, "B")}},
                                 merge_key="inspect:title")
        self.stack.execute(a)
        self.stack.execute(b)
        self.assertEqual(self.stack.undo_depth, 1)
        self.assertEqual(el.props[prop], "B")
        self.stack.undo()
        self.assertNotIn(prop, el.props)

    def test_binding_security_revert(self) -> None:
        el = self.doc.get_element(SCREEN, self.eid)
        old_sec = el.security.to_dict()
        self.stack.execute(BindingPatchCommand(
            SCREEN, {self.eid: {"voltage": (el.bindings.get("voltage"), "voltage")}}))
        self.stack.execute(SecurityPatchCommand(
            SCREEN, {self.eid: (old_sec, {"writeRole": "engineer", "confirm": True})}))
        self.assertEqual(el.bindings.get("voltage"), "voltage")
        self.assertEqual(el.security.writeRole, "engineer")
        self.stack.undo()
        self.assertEqual(el.security.writeRole, old_sec["writeRole"])
        self.stack.undo()
        self.assertNotIn("voltage", el.bindings)


class TestSharedStack(unittest.TestCase):
    def test_one_stack_across_drop_selection_inspector(self) -> None:
        from pyside_hmi.core.selection import SelectionController

        doc = sample_doc()
        reg = builtin_registry()
        stack = CommandStack(doc)
        drop = LibraryDropController(doc, reg, stack)
        selection = SelectionController(doc, reg, stack)
        inspector = InspectorController(doc, reg, stack)
        eid, _ = drop.place(SCREEN, "industry.hmi_gauge", 500, 300, grid_size=10)
        selection.select([eid])
        selection.nudge(SCREEN, 10.0, 0.0, merge=False)
        inspector.set_field(SCREEN, eid, "props.title", "统一栈")
        inspector.set_binding(SCREEN, eid, "value", "voltage")
        self.assertEqual(stack.undo_depth, 4)
        snapshot = copy.deepcopy(doc.to_dict())
        for _ in range(stack.undo_depth):
            stack.undo()
        self.assertIsNone(doc.get_element(SCREEN, eid))
        for _ in range(4):
            stack.redo()
        self.assertEqual(doc.to_dict(), snapshot)
        self.assertEqual(doc.errors(reg), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
