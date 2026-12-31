# tests/test_viewport.py
"""Viewport 纯 Python 变换核心契约测试（零 Qt 依赖）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import ProjectDocument, ScreenElement  # noqa: E402
from pyside_hmi.core.viewport import (  # noqa: E402
    MAX_ZOOM, MIN_ZOOM, Rect, Viewport, ViewportError, ViewportTransform, clamp,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402
from pyside_hmi.symbols.manifest import SymbolManifest  # noqa: E402
from pyside_hmi.symbols.registry import SymbolRegistry  # noqa: E402

SAMPLE_FULL = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"


class TestTransform(unittest.TestCase):
    def test_roundtrip_and_matrix(self) -> None:
        t = ViewportTransform(1.5, -120.0, 45.0)
        vx, vy = t.to_view(80.0, 40.0)
        self.assertEqual((vx, vy), (0.0, 105.0))
        self.assertAlmostEqual(t.to_document(vx, vy)[0], 80.0)
        self.assertAlmostEqual(t.to_document(vx, vy)[1], 40.0)
        self.assertEqual(t.matrix(), (1.5, 0.0, 0.0, 1.5, -120.0, 45.0))
        self.assertEqual(t.map_rect(Rect(10, 20, 100, 50)), Rect(-105.0, 75.0, 150.0, 75.0))


class TestViewport(unittest.TestCase):
    def setUp(self) -> None:
        self.vp = Viewport(1920, 1080, 1280, 720)

    def test_invalid_params(self) -> None:
        with self.assertRaises(ViewportError):
            Viewport(0, 1080)
        with self.assertRaises(ViewportError):
            Viewport(1920, 1080, -1, 720)
        with self.assertRaises(ViewportError):
            Viewport(1920, 1080, min_zoom=5, max_zoom=2)
        with self.assertRaises(ViewportError):
            self.vp.set_transform(99)
        with self.assertRaises(ViewportError):
            self.vp.zoom_at(100, 100, -1)

    def test_anchor_zoom_preserves_document_point(self) -> None:
        anchor_x, anchor_y = 320.0, 180.0
        doc_before = self.vp.to_document(anchor_x, anchor_y)
        self.vp.zoom_at(anchor_x, anchor_y, 1.25)
        doc_after = self.vp.to_document(anchor_x, anchor_y)
        self.assertAlmostEqual(doc_before[0], doc_after[0], places=9)
        self.assertAlmostEqual(doc_before[1], doc_after[1], places=9)
        self.assertAlmostEqual(self.vp.zoom, 1.25)
        rev = self.vp.revision
        self.vp.set_transform(self.vp.zoom, self.vp.offsetX, self.vp.offsetY)
        self.assertEqual(self.vp.revision, rev)  # 同值不触发无谓变更

    def test_zoom_limits_and_fit(self) -> None:
        self.vp.zoom_by(100.0)
        self.assertEqual(self.vp.zoom, MAX_ZOOM)
        self.vp.zoom_by(0.001)
        self.assertEqual(self.vp.zoom, MIN_ZOOM)
        self.assertAlmostEqual(self.vp.zoom_to_fit(), 720 / 1080)
        cx, cy = self.vp.view_rect.center
        self.assertAlmostEqual(self.vp.to_document(cx, cy)[0], 960.0)
        self.assertAlmostEqual(self.vp.to_document(cx, cy)[1], 540.0)
        self.assertEqual(clamp(2.0, MIN_ZOOM, MAX_ZOOM), 2.0)

    def test_pan_center_reset_and_from_document(self) -> None:
        self.vp.pan_by(50, -30)
        self.assertEqual((self.vp.offsetX, self.vp.offsetY), (50.0, -30.0))
        self.vp.center_on(960, 540)
        self.assertAlmostEqual(self.vp.to_document(640, 360)[0], 960.0)
        self.vp.reset()
        self.assertEqual(self.vp.transform, ViewportTransform(1.0, 0.0, 0.0))
        doc = ProjectDocument.load(SAMPLE_FULL)
        vp = Viewport.from_document(doc, 1280, 720)
        self.assertAlmostEqual(vp.zoom, 720 / 1080)

    def test_visible_rect_and_culling(self) -> None:
        self.vp.zoom_to_fit()  # zoom=2/3，文档视图宽=1920、高=1080
        vr = self.vp.visible_document_rect()
        self.assertAlmostEqual(vr.w, 1920 * 1.2)
        self.assertAlmostEqual(vr.h, 1080 * 1.2)
        self.assertAlmostEqual(vr.x, -192.0)
        self.assertTrue(self.vp.is_visible(0, 0, 10, 10))
        self.assertFalse(self.vp.is_visible(2500, 1500, 10, 10))

        reg = builtin_registry()
        doc = ProjectDocument.load(SAMPLE_FULL)
        elements = doc.screens[1].elements
        visible = self.vp.cull(elements, registry=reg)
        self.assertEqual({e.id for e in visible}, {e.id for e in elements})  # 全在视口内
        self.vp.set_transform(8.0, -10000, -10000)
        self.assertEqual(self.vp.cull(elements, registry=reg), [])
        self.assertEqual(self.vp.cull(elements), [])

        # 非 viewport-cullable 图元（如全屏背景）即使视口外也必须常驻
        local = SymbolRegistry()
        raw = dict(reg.get("basic.hmi_rect").to_dict())
        raw["id"] = "custom.persistent_bg"
        raw["perf"] = {"maxInstances": 10, "flags": []}
        local.register(SymbolManifest.from_dict(raw))
        bg = ScreenElement("bg", "custom.persistent_bg", "1.0.0", x=0, y=0, w=1920, h=1080)
        self.assertEqual([e.id for e in self.vp.cull([bg], registry=local)], ["bg"])

    def test_snap_and_hit_test(self) -> None:
        self.assertEqual(Viewport.snap_geometry(23, 47, 100, 40, 10), (20.0, 50.0))
        self.assertEqual(Viewport.snap_geometry(23, 47, 100, 40, 10, enabled=False), (23, 47))
        a = ScreenElement("a", "basic.hmi_rect", "1.0.0", x=0, y=0, w=100, h=100, z=1)
        b = ScreenElement("b", "basic.hmi_rect", "1.0.0", x=20, y=20, w=40, h=40, z=5)
        self.assertEqual(Viewport.hit_test([a, b], 30, 30).id, "b")
        self.assertEqual(Viewport.hit_test([a, b], 80, 80).id, "a")
        self.assertIsNone(Viewport.hit_test([a, b], 200, 200))


if __name__ == "__main__":
    unittest.main()
