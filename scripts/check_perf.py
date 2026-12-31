# scripts/check_perf.py
"""方案 §8 统一门禁 · 带渲染帧的帧率实测（P5 产业化性能，2026-12-31）。

兑现 §6.2 / §9.6 中「2000 图元缩放/拖拽 ≥30 fps（目标 60 fps）」与
「10 Hz 刷新下帧时间 p95 ≤16.7 ms」两项量化指标，并补齐附录 I 遗留的
「真实渲染帧 delegate 计数」证据。

与既有八套离屏门禁的区别：本脚本通过 ``render_frame_harness`` 启动真实 Qt Quick
渲染循环（QQuickView.show + grabWindow），QML Repeater 的 delegate 实体被真实
实例化（QML 侧 ``Component.onCompleted`` 计数可证伪），每帧耗时来自
``grabWindow()`` 的同步渲染墙钟时间。

**口径边界（不虚报）**：software 渲染后端 + offscreen 平台，无 GPU / 无窗口
合成器 / 无真实显示刷新率；折算 fps 为 CPU 场景图渲染成本倒数，仅作同环境下
可复现的相对证据，不等同于生产 GPU 帧率。退出码 0 全通过。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(SRC))

from render_frame_harness import (  # noqa: E402
    DATA_HZ, FPS_FLOOR, FRAME_BUDGET_MS, RenderFrameHarness, frame_stats,
)
from PySide6.QtCore import qInstallMessageHandler  # noqa: E402

from pyside_hmi.core import (  # noqa: E402
    CommandStack, FrameStats, LayerController, ProjectDocument, ScreenElement,
)
from pyside_hmi.core.selection import SelectionController  # noqa: E402
from pyside_hmi.runtime import (  # noqa: E402
    LayerStore, RuntimeViewStore, SelectionStore, TagRuntimeStore, ViewportStore,
    VirtualizationStore,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402

MESSAGES: list[str] = []
FAILURES: list[str] = []
N_ELEMENTS = 2000
DRAG_FRAMES = 60


def handler(_mode, _ctx, message: str) -> None:
    MESSAGES.append(message)


def check(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(f"{name}: {detail}")


# 真实设计器组件组合（与 p5_verify_virtualization.py 同一 wrapper 口径）
STUDIO_QML = """
import QtQuick
import Nova.HMI.Studio
import Nova.HMI.Canvas
Item {
    id: root
    width: 1200; height: 720
    readonly property int rowCount: tree.rowCount
    readonly property int windowCount: tree.windowCount
    readonly property int surfaceRows: surface.visibleElementIds.length
    readonly property int nodeCount: tree.nodes.length
    LayerTreePanel { id: tree; x: 0; y: 0; width: 300; height: 720; layers: hmiLayers }
    RuntimeSurface { id: surface; x: 300; y: 0; width: 600; height: 720
        virtualization: hmiVirtualization }
    Viewport { id: viewport; x: 900; y: 0; width: 300; height: 720 }
}
"""

# delegate 实例化计数脚手架：内嵌于门禁脚本，不属于交付 QML 组件，
# 因此不受「零裸控件」静态约束；用 Component.onCompleted 精确计数。
COUNT_QML = """
import QtQuick
Item {
    id: root
    width: 360; height: 640
    property int created: 0
    property int modelN: 0
    Repeater { model: root.modelN
        Rectangle { width: 360; height: 46
            color: index % 2 ? "#1b2430" : "#243447"
            Component.onCompleted: root.created++ }
    }
}
"""


def build_stores():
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
    for i in range(N_ELEMENTS):
        screen.elements.append(ScreenElement(
            f"rf_{i}", "basic.hmi_rect", "1.0.0",
            x=(i % 40) * 48, y=(i // 40) * 48, w=40, h=40))
    layers.refresh()
    virt.cull()
    return doc, reg, stack, vp, sel, layers, virt, tags, view


def main() -> int:
    qInstallMessageHandler(handler)
    doc, reg, stack, vp, sel, layers, virt, tags, view = build_stores()

    # ---- 1. 带渲染帧的真实设计器组合 ------------------------------------
    h = RenderFrameHarness(1200, 720)
    for name, obj in (("hmiLayers", layers), ("hmiVirtualization", virt),
                      ("hmiViewport", vp), ("hmiSelection", sel),
                      ("hmiTags", tags), ("hmiRuntime", view)):
        h.set_context(name, obj)
    root = h.load(STUDIO_QML)
    _, first_img = h.frame_times(1)
    check("真实渲染循环启动（QQuickView.show + grabWindow）",
          h.exposed and h.first_frame_ms > 0 and first_img is not None
          and not first_img.isNull(),
          f"isExposed={h.exposed} · 首帧={h.first_frame_ms:.2f} ms · "
          f"图像={first_img.width()}x{first_img.height()}")

    check("2000 图元下窗口化模型仍是唯一 delegate 模型",
          root.property("rowCount") == 17 and root.property("windowCount") == 17
          and root.property("nodeCount") >= N_ELEMENTS
          and layers.instantiated == 17,
          f"QML 行={root.property('rowCount')} · 全量节点={root.property('nodeCount')} · "
          f"store 实例化={layers.instantiated}")

    # ---- 2. delegate 实例化硬证据（窗口化 vs 全量）-----------------------
    hc = RenderFrameHarness(360, 640)
    croot = hc.load(COUNT_QML)
    counts: dict[int, tuple[int, float]] = {}
    for n in (17, 1000):
        croot.setProperty("modelN", 0)
        hc.pulse()
        t0 = time.perf_counter()
        croot.setProperty("modelN", n)
        hc.pulse()
        hc.frame_times(1)
        load_ms = (time.perf_counter() - t0) * 1000.0
        counts[n] = (int(croot.property("created")), load_ms)
    c17, t17 = counts[17]
    c1000, t1000 = counts[1000]
    check("渲染帧 delegate 实例化计数（Component.onCompleted 可证伪）",
          c17 == 17 and c1000 == 1000 + 17,
          f"17 行 → created 累计 {c17} · 1000 行 → 累计 {c1000}"
          "（累计口径，含首轮 17）")
    check("全量实例化的首帧成本显著高于窗口化",
          t1000 > t17 and t1000 / max(t17, 0.001) >= 3.0,
          f"窗口化={t17:.2f} ms · 全量={t1000:.2f} ms · 比值={t1000 / max(t17, 0.001):.1f}×")
    # 计数脚手架用完后独立 harness 的稳态帧耗时
    ts_full, _ = hc.frame_times(20)
    s_full = frame_stats(ts_full)
    check("全量 1000 delegate 稳态渲染帧可测（非零且非异常）",
          s_full["p50"] > 0 and s_full["count"] == 20,
          f"p50={s_full['p50']:.3f} ms · p95={s_full['p95']:.3f} ms · "
          f"折算 {s_full['fps_p50']:.0f} fps")
    hc.close()

    # ---- 3. 2000 图元缩放/拖拽帧率 --------------------------------------
    # §6.2「拖拽合成层」语义：拖动只更新视口变换与 SelectionOverlay，
    # **不重算裁剪/绑定/规则**；裁剪在手势开始与结束时各做一次（节流）。
    def drag_step(i: int) -> None:
        if i % 2 == 0:
            vp.zoom_at(300.0, 240.0, 1.0 + 0.002 * ((i % 11) - 5))
        else:
            vp.pan_by((-1) ** i * 6.0, (-1) ** (i // 2) * 4.0)

    virt.cull()  # 手势开始前一次
    ts_drag, _ = h.frame_times(DRAG_FRAMES, before_frame=drag_step)
    virt.cull()  # 手势结束后重算
    s_drag = frame_stats(ts_drag)
    check("2000 图元缩放/拖拽 ≥30 fps（software 渲染帧口径）",
          s_drag["fps_p50"] >= FPS_FLOOR and s_drag["p50"] <= 1000.0 / FPS_FLOOR,
          f"{DRAG_FRAMES} 帧 · p50={s_drag['p50']:.3f} ms → {s_drag['fps_p50']:.0f} fps · "
          f"p95={s_drag['p95']:.3f} ms · p99={s_drag['p99']:.3f} ms · "
          f"max={s_drag['max']:.3f} ms")
    check("缩放/拖拽帧时间 p95 ≤16.7 ms（目标 60 fps）",
          s_drag["p95"] <= FRAME_BUDGET_MS,
          f"p95={s_drag['p95']:.3f} ms · 超预算帧={s_drag['budget_hits']}/{DRAG_FRAMES}")

    # 节流必要性的可证伪证据：违反 §6.2 在每帧重算裁剪会产出重帧
    def drag_with_cull(i: int) -> None:
        drag_step(i)
        virt.cull()

    ts_bad, _ = h.frame_times(12, before_frame=drag_with_cull)
    s_bad = frame_stats(ts_bad)
    check("裁剪节流必要性：每帧重算裁剪 → 重帧（反向口径，不作达标判定）",
          s_bad["budget_hits"] > 0 and s_bad["p95"] > s_drag["p95"],
          f"每帧 cull p95={s_bad['p95']:.2f} ms / 超预算={s_bad['budget_hits']}/12 · "
          f"节流后 p95={s_drag['p95']:.3f} ms（裁剪必须节流，不可每帧执行）")

    # 稳态帧（无视图变更）作为对照，量化「拖拽合成层」增量
    ts_idle, _ = h.frame_times(20)
    s_idle = frame_stats(ts_idle)
    check("稳态/拖拽双口径对照（可证伪，不虚报增量方向）",
          s_idle["count"] == 20 and s_idle["p50"] > 0 and s_drag["p50"] > 0,
          f"稳态 p50={s_idle['p50']:.3f} ms · 拖拽 p50={s_drag['p50']:.3f} ms")

    # ---- 4. 10 Hz 数据刷新帧时间 p95 ------------------------------------
    def data_frame(_i: int) -> None:
        tags.tick(1.0 / DATA_HZ)
        view.refresh()

    ts_data, _ = h.frame_times(DATA_HZ * 10, before_frame=data_frame)
    s_data = frame_stats(ts_data)
    check("10 Hz 数据刷新下帧时间 p95 ≤16.7 ms",
          s_data["p95"] <= FRAME_BUDGET_MS and s_data["count"] == 100,
          f"100 帧 · p50={s_data['p50']:.3f} ms · p95={s_data['p95']:.3f} ms · "
          f"p99={s_data['p99']:.3f} ms · 超预算={s_data['budget_hits']}")

    # ---- 5. L2 FrameStats 与实测分位数口径一致 ---------------------------
    fs = FrameStats()
    fs.extend(ts_drag)
    d = fs.diagnostics()
    # diagnostics() 对分位数 round(4)，故与未 round 的属性比较容差取 5e-4
    check("core.virtualization.FrameStats 与实测分位数同源",
          abs(fs.p95 - s_drag["p95"]) < 1e-9
          and abs(d["p50"] - s_drag["p50"]) <= 5e-4,
          f"L2 p95={fs.p95:.3f} ms · harness p95={s_drag['p95']:.3f} ms · "
          f"diagnostics(round4) Δ={abs(d['p50'] - s_drag['p50']):.6f}")

    # ---- 6. 治理 ---------------------------------------------------------
    check("渲染帧期间 QML 运行时 ERROR 零",
          not [m for m in MESSAGES if "ERROR" in m or "Error:" in m],
          f"消息={len(MESSAGES)} · ERROR="
          f"{len([m for m in MESSAGES if 'ERROR' in m or 'Error:' in m])}")
    check("各 store 零违规（渲染帧只读绑定不污染视图态）",
          all(s.diagnostics()["violations_total"] == 0
              for s in (layers, virt, vp, tags, view)),
          "layers/virt/viewport/tags/runtime 均 violations_total=0")

    h.close()
    print("\n口径边界：software 后端 + offscreen 平台，无 GPU/窗口合成器；"
          "折算 fps 为场景图 CPU 渲染成本倒数，非生产 GPU 帧率。")
    print(f"\ncheck_perf 带渲染帧门禁: {len(FAILURES)} FAIL")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
