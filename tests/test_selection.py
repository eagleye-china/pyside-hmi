# tests/test_selection.py
"""P1 选择/拖动/命令栈契约单测（L2 纯 Python，零 Qt 依赖）。"""
from __future__ import annotations

import copy
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core.commands import (  # noqa: E402
    AddElementsCommand,
    CommandError,
    CommandStack,
    GeometryPatchCommand,
    RemoveElementsCommand,
)
from pyside_hmi.core.document import DocumentError, ProjectDocument, ScreenElement  # noqa: E402
from pyside_hmi.core.selection import (  # noqa: E402
    GUIDE_TOKENS,
    HANDLES,
    SelectionController,
    compute_handles,
    compute_snap,
)
from pyside_hmi.core.viewport import Rect  # noqa: E402
from pyside_hmi.symbols import builtin_registry  # noqa: E402

SAMPLE = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"
SCREEN = "cell_1"


def sample_doc() -> ProjectDocument:
    return ProjectDocument.load(SAMPLE)


class TestCommandStack(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.stack = CommandStack(self.doc, max_depth=5, merge_window_ms=500)

    def test_undo_redo_and_audit(self) -> None:
        cmd = GeometryPatchCommand(
            SCREEN,
            {"cell_title": (self.doc.get_element(SCREEN, "cell_title").geometry,
                            {"x": 200, "y": 60, "w": 400, "h": 40, "z": 1})},
        )
        self.stack.execute(cmd)
        self.assertEqual(self.doc.get_element(SCREEN, "cell_title").x, 200)
        self.assertTrue(self.stack.can_undo)
        self.assertEqual(self.stack.undo_depth, 1)
        self.stack.undo()
        self.assertEqual(self.doc.get_element(SCREEN, "cell_title").x, 80)
        self.assertEqual(self.stack.redo_depth, 1)
        self.stack.redo()
        self.assertEqual(self.doc.get_element(SCREEN, "cell_title").x, 200)
        log = self.stack.audit_log()
        self.assertEqual([e["action"] for e in log], ["execute", "undo", "redo"])
        self.assertEqual(self.stack.diagnostics()["auditCount"], 3)

    def test_merge_window_collapses_continuous_nudge(self) -> None:
        el = self.doc.get_element(SCREEN, "cell_title")
        before = el.geometry
        c = SelectionController(self.doc, builtin_registry(), self.stack)
        c.select([el.id])
        for _ in range(5):
            c.nudge(SCREEN, 10, 0)
        self.assertEqual(self.stack.undo_depth, 1)
        self.assertEqual(el.x, before["x"] + 50)
        self.stack.undo()
        self.assertEqual(el.x, before["x"])

    def test_max_depth_and_failed_command(self) -> None:
        for i in range(8):
            c = SelectionController(self.doc)
            c.stack = self.stack
            c.select(["cell_title"])
            c.commit_drag(SCREEN, 1, 0, snap=False)
        self.assertLessEqual(self.stack.undo_depth, 5)
        self.assertEqual(self.stack.diagnostics()["maxDepth"], 5)
        with self.assertRaises(CommandError):
            GeometryPatchCommand(SCREEN, {})
        with self.assertRaises(DocumentError):
            self.stack.execute(GeometryPatchCommand(
                "missing_screen",
                {"x": ({"x": 0, "y": 0, "w": 1, "h": 1, "z": 0},
                       {"x": 1, "y": 0, "w": 1, "h": 1, "z": 0})}))

    def test_add_remove_commands_roundtrip(self) -> None:
        el = ScreenElement("probe", "basic.hmi_rect", "1.0.0", x=10, y=10, w=30, h=20)
        self.stack.execute(AddElementsCommand(SCREEN, [el], builtin_registry()))
        self.assertIsNotNone(self.doc.get_element(SCREEN, "probe"))
        self.stack.execute(RemoveElementsCommand(
            SCREEN, [copy.deepcopy(self.doc.get_element(SCREEN, "probe"))]))
        self.assertIsNone(self.doc.get_element(SCREEN, "probe"))
        self.stack.undo()
        self.assertEqual(self.doc.get_element(SCREEN, "probe").x, 10)
        self.stack.undo()
        self.assertIsNone(self.doc.get_element(SCREEN, "probe"))
        self.stack.redo()
        self.assertIsNotNone(self.doc.get_element(SCREEN, "probe"))
        self.stack.redo()
        self.assertIsNone(self.doc.get_element(SCREEN, "probe"))


class TestSnap(unittest.TestCase):
    def test_edge_and_center_guides_tokens(self) -> None:
        base = Rect(0, 0, 100, 50)
        # 右边距目标左边 3px → 红边参考线
        res = compute_snap(base, 3, 0, [Rect(103, 200, 50, 50)])
        self.assertAlmostEqual(res.dx, 3)
        self.assertEqual([g.kind for g in res.guides], ["edge"])
        self.assertEqual(res.guides[0].token, GUIDE_TOKENS["edge"])
        # 居中对齐：移动体中心 50 + dy = 目标中心 225 → dy=175（蓝线）
        res2 = compute_snap(base, 0, 174, [Rect(0, 200, 50, 50)])
        self.assertAlmostEqual(res2.dy, 175)
        self.assertIn("center", [g.kind for g in res2.guides])
        self.assertEqual(GUIDE_TOKENS["center"], "NovaTheme.info")
        self.assertEqual(GUIDE_TOKENS["spacing"], "NovaTheme.positive")

    def test_grid_fallback_and_disabled(self) -> None:
        base = Rect(3, 7, 40, 20)
        res = compute_snap(base, 0, 0, [], grid_size=10)
        self.assertEqual((res.dx, res.dy), (-3.0, 3.0))  # 3→0、7→10 最近格点，均在 6 容差内
        self.assertEqual(res.guides, ())  # 网格吸附不产生伪参考线
        off = compute_snap(base, 1, 2, [Rect(100, 100, 10, 10)], grid_size=10, snap=False)
        self.assertEqual((off.dx, off.dy), (1.0, 2.0))
        self.assertEqual(off.guides, ())

    def test_spacing_guide(self) -> None:
        # 左右间隙均为 55px，且无更近的边/中心候选 → spacing 绿线
        base = Rect(155, 20, 90, 50)
        res = compute_snap(base, 0, 0, [Rect(10, 0, 90, 50), Rect(300, 0, 90, 50)])
        self.assertIn("spacing", [g.kind for g in res.guides])
        self.assertEqual([g.token for g in res.guides if g.kind == "spacing"],
                         [GUIDE_TOKENS["spacing"]])


class TestSelectionController(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = sample_doc()
        self.reg = builtin_registry()
        self.ctrl = SelectionController(self.doc, self.reg)

    def test_pick_z_order_marquee_and_handles(self) -> None:
        picked = self.ctrl.pick(SCREEN, 100.0, 70.0)
        self.assertIn(picked, self.doc.get_screen(SCREEN).element_ids())
        self.assertEqual(self.ctrl.selected_ids, (picked,))
        self.ctrl.toggle(picked)
        self.assertEqual(self.ctrl.selected_ids, ())
        ids = self.ctrl.marquee(SCREEN, Rect(0, 0, 1920, 1080))
        self.assertEqual(len(ids), len(self.doc.get_screen(SCREEN).elements))
        b = self.ctrl.bounds(SCREEN)
        self.assertIsNotNone(b)
        self.assertEqual(set(self.ctrl.handles(SCREEN)), set(HANDLES))
        self.assertEqual(len(compute_handles(b)), 8)

    def test_drag_preview_does_not_mutate_document(self) -> None:
        self.ctrl.select(["cell_title"])
        el = self.doc.get_element(SCREEN, "cell_title")
        before = el.geometry
        rev = self.doc.revision
        preview = self.ctrl.drag_preview(SCREEN, 25, 12, snap=False)
        self.assertEqual(el.geometry, before)
        self.assertEqual(self.doc.revision, rev)
        self.assertEqual(preview.deltas[el.id]["x"], before["x"] + 25)
        cmd = self.ctrl.commit_drag(SCREEN, 25, 12, snap=False)
        self.assertIsNotNone(cmd)
        self.assertEqual(el.x, before["x"] + 25)
        self.ctrl.stack.undo()
        self.assertEqual(el.geometry, before)

    def test_resize_handles_and_min_size(self) -> None:
        self.ctrl.select(["cell_title"])
        el = self.doc.get_element(SCREEN, "cell_title")
        base = copy.deepcopy(el.geometry)
        self.ctrl.commit_resize(SCREEN, "se", 40, 20, snap=False)
        self.assertAlmostEqual(el.w, base["w"] + 40)
        self.assertAlmostEqual(el.h, base["h"] + 20)
        self.assertAlmostEqual(el.x, base["x"])
        self.ctrl.commit_resize(SCREEN, "nw", 9999, 9999, snap=False)
        self.assertGreaterEqual(el.w, self.ctrl.min_size)
        self.assertGreaterEqual(el.h, self.ctrl.min_size)
        self.ctrl.stack.undo()
        self.ctrl.stack.undo()
        self.assertEqual(el.geometry, base)
        with self.assertRaises(Exception):
            self.ctrl.resize_preview(SCREEN, "bad", 1, 1)

    def test_align_distribute_z_order(self) -> None:
        self.ctrl.select(["cell_title", "cell_gauge"])
        self.ctrl.align(SCREEN, "left")
        lefts = {self.doc.get_element(SCREEN, i).x for i in ("cell_title", "cell_gauge")}
        self.assertEqual(len(lefts), 1)
        self.ctrl.stack.undo()
        # 三个元素做水平等距分布
        self.ctrl.select(["cell_title", "cell_gauge", "cell_tower"])
        centers = sorted(self.doc.get_element(SCREEN, i).x + self.doc.get_element(SCREEN, i).w / 2
                         for i in ("cell_title", "cell_gauge", "cell_tower"))
        self.ctrl.distribute(SCREEN, "x")
        new_centers = sorted(self.doc.get_element(SCREEN, i).x + self.doc.get_element(SCREEN, i).w / 2
                             for i in ("cell_title", "cell_gauge", "cell_tower"))
        self.assertAlmostEqual(new_centers[1] - new_centers[0],
                               new_centers[2] - new_centers[1], places=5)
        self.assertNotEqual(centers, new_centers)
        self.ctrl.z_order(SCREEN, "front")
        self.assertGreater(self.doc.get_element(SCREEN, "cell_tower").z, 0)

    def test_duplicate_and_delete_reversible(self) -> None:
        self.ctrl.select(["cell_title"])
        clones = self.ctrl.duplicate(SCREEN)
        self.assertEqual(clones, ("cell_title_copy1",))
        self.assertEqual(self.doc.get_element(SCREEN, "cell_title_copy1").x,
                         self.doc.get_element(SCREEN, "cell_title").x + 20)
        self.ctrl.stack.undo()
        self.assertIsNone(self.doc.get_element(SCREEN, "cell_title_copy1"))
        self.ctrl.select(["cell_title"])
        self.ctrl.delete(SCREEN)
        self.assertIsNone(self.doc.get_element(SCREEN, "cell_title"))
        self.ctrl.stack.undo()
        self.assertIsNotNone(self.doc.get_element(SCREEN, "cell_title"))

    def test_snap_performance_1000_elements(self) -> None:
        screen = self.doc.get_screen(SCREEN)
        for i in range(1000):
            screen.elements.append(ScreenElement(
                f"perf_{i}", "basic.hmi_rect", "1.0.0",
                x=(i % 40) * 50, y=(i // 40) * 50, w=40, h=40))
        self.ctrl.select(["cell_title"])
        t0 = time.perf_counter()
        res = self.ctrl.drag_preview(SCREEN, 7, 3, snap=True, grid_size=10)
        ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(ms, 50.0)
        self.assertEqual(len(res.deltas), 1)
        self.assertEqual(self.doc.errors(self.reg), [])


if __name__ == "__main__":
    unittest.main()
