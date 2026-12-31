# tests/test_p2_shortcuts.py
"""P2 收官 · 快捷键与命令面板 L2 契约单测（纯 Python，零 Qt 依赖）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core.shortcuts import (  # noqa: E402
    ACTION_BY_ID, ACTION_CATEGORIES, ACTION_CATALOG, CommandPalette, KeyCombo,
    ShortcutController, ShortcutError, ShortcutMap, StudioAction, WHEN_CONTEXTS,
    combo_label, is_enabled, parse_chord, parse_sequence,
)

FULL_CONTEXT = {
    "has_screen": True, "has_selection": True, "selection_count": 3,
    "can_undo": True, "can_redo": True, "mode": "design", "palette_open": True,
}
EMPTY_CONTEXT = {
    "has_screen": False, "has_selection": False, "selection_count": 0,
    "can_undo": False, "can_redo": False, "mode": "runtime", "palette_open": False,
}


class TestChordParsing(unittest.TestCase):
    def test_normalization(self) -> None:
        self.assertEqual(str(parse_chord("Ctrl+K")), "Ctrl+K")
        self.assertEqual(str(parse_chord("Shift+Ctrl+z")), "Ctrl+Shift+Z")
        self.assertEqual(str(parse_chord("cmd+shift+s")), "Meta+Shift+S")
        self.assertEqual(parse_chord("↑"), parse_chord("Up"))
        self.assertEqual(parse_chord("↓"), parse_chord("Down"))
        self.assertEqual(parse_chord("←"), parse_chord("Left"))
        self.assertEqual(parse_chord("→"), parse_chord("Right"))
        self.assertEqual(parse_chord("Ctrl+Plus"), parse_chord("Ctrl+="))
        self.assertEqual(parse_chord("Ctrl+Minus"), parse_chord("Ctrl+-"))
        self.assertEqual(str(parse_chord("f5")), "F5")
        self.assertEqual(str(parse_chord("Return")), "Enter")
        self.assertEqual(str(parse_chord("Esc")), "Escape")
        self.assertEqual(str(parse_chord("Del")), "Delete")
        self.assertEqual(parse_chord("G"), KeyCombo(frozenset(), "G"))

    def test_modifier_order_is_stable(self) -> None:
        c = parse_chord("Shift+Alt+Ctrl+Meta+K")
        self.assertEqual(str(c), "Alt+Ctrl+Meta+Shift+K")
        self.assertEqual(c.to_dict()["modifiers"], ["Alt", "Ctrl", "Meta", "Shift"])

    def test_sequence(self) -> None:
        self.assertEqual(parse_sequence("G G"),
                         (parse_chord("G"), parse_chord("G")))
        self.assertEqual(parse_sequence(""), ())
        self.assertEqual(combo_label("Ctrl+K"), "Ctrl+K")
        self.assertEqual(combo_label("Space P"), "Space P")

    def test_invalid(self) -> None:
        for text in ("", "  ", "Ctrl+", "Ctrl+Alt", "K+L", 12):  # type: ignore[arg-type]
            with self.assertRaises(ShortcutError):
                parse_chord(text)
        with self.assertRaises(ShortcutError):
            parse_chord("Ctrl")


class TestCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.map = ShortcutMap()

    def test_catalog_integrity(self) -> None:
        self.assertGreaterEqual(len(ACTION_CATALOG), 55)
        self.assertEqual({a.category for a in ACTION_CATALOG}, set(ACTION_CATEGORIES))
        self.assertEqual(len(ACTION_BY_ID), len(ACTION_CATALOG))
        for a in ACTION_CATALOG:
            self.assertTrue(a.id and a.title and a.target)
            self.assertIn(".", a.target)
            self.assertIn(a.when, WHEN_CONTEXTS)
            self.assertTrue(a.search_text)
        diag = self.map.diagnostics()
        self.assertEqual(diag["categories"], 8)
        self.assertGreaterEqual(diag["bindings"], 30)
        self.assertEqual(diag["gestures"], 2)

    def test_spec_shortcuts_all_present(self) -> None:
        """方案 §6.1 明确列举的快捷键必须全部落地且可解析。"""
        labels = {label for a in ACTION_CATALOG for label in self.map.labels(a.id)}
        for key in ("Ctrl+K", "G", "Ctrl+D", "Up", "Down", "Left", "Right",
                    "Tab", "Ctrl+Z", "Ctrl+Y", "F5", "Ctrl+S", "Ctrl+N",
                    "Delete", "Ctrl+A", "Escape", "Ctrl+0"):
            self.assertIn(key, labels, f"缺少快捷键 {key}")
        gestures = {a.gesture for a in ACTION_CATALOG if a.gesture}
        self.assertEqual(gestures, {"Ctrl+Wheel", "Space+Drag"})

    def test_conflict_detection(self) -> None:
        dup = (
            StudioAction("x.one", "动作一", "编辑", "app.one", "Ctrl+Q"),
            StudioAction("x.two", "动作二", "编辑", "app.two", "Ctrl+Q"),
        )
        with self.assertRaises(ShortcutError) as cm:
            ShortcutMap(dup)
        self.assertIn("冲突", str(cm.exception))
        with self.assertRaises(ShortcutError):
            ShortcutMap((StudioAction("x", "x", "编辑", "app.x", "Ctrl+K"),
                         StudioAction("x", "x2", "编辑", "app.y", "F9")))
        with self.assertRaises(ShortcutError):
            ShortcutMap((StudioAction("x", "x", "非法分组", "app.x"),))
        with self.assertRaises(ShortcutError):
            ShortcutMap((StudioAction("x", "x", "编辑", "app.x", when="unknown"),))

    def test_alias_normalization_dedup(self) -> None:
        """同一动作的规范化重合别名不算冲突。"""
        a = StudioAction("x.nudge", "上移", "编辑", "selection.nudge",
                         "Up", alternates=("↑",))
        m = ShortcutMap((a,))
        self.assertEqual(m.labels("x.nudge"), ["Up"])
        self.assertEqual(m.resolve(parse_sequence("↑")), "x.nudge")


class TestCommandPalette(unittest.TestCase):
    def setUp(self) -> None:
        self.pal = CommandPalette()

    def test_multimodal_search(self) -> None:
        cases = {
            "撤销": "edit.undo", "chexiao": "edit.undo", "cx": "edit.undo",
            "命令面板": "file.command_palette", "mlmb": "file.command_palette",
            "command palette": "file.command_palette", "gauge": "symbol.place_gauge",
            "F5": "view.preview", "Ctrl+K": "file.command_palette",
            "kjj": "tools.shortcut_help", "group by category": "layer.group_category",
        }
        for query, expected in cases.items():
            hits = self.pal.search(query)
            self.assertIn(expected, [a.id for a in hits],
                          f"{query!r} 未命中 {expected}: {[a.id for a in hits][:5]}")

    def test_and_words_and_recent(self) -> None:
        self.assertEqual([a.id for a in self.pal.search("Ctrl Shift Tab")],
                         ["screen.prev"])
        self.assertEqual([a.id for a in self.pal.search("对齐 不存在的词")], [])
        hits = self.pal.search("", recent=["tools.validate", "file.save"])
        self.assertEqual([a.id for a in hits[:2]], ["tools.validate", "file.save"])
        self.assertEqual(self.pal.categories(), list(ACTION_CATEGORIES))

    def test_enabled_only(self) -> None:
        off = [a.id for a in self.pal.search("", context=EMPTY_CONTEXT, enabled_only=True)]
        on = [a.id for a in self.pal.search("", context=FULL_CONTEXT, enabled_only=True)]
        self.assertNotIn("edit.undo", off)
        self.assertNotIn("symbol.distribute_x", off)
        self.assertIn("edit.undo", on)
        self.assertIn("symbol.distribute_x", on)
        self.assertIn("file.command_palette", off)  # when=always


class TestWhen(unittest.TestCase):
    def test_all_contexts(self) -> None:
        def act(when: str) -> StudioAction:
            return StudioAction("t", "t", "编辑", "app.t", when=when)
        for when in ("always", "has_screen", "has_selection", "multi_selection",
                     "multi3", "can_undo", "can_redo", "design_mode", "palette_open"):
            self.assertTrue(is_enabled(act(when), FULL_CONTEXT), when)
            if when != "always":
                self.assertFalse(is_enabled(act(when), EMPTY_CONTEXT), when)
        partial = dict(EMPTY_CONTEXT, selection_count=2, mode="design")
        self.assertTrue(is_enabled(act("multi_selection"), partial))
        self.assertFalse(is_enabled(act("multi3"), partial))


class TestShortcutController(unittest.TestCase):
    def test_matched_pending_none(self) -> None:
        ctrl = ShortcutController()
        r = ctrl.feed("Ctrl+K", context=FULL_CONTEXT)
        self.assertEqual((r.state, r.action_id), ("matched", "file.command_palette"))
        r = ctrl.feed("Ctrl+Z", context=FULL_CONTEXT)
        self.assertEqual((r.state, r.action_id), ("matched", "edit.undo"))
        r = ctrl.feed("Q", context=FULL_CONTEXT)
        self.assertEqual(r.state, "none")
        self.assertEqual(ctrl.pending, ())

    def test_disabled_by_context(self) -> None:
        ctrl = ShortcutController()
        r = ctrl.feed("Ctrl+Y", context=EMPTY_CONTEXT)
        self.assertEqual(r.state, "disabled")
        self.assertEqual(r.action_id, "")
        self.assertIn("当前不可用", r.message)
        r = ctrl.feed("Ctrl+Y", context=FULL_CONTEXT)
        self.assertEqual((r.state, r.action_id), ("matched", "edit.redo"))

    def test_pending_sequence_and_restart(self) -> None:
        seq = (StudioAction("x.seq", "两段序列", "编辑", "app.seq", "G G"),
               StudioAction("x.single", "单键", "编辑", "app.single", "Z"))
        ctrl = ShortcutController(ShortcutMap(seq))
        self.assertEqual(ctrl.feed("G").state, "pending")
        self.assertEqual(ctrl.pending_label, "G")
        r = ctrl.feed("G")
        self.assertEqual((r.state, r.action_id), ("matched", "x.seq"))
        self.assertEqual(ctrl.pending, ())
        # 前缀断裂：G 之后接 Z 应以 Z 为新起点命中单键动作
        self.assertEqual(ctrl.feed("G").state, "pending")
        r = ctrl.feed("Z")
        self.assertEqual((r.state, r.action_id), ("matched", "x.single"))
        ctrl.reset()
        self.assertEqual(ctrl.pending, ())

    def test_diagnostics(self) -> None:
        ctrl = ShortcutController()
        ctrl.feed("G", context=FULL_CONTEXT)
        d = ctrl.diagnostics()
        self.assertEqual(d["last"]["actionId"], "view.toggle_grid")
        self.assertEqual(d["history"], 1)
        self.assertEqual(d["pending"], "")


if __name__ == "__main__":
    unittest.main()
