# tests/test_p5_virtualization.py
"""P5 虚拟化内核契约单测（L2 纯 Python 零 Qt，可独立运行）。

覆盖方案 §6.2 的三项技术手段：行窗口化 + 缓冲带滞回、对象池复用率、
帧时间分位数预算；以及视口裁剪的 L2 委托语义。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core.viewport import Rect  # noqa: E402
from pyside_hmi.core.virtualization import (
    DEFAULT_FRAME_BUDGET_MS, DEFAULT_OVERSCAN, FrameStats, ObjectPool,
    VirtualWindow, VirtualizationError, WindowSlice, cull_ratio, cull_rects,
)


class VirtualWindowTest(unittest.TestCase):
    def test_capacity_matches_core_plus_overscan(self):
        w = VirtualWindow(1000, 588, 46)
        self.assertEqual(w._metrics(), (13, 2, 17))
        self.assertEqual(w.slice.count, 17)
        self.assertEqual(w.slice.start, 0)
        self.assertEqual(w.slice.end, 17)
        self.assertEqual(w.overscan, DEFAULT_OVERSCAN)

    def test_window_is_bounded_by_total(self):
        w = VirtualWindow(5, 588, 46)
        self.assertEqual(w.slice.count, 5)
        self.assertEqual(w.slice.end, 5)
        self.assertEqual(w.diagnostics()["instantiated"], 5)

    def test_empty_total_yields_empty_window(self):
        w = VirtualWindow(0, 588, 46)
        self.assertEqual(w.slice.count, 0)
        self.assertEqual(w.max_scroll, 0.0)
        self.assertFalse(w.set_scroll(100.0))
        self.assertEqual(w.scroll, 0.0)

    def test_scroll_clamped_to_max(self):
        w = VirtualWindow(1000, 588, 46)
        w.set_scroll(999999.0)
        self.assertAlmostEqual(w.scroll, w.max_scroll)
        self.assertAlmostEqual(w.max_scroll, 1000 * 46 - 588)

    def test_hysteresis_keeps_window_for_small_scroll(self):
        w = VirtualWindow(1000, 588, 46)
        start = w.slice.start
        self.assertFalse(w.set_scroll(10.0))       # 未越过缓冲带
        self.assertEqual(w.slice.start, start)
        self.assertAlmostEqual(w.scroll, 10.0)
        self.assertFalse(w.set_scroll(40.0))
        self.assertEqual(w.slice.start, start)

    def test_window_slides_after_crossing_threshold(self):
        w = VirtualWindow(1000, 588, 46)
        self.assertTrue(w.set_scroll(46.0 * 3))
        self.assertEqual(w.slice.start, 1)
        self.assertEqual(w.slice.count, 17)
        self.assertEqual(w.first_visible, 3)

    def test_window_at_bottom_is_pinned_to_total(self):
        w = VirtualWindow(1000, 588, 46)
        w.set_scroll(w.max_scroll)
        self.assertEqual(w.slice.end, 1000)
        self.assertGreaterEqual(w.slice.start, 983)
        self.assertLessEqual(w.slice.count, 17)

    def test_configure_without_change_preserves_window(self):
        w = VirtualWindow(1000, 588, 46)
        w.set_scroll(46.0 * 3)
        before = w.slice
        self.assertFalse(w.configure(total=1000, viewport_size=588,
                                     item_stride=46, overscan=DEFAULT_OVERSCAN))
        self.assertEqual(w.slice, before)

    def test_configure_change_rebuilds_window(self):
        w = VirtualWindow(1000, 588, 46)
        w.set_scroll(46.0 * 3)
        self.assertTrue(w.configure(viewport_size=294))
        self.assertEqual(w._metrics()[0], 7)
        self.assertLess(w.slice.count, 17)

    def test_set_total_force_recompute(self):
        w = VirtualWindow(1000, 588, 46)
        w.set_scroll(w.max_scroll)
        self.assertTrue(w.set_total(20))
        self.assertEqual(w.slice.count, 17)
        self.assertEqual(w.slice.end, 20)

    def test_scroll_by_and_ensure_visible(self):
        w = VirtualWindow(1000, 588, 46)
        w.scroll_by(46.0 * 2)
        self.assertAlmostEqual(w.scroll, 92.0)
        self.assertTrue(w.ensure_visible(500))
        self.assertTrue(w.slice.start <= 500 < w.slice.end)
        self.assertLessEqual(w.slice.count, 17)
        self.assertFalse(w.ensure_visible(500))  # 已在可视区

    def test_ensure_visible_scrolls_up(self):
        w = VirtualWindow(1000, 588, 46)
        w.set_scroll(46.0 * 100)
        self.assertTrue(w.ensure_visible(0))
        self.assertAlmostEqual(w.scroll, 0.0)

    def test_slice_take_and_covers(self):
        w = VirtualWindow(10, 92, 46)
        sl = w.slice
        self.assertIsInstance(sl, WindowSlice)
        self.assertEqual(sl.take(list(range(10))), list(range(sl.start, sl.end)))
        self.assertTrue(sl.covers(sl.start))
        self.assertFalse(sl.covers(sl.end))
        self.assertEqual(sl.to_dict()["count"], sl.count)

    def test_diagnostics_shape(self):
        w = VirtualWindow(1000, 588, 46)
        d = w.diagnostics()
        for key in ("total", "coreRows", "overscanRows", "capacity",
                    "instantiated", "maxScroll", "firstVisible"):
            self.assertIn(key, d)
        self.assertEqual(d["instantiated"], 17)

    def test_invalid_arguments(self):
        with self.assertRaises(VirtualizationError):
            VirtualWindow(-1)
        with self.assertRaises(VirtualizationError):
            VirtualWindow(10, 100, 0)
        with self.assertRaises(VirtualizationError):
            VirtualWindow(10, 100, 10, overscan=1.0)
        with self.assertRaises(VirtualizationError):
            VirtualWindow(10, 100, 10).set_scroll("abc")
        with self.assertRaises(VirtualizationError):
            VirtualWindow(10, 100, 10).ensure_visible(True)


class ObjectPoolTest(unittest.TestCase):
    def test_first_checkout_creates(self):
        p = ObjectPool(name="guides")
        obj, reused = p.acquire()
        self.assertIsInstance(obj, dict)
        self.assertFalse(reused)
        self.assertEqual(p.stats()["created"], 1)

    def test_recycle_then_reuse(self):
        p = ObjectPool()
        first = p.checkout(8)
        p.recycle(first)
        second = p.checkout(8)
        p.recycle(second)
        s = p.stats()
        self.assertEqual(s["created"], 8)
        self.assertEqual(s["acquired"], 16)
        self.assertEqual(s["reused"], 8)
        self.assertEqual(s["reuseRate"], 0.5)
        self.assertEqual(s["peakActive"], 8)
        self.assertEqual(s["idle"], 8)
        self.assertEqual({id(x) for x in first}, {id(x) for x in second})

    def test_high_reuse_rate_after_many_frames(self):
        p = ObjectPool()
        for _ in range(10):
            p.recycle(p.checkout(8))
        self.assertGreaterEqual(p.reuse_rate, 0.9)
        self.assertEqual(p.stats()["created"], 8)

    def test_max_idle_bounds_idle_pool(self):
        p = ObjectPool(max_idle=3)
        p.recycle(p.checkout(8))
        self.assertEqual(p.stats()["idle"], 3)

    def test_invalid_checkout(self):
        with self.assertRaises(VirtualizationError):
            ObjectPool().checkout(-1)


class FrameStatsTest(unittest.TestCase):
    def test_no_samples_not_claimed_ok(self):
        f = FrameStats()
        self.assertEqual(f.count, 0)
        self.assertFalse(f.ok)
        self.assertEqual(f.p95, 0.0)

    def test_percentiles_and_budget(self):
        f = FrameStats()
        f.extend([1.0] * 95 + [40.0] * 5)
        self.assertEqual(f.count, 100)
        self.assertAlmostEqual(f.p50, 1.0)
        self.assertAlmostEqual(f.p99, 40.0)
        self.assertEqual(f.budget_hits, 5)
        self.assertTrue(f.ok)            # p95 ≤ 16.7
        self.assertAlmostEqual(f.mean, 2.95)
        self.assertEqual(f.maximum, 40.0)

    def test_budget_failure(self):
        f = FrameStats()
        f.extend([20.0] * 100)
        self.assertFalse(f.ok)
        self.assertEqual(f.budget_hits, 100)

    def test_capacity_is_bounded(self):
        f = FrameStats(capacity=10)
        f.extend(range(100))
        self.assertEqual(f.count, 10)
        self.assertEqual(f.maximum, 99.0)

    def test_default_budget(self):
        self.assertAlmostEqual(FrameStats().budget_ms, DEFAULT_FRAME_BUDGET_MS)

    def test_invalid(self):
        with self.assertRaises(VirtualizationError):
            FrameStats().add(-1.0)
        with self.assertRaises(VirtualizationError):
            FrameStats().percentile(1.5)


class CullHelpersTest(unittest.TestCase):
    def test_cull_rects_delegates_to_rect(self):
        rects = [(f"e{i}", Rect((i % 40) * 48, (i // 40) * 48, 40, 40))
                 for i in range(2000)]
        visible = Rect(0, 0, 480, 480)
        kept = cull_rects(rects, visible)
        self.assertEqual(kept, [key for key, r in rects if r.intersects(visible)])
        self.assertEqual(len(kept), 121)
        self.assertAlmostEqual(cull_ratio(2000, len(kept)), 0.0605)

    def test_cull_ratio_edge_cases(self):
        self.assertEqual(cull_ratio(0, 0), 0.0)
        self.assertEqual(cull_ratio(10, 20), 1.0)
        with self.assertRaises(VirtualizationError):
            cull_ratio(-1, 0)
        with self.assertRaises(VirtualizationError):
            cull_ratio(10, -1)


if __name__ == "__main__":
    unittest.main()
