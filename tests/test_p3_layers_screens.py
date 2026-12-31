# tests/test_p3_layers_screens.py
"""图层树 + 多画面标签契约单测（L2 纯 Python，零 Qt 依赖）。

命名沿用推进节奏「P3」；按方案 §8 的阶段表，这两项属 **P2 设计器核心余项**
（P2 阶段二），方案 §8 的 P3 为「博途级工程」，本轮未启动。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import (  # noqa: E402
    CommandStack,
    ElementMetaPatchCommand,
    LayerController,
    LayerError,
    ProjectDocument,
    ScreenAddCommand,
    ScreenMoveCommand,
    ScreenPatchCommand,
    ScreenRemoveCommand,
    ScreenTabController,
    ScreenTabError,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.symbols import builtin_registry  # noqa: E402

SAMPLE = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"
SCREEN = "cell_1"


def fixture():
    doc = ProjectDocument.load(SAMPLE)
    reg = builtin_registry()
    stack = CommandStack(doc)
    return doc, reg, stack


class TestLayerTree(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.reg, self.stack = fixture()
        self.ctrl = LayerController(self.doc, self.reg, self.stack)

    def test_z_desc_order_and_groups(self) -> None:
        snap = self.ctrl.describe(SCREEN)
        self.assertEqual(snap.total, 5)
        self.assertEqual(len(snap.nodes), 5)
        self.assertEqual(snap.max_z, 2)
        zs = [n.z for n in snap.nodes]
        self.assertEqual(zs, sorted(zs, reverse=True))
        self.assertEqual({g["name"] for g in snap.groups}, {"工业", "复合", "基础"})
        self.assertEqual(sum(g["count"] for g in snap.groups), 5)
        self.assertEqual(snap.diagnostics()["nodes"], 5)
        self.assertEqual(snap.node_ids(), [n.element_id for n in snap.nodes])

    def test_category_group_mode(self) -> None:
        snap = self.ctrl.describe(SCREEN, group_by="category")
        self.assertTrue(snap.groups)
        self.assertTrue(all(n.group == n.category or n.category == "" for n in snap.nodes))
        with self.assertRaises(LayerError):
            self.ctrl.describe(SCREEN, group_by="unknown")

    def test_multimodal_search(self) -> None:
        cases = {
            "槽电压": "槽电压", "cdy": "槽电压",
            "yxyb": "槽电压",  # 类型名「圆形仪表」拼音首字母亦入检索键
            "hmi_gauge": "槽电压", "状态按钮": "工业状态按钮",
        }
        for query, expected in cases.items():
            names = [n.name for n in self.ctrl.describe(SCREEN, query=query).nodes]
            self.assertIn(expected, names, f"query={query}")
        self.assertEqual(self.ctrl.describe(SCREEN, query="不存在的图层xyz").nodes, [])
        self.assertEqual(len(self.ctrl.describe(SCREEN, query="槽 电压").nodes), 1)

    def test_selected_mirror_and_node_dict(self) -> None:
        ids = [n.element_id for n in self.ctrl.describe(SCREEN).nodes[:2]]
        snap = self.ctrl.describe(SCREEN, selected_ids=ids)
        self.assertEqual(snap.selected_count, 2)
        self.assertEqual([n.element_id for n in snap.nodes if n.selected], ids)
        d = snap.nodes[0].to_dict()
        for key in ("elementId", "name", "typeId", "z", "visible", "locked",
                    "selected", "accent", "geometry"):
            self.assertIn(key, d)
        self.assertEqual(snap.index(ids[0]), 0)
        self.assertEqual(snap.index("missing"), -1)


class TestLayerEditing(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.reg, self.stack = fixture()
        self.ctrl = LayerController(self.doc, self.reg, self.stack)
        self.sel = SelectionController(self.doc, self.reg, self.stack)
        self.eid = self.ctrl.describe(SCREEN).nodes[0].element_id
        self.el = self.doc.get_element(SCREEN, self.eid)

    def test_rename_visibility_lock_reorder(self) -> None:
        c1 = self.ctrl.rename(SCREEN, self.eid, "主槽体")
        self.assertIsInstance(c1, ElementMetaPatchCommand)
        self.assertEqual(self.el.name, "主槽体")
        self.assertEqual(self.ctrl.describe(SCREEN).nodes[0].name, "主槽体")
        self.ctrl.set_visible(SCREEN, self.eid, False)
        self.assertFalse(self.el.visible)
        hidden = [n.element_id for n in self.ctrl.describe(SCREEN).nodes if not n.visible]
        self.assertEqual(hidden, [self.eid])
        self.ctrl.set_locked(SCREEN, self.eid, True)
        self.assertTrue(self.el.locked)
        old_z = self.el.z
        self.ctrl.reorder(SCREEN, self.eid, "front")
        front_z = self.el.z
        self.assertEqual(front_z, self.ctrl.describe(SCREEN).max_z)
        self.assertEqual(front_z, old_z + 1)
        self.ctrl.reorder(SCREEN, self.eid, "backward")
        self.assertEqual(self.el.z, front_z - 1)
        self.assertEqual(self.el.z, old_z)
        self.assertEqual(self.doc.errors(self.reg), [])

    def test_noop_and_invalid(self) -> None:
        self.assertIsNone(self.ctrl.set_visible(SCREEN, self.eid, True))
        with self.assertRaises(LayerError):
            self.ctrl.reorder(SCREEN, self.eid, "sideways")
        with self.assertRaises(LayerError):
            self.ctrl.rename(SCREEN, self.eid, "x" * 65)
        with self.assertRaises(LayerError):
            self.ctrl.set_visible(SCREEN, "missing", False)
        self.assertEqual(self.stack.undo_depth, 0)

    def test_hidden_locked_block_canvas_selection(self) -> None:
        self.sel.select_all(SCREEN)
        self.assertIn(self.eid, self.sel.selected_ids)
        self.ctrl.set_visible(SCREEN, self.eid, False)
        self.assertNotIn(self.eid, self.sel.prune_selection(SCREEN))
        hit = self.sel.pick(SCREEN, self.el.x + 1, self.el.y + 1)
        self.assertNotEqual(hit, self.eid)
        self.ctrl.set_visible(SCREEN, self.eid, True)
        self.ctrl.set_locked(SCREEN, self.eid, True)
        self.assertNotIn(self.eid, self.sel.select_all(SCREEN))

    def test_delete_and_undo_redo(self) -> None:
        self.ctrl.rename(SCREEN, self.eid, "主槽体")
        self.ctrl.delete(SCREEN, [self.eid])
        self.assertIsNone(self.doc.get_element(SCREEN, self.eid))
        self.assertEqual(self.stack.undo_depth, 2)
        self.stack.undo()
        self.assertIsNotNone(self.doc.get_element(SCREEN, self.eid))
        self.stack.undo()
        self.assertEqual(self.doc.get_element(SCREEN, self.eid).name, "")
        self.stack.redo()
        self.assertEqual(self.doc.get_element(SCREEN, self.eid).name, "主槽体")
        self.stack.redo()
        self.assertIsNone(self.doc.get_element(SCREEN, self.eid))


class TestScreenTabCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.reg, self.stack = fixture()
        self.ctrl = ScreenTabController(self.doc, self.reg, self.stack)

    def test_tab_projection(self) -> None:
        tabs = self.ctrl.tabs(active_id=SCREEN)
        self.assertEqual([t.id for t in tabs],
                         [s.id for s in self.doc.screens])
        active = next(t for t in tabs if t.active)
        self.assertEqual((active.id, active.kind_label, active.closable),
                         (SCREEN, "基础画面", True))
        self.assertEqual(active.element_count, len(self.doc.get_screen(SCREEN).elements))
        self.assertEqual([t.index for t in tabs], list(range(len(tabs))))
        self.assertEqual(self.ctrl.resolve_active("missing"), SCREEN)
        self.assertEqual(self.ctrl.diagnostics()["count"], 3)


class TestScreenTabEditing(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.reg, self.stack = fixture()
        self.ctrl = ScreenTabController(self.doc, self.reg, self.stack)

    def test_create_id_and_name(self) -> None:
        cmd = self.ctrl.create("系列总览", "base")
        self.assertIsInstance(cmd, ScreenAddCommand)
        self.assertEqual(cmd.screen.id, "screen_1")
        self.assertEqual(self.doc.get_screen("screen_1").name, "系列总览")
        cmd2 = self.ctrl.create()
        self.assertEqual(cmd2.screen.id, "screen_2")
        self.assertEqual(cmd2.screen.name, "新画面 5")
        self.assertEqual(len(self.ctrl.tabs()), 5)
        with self.assertRaises(ScreenTabError):
            self.ctrl.create(kind="unknown")

    def test_duplicate_dedupes_elements(self) -> None:
        cmd = self.ctrl.duplicate(SCREEN)
        clone = self.doc.get_screen(cmd.screen.id)
        self.assertEqual(len(clone.elements), len(self.doc.get_screen(SCREEN).elements))
        self.assertEqual(len({e.id for e in clone.elements}), len(clone.elements))
        self.assertEqual(clone.name, "1# 电解槽 副本")
        self.assertEqual(self.doc.errors(self.reg), [])

    def test_close_guard(self) -> None:
        ok, reason = self.ctrl.can_close("master_default")
        self.assertFalse(ok)
        self.assertIn("引用", reason)
        with self.assertRaises(ScreenTabError):
            self.ctrl.close("master_default")
        self.assertEqual(len(self.doc.screens), 3)
        # 新建的空画面无引用，可关闭
        sid = self.ctrl.create("临时画面").screen.id
        next_id, cmd = self.ctrl.close(sid)
        self.assertIsInstance(cmd, ScreenRemoveCommand)
        self.assertEqual(next_id, "popup_alarm")
        self.assertIsNone(self.doc.get_screen(sid))

    def test_rename_kind_move(self) -> None:
        self.assertIsInstance(self.ctrl.rename(SCREEN, "电解槽总览"), ScreenPatchCommand)
        self.assertEqual(self.doc.get_screen(SCREEN).name, "电解槽总览")
        self.assertIsInstance(self.ctrl.set_kind(SCREEN, "popup"), ScreenPatchCommand)
        self.assertEqual(self.ctrl.tabs()[1].kind_label, "弹出画面")
        self.assertIsInstance(self.ctrl.move(SCREEN, 0), ScreenMoveCommand)
        self.assertEqual(self.ctrl.tabs()[0].id, SCREEN)
        with self.assertRaises(ScreenTabError):
            self.ctrl.set_kind(SCREEN, "invalid")
        with self.assertRaises(ScreenTabError):
            self.ctrl.rename(SCREEN, "  ")
        with self.assertRaises(ScreenTabError):
            self.ctrl.move(SCREEN, 0)


class TestSharedStackAndPersistence(unittest.TestCase):
    def test_all_undo_redo_and_roundtrip(self) -> None:
        doc, reg, stack = fixture()
        layers = LayerController(doc, reg, stack)
        tabs = ScreenTabController(doc, reg, stack)
        sel = SelectionController(doc, reg, stack)
        eid = layers.describe(SCREEN).nodes[0].element_id
        layers.rename(SCREEN, eid, "主槽体")
        layers.toggle_visible(SCREEN, eid)
        sel.select_all(SCREEN)
        tabs.create("系列总览")
        tabs.duplicate(SCREEN)
        tabs.rename(SCREEN, "1# 电解槽 主画面")
        tabs.set_kind(SCREEN, "popup")
        tabs.move(SCREEN, 0)
        self.assertEqual(stack.undo_depth, 7)  # select_all 为纯选择态，不入命令栈
        snapshot = copy.deepcopy(doc.to_dict())
        restored = ProjectDocument.from_dict(snapshot)
        self.assertEqual(restored.to_dict(), snapshot)
        self.assertEqual(restored.errors(reg), [])
        self.assertEqual(restored.get_element(SCREEN, eid).name, "主槽体")
        self.assertFalse(restored.get_element(SCREEN, eid).visible)
        for _ in range(stack.undo_depth):
            stack.undo()
        self.assertEqual(len(doc.screens), 3)
        self.assertEqual(doc.get_screen(SCREEN).name, "1# 电解槽")
        self.assertEqual(doc.get_element(SCREEN, eid).name, "")
        for _ in range(stack.redo_depth):
            stack.redo()
        self.assertEqual(doc.to_dict(), snapshot)
        self.assertEqual(doc.errors(reg), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
