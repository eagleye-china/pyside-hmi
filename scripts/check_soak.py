# scripts/check_soak.py
"""方案 §8 统一门禁 · 24 h soak 内存漂移实测（加速等效，2026-12-31）。

兑现 §6.2 / §9.6 中「24 h soak 内存漂移 <5%」量化指标。

**加速等效口径（不虚报为 24 h 墙钟挂机）**：
真实 24 h 挂机需 86400 s 墙钟时间，无法在门禁中运行。本脚本按「累计操作
负载次数等效」加速：
  * ``SOAK_EQUIV_SECONDS = 86400``（24 h）、``DATA_HZ = 10`` → 原始采样
    ``864000`` 次；
  * 按 §6.2「网关 10 Hz 采样 → TagStore 合并到 QML 渲染帧」的合帧语义，
    每次迭代执行 ``TICKS_PER_ITER = 10`` 次 tag tick + 1 次视图刷新 +
    1 个真实渲染帧，代表 ``EQUIV_SECONDS_PER_ITER`` 秒的合帧后负载；
  * ``ITERATIONS × EQUIV_SECONDS_PER_ITER = 86400``，即覆盖 24 h 的
    **等效累计负载**；
  * ``ACCEL = 86400 / wall_seconds`` 为实测加速系数，随门禁输出打印。

不覆盖：真实时间相关的定时器漂移、OS 级内存碎片随时间演化、磁盘/网络长稳。
本门禁仅覆盖「累计操作负载下进程工作集与 Python/QML 对象数的漂移」。
退出码 0 全通过。
"""
from __future__ import annotations

import gc
import os
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from render_frame_harness import (  # noqa: E402
    DATA_HZ, SOAK_DRIFT_LIMIT, RenderFrameHarness, gc_baseline, rss_bytes,
)
from PySide6.QtCore import QObject, qInstallMessageHandler  # noqa: E402

from pyside_hmi.core import (  # noqa: E402
    CommandStack, LayerController, ProjectDocument, ScreenElement,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.runtime import (  # noqa: E402
    LayerStore, RuntimeViewStore, SelectionStore, TagRuntimeStore, ViewportStore,
    VirtualizationStore,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402
import check_perf  # noqa: E402  (复用 STUDIO_QML 与 store 构建口径)

MESSAGES: list[str] = []
FAILURES: list[str] = []

SOAK_EQUIV_SECONDS = 24 * 3600
ITERATIONS = 1200
EQUIV_SECONDS_PER_ITER = SOAK_EQUIV_SECONDS / ITERATIONS   # 72 s
TICKS_PER_ITER = 10
FRAME_MERGE_RATIO = EQUIV_SECONDS_PER_ITER * DATA_HZ / TICKS_PER_ITER  # 72:1
SAMPLE_EVERY = 120
LEAK_MB = 80                     # 退化注入量（须显著 >5% 才能被检出）


def handler(_mode, _ctx, message: str) -> None:
    MESSAGES.append(message)


def check(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


def build():
    doc = ProjectDocument.load(ROOT / "examples" / "electrolyzer" / "cell_1_full.json")
    reg = builtin_registry()
    stack = CommandStack(doc)
    vp = ViewportStore()
    vp.sync_from_document(doc, fit=False)
    sel = SelectionStore().bind(doc, reg, vp, controller=SelectionController(doc, reg, stack))
    layers = LayerStore().bind(doc, reg, sel, vp, stack=stack,
                               controller=LayerController(doc, reg, stack))
    virt = VirtualizationStore().bind(doc, vp)
    tags = TagRuntimeStore().bind(doc)
    view = RuntimeViewStore().bind(doc, tags, reg)
    screen = doc.get_screen("cell_1")
    for i in range(2000):
        screen.elements.append(ScreenElement(
            f"soak_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    layers.refresh()
    virt.cull()
    return doc, reg, stack, vp, sel, layers, virt, tags, view


def sample(root: QObject) -> dict[str, float]:
    gc.collect()
    QGuiApplication_pulse()
    cur, peak = tracemalloc.get_traced_memory()
    return {"rss": float(rss_bytes()), "py": float(cur),
            "py_peak": float(peak), "objects": float(len(gc.get_objects())),
            "qml": float(len(root.findChildren(QObject)))}


def QGuiApplication_pulse() -> None:
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.processEvents()


def main() -> int:
    qInstallMessageHandler(handler)
    tracemalloc.start()
    doc, reg, stack, vp, sel, layers, virt, tags, view = build()

    h = RenderFrameHarness(1200, 720)
    for name, obj in (("hmiLayers", layers), ("hmiVirtualization", virt),
                      ("hmiViewport", vp), ("hmiSelection", sel),
                      ("hmiTags", tags), ("hmiRuntime", view)):
        h.set_context(name, obj)
    root = h.load(check_perf.STUDIO_QML)

    print(f"口径：等效 {SOAK_EQUIV_SECONDS} s（24 h）· {ITERATIONS} 迭代 × "
          f"{EQUIV_SECONDS_PER_ITER:.0f} s/迭代 · {TICKS_PER_ITER} tick/迭代 · "
          f"合帧压缩比 {FRAME_MERGE_RATIO:.0f}:1 · 原始采样等效 "
          f"{SOAK_EQUIV_SECONDS * DATA_HZ} 次")
    check("加速等效口径自洽", abs(ITERATIONS * EQUIV_SECONDS_PER_ITER
                                 - SOAK_EQUIV_SECONDS) < 1e-6
          and abs(FRAME_MERGE_RATIO - 72.0) < 1e-6,
          f"{ITERATIONS}×{EQUIV_SECONDS_PER_ITER:.0f}={ITERATIONS * EQUIV_SECONDS_PER_ITER:.0f} s")

    base = sample(root)
    check("GC 后基线可采（RSS 有效）",
          base["rss"] > 0 and base["qml"] > 0,
          f"RSS={base['rss']/1048576:.2f} MB · py={base['py']/1024:.1f} KB · "
          f"GC 对象={base['objects']:.0f} · QML 对象={base['qml']:.0f}")

    samples: list[dict[str, float]] = []
    t0 = time.perf_counter()
    for i in range(ITERATIONS):
        # 合帧后负载：10 Hz 原始采样 → 10 次 tag tick + 1 次视图刷新 + 1 渲染帧
        for _ in range(TICKS_PER_ITER):
            tags.tick(1.0 / DATA_HZ)
        view.refresh()
        virt.checkout(8)
        virt.recycle()
        virt.tick(1.0)
        h.view.grabWindow()
        if (i + 1) % SAMPLE_EVERY == 0:
            samples.append(sample(root))
    wall = time.perf_counter() - t0
    accel = SOAK_EQUIV_SECONDS / wall

    tail = samples[-3:]
    tail_rss = statistics.fmean(s["rss"] for s in tail)
    peak_rss = max(s["rss"] for s in samples)
    drift = (tail_rss - base["rss"]) / base["rss"]
    peak_drift = (peak_rss - base["rss"]) / base["rss"]

    check("24 h 等效累计负载完成", len(samples) == ITERATIONS // SAMPLE_EVERY
          and wall > 0,
          f"{ITERATIONS} 迭代 · {len(samples)} 次采样 · 墙钟 {wall:.1f} s · "
          f"加速 {accel:.0f}×")

    check("内存漂移 <5%（进程 RSS，末段均值 vs GC 后基线）",
          abs(drift) < SOAK_DRIFT_LIMIT and peak_drift < SOAK_DRIFT_LIMIT,
          f"基线={base['rss']/1048576:.2f} MB · 末段={tail_rss/1048576:.2f} MB · "
          f"漂移={drift*100:.3f}% · 峰值漂移={peak_drift*100:.3f}% · 阈值=5%")

    # 增长趋势：末段 RSS 不应显著高于首段（无单调增长）
    head = statistics.fmean(s["rss"] for s in samples[:3])
    check("无单调增长趋势（首段 ↔ 末段）",
          (tail_rss - head) / head < SOAK_DRIFT_LIMIT,
          f"首段={head/1048576:.2f} MB · 末段={tail_rss/1048576:.2f} MB · "
          f"差={((tail_rss - head) / head)*100:.3f}%")

    py_drift = (statistics.fmean(s["py"] for s in tail) - base["py"]) / max(base["py"], 1)
    obj_drift = (statistics.fmean(s["objects"] for s in tail) - base["objects"]) / base["objects"]
    check("Python / GC 对象数稳定（辅助证据）",
          abs(obj_drift) < 0.05 and py_drift < 1.0,
          f"tracemalloc 漂移={py_drift*100:.1f}% · GC 对象漂移={obj_drift*100:.3f}%")

    qml_vals = [s["qml"] for s in samples]
    check("QML 对象数不增长（渲染帧 delegate 无泄漏）",
          max(qml_vals) <= base["qml"] and qml_vals[-1] == base["qml"],
          f"基线/最大/末值 = {base['qml']:.0f}/{max(qml_vals):.0f}/{qml_vals[-1]:.0f}")

    # ---- 可证伪：退化注入必须被漂移判定检出 ------------------------------
    retained: list[bytearray] = []
    for _ in range(LEAK_MB):
        retained.append(bytearray(1024 * 1024))
    injected = sample(root)
    injected_drift = (injected["rss"] - base["rss"]) / base["rss"]
    check("退化注入可证伪：人为保留 80 MB → 漂移检出",
          injected_drift >= SOAK_DRIFT_LIMIT,
          f"注入后 RSS={injected['rss']/1048576:.2f} MB · 漂移={injected_drift*100:.2f}% "
          f"≥5%（否则漂移判定无效）")
    retained.clear()
    released = sample(root)
    released_drift = (released["rss"] - base["rss"]) / base["rss"]
    check("释放注入后回落（判定非偶发）",
          released_drift < injected_drift,
          f"释放后漂移={released_drift*100:.3f}% < 注入时 {injected_drift*100:.2f}%")

    # ---- 治理 ------------------------------------------------------------
    check("对象池复用率与命令栈深度",
          virt.pool_rate >= 0.9 and virt.diagnostics()["violations_total"] == 0
          and all(s.diagnostics()["violations_total"] == 0
                  for s in (layers, vp, tags, view)),
          f"池复用率={virt.pool_rate:.3f} · 5 store 违规=0")
    check("soak 期间 QML 运行时 ERROR 零",
          not [m for m in MESSAGES if "ERROR" in m or "Error:" in m],
          f"消息={len(MESSAGES)}")

    h.close()
    print("\n边界：加速压力测试为累计操作负载次数等效，**非 24 h 墙钟挂机**；"
          "不覆盖时间相关定时器漂移与 OS 级内存碎片演化。")
    print(f"\ncheck_soak 24 h 等效门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
