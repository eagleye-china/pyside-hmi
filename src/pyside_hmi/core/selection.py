# src/pyside_hmi/core/selection.py
"""选择、拖动、8 手柄缩放与智能吸附（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.1 / §6.2 落地：
- 拖拽合成层：``*_preview`` 只计算预览几何与参考线，**绝不修改 ProjectDocument**；
  松手时经 ``CommandStack`` 一次性提交最小几何补丁，拖动中不重算绑定与规则；
- 智能吸附：网格 + 边/中心/等距三色参考线（红=edge、蓝=center、绿=spacing，
  承袭 Mini-Designer 语义），算法独立在 Python 侧便于单测；
- 所有写入经 ``CommandStack``，支持 Ctrl+Z/Y 与 AI 协同审计。
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

from .commands import (
    AddElementsCommand,
    Command,
    CommandStack,
    Geometry,
    GeometryPatch,
    GeometryPatchCommand,
    RemoveElementsCommand,
)
from .document import DocumentError, ProjectDocument, Screen, ScreenElement
from .viewport import Rect, Viewport
from ..symbols.registry import SymbolRegistry

HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")
# 三色参考线语义令牌（NovaTheme 语义色，不写裸 hex）
GUIDE_TOKENS = {"edge": "NovaTheme.negative", "center": "NovaTheme.info",
                "spacing": "NovaTheme.positive"}
ALIGN_MODES = frozenset({"left", "hcenter", "right", "top", "vcenter", "bottom"})
Z_ACTIONS = frozenset({"front", "back", "forward", "backward"})
DEFAULT_TOLERANCE = 6.0
DEFAULT_MIN_SIZE = 8.0


class SelectionError(ValueError):
    """选择或编辑交互参数非法。"""


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise SelectionError(f"{name} 必须为有限数值: {value!r}")
    return float(value)


@dataclass(frozen=True)
class SnapGuide:
    """吸附参考线（视图层依据 ``kind`` 映射红/蓝/绿）。"""
    axis: str
    kind: str
    position: float
    token: str

    def to_dict(self) -> dict[str, Any]:
        return {"axis": self.axis, "kind": self.kind,
                "position": self.position, "token": self.token}


@dataclass(frozen=True)
class SnapResult:
    """吸附后的位移增量与参考线集合。"""
    dx: float
    dy: float
    guides: tuple[SnapGuide, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"dx": self.dx, "dy": self.dy,
                "guides": [g.to_dict() for g in self.guides]}


@dataclass(frozen=True)
class DragPreview:
    """拖动/缩放预览：几何补丁草稿 + 参考线，不触碰文档。"""
    screen_id: str
    deltas: dict[str, Geometry]
    guides: tuple[SnapGuide, ...] = ()
    dx: float = 0.0
    dy: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"screenId": self.screen_id,
                "deltas": {k: dict(v) for k, v in self.deltas.items()},
                "guides": [g.to_dict() for g in self.guides],
                "dx": self.dx, "dy": self.dy}


def compute_snap(base: Rect, dx: float, dy: float, others: list[Rect], *,
                 grid_size: int | float = 0, tolerance: float = DEFAULT_TOLERANCE,
                 snap: bool = True) -> SnapResult:
    """计算智能吸附：边/中心/等距优先，网格兜底；返回修正后的 (dx, dy) 与三色参考线。

    锚点统一使用相对 ``base`` 起点的偏移 ``(0, size/2, size)``，因此候选位移为
    ``candidate = target - anchor - start``；等距与网格均在同一 delta 空间比较。
    """
    dx, dy = _finite(dx, "dx"), _finite(dy, "dy")
    tol = _finite(tolerance, "tolerance")
    if tol < 0:
        raise SelectionError("tolerance 不能为负")
    if not snap:
        return SnapResult(dx, dy)
    guides: list[SnapGuide] = []

    for axis in ("x", "y"):
        start = base.x if axis == "x" else base.y
        size = base.w if axis == "x" else base.h
        delta = dx if axis == "x" else dy
        anchors = (0.0, size / 2.0, size)
        best: tuple[float, float, str, float] | None = None  # err, delta, kind, guide_pos

        for other in others:
            ostart = other.x if axis == "x" else other.y
            osize = other.w if axis == "x" else other.h
            for target, kind in ((ostart, "edge"), (ostart + osize, "edge"),
                                 (ostart + osize / 2.0, "center")):
                for anchor in anchors:
                    candidate = target - anchor - start
                    err = abs(candidate - delta)
                    if err > tol:
                        continue
                    rank = (err, 0 if kind == "center" else 1)
                    if best is None or rank < (best[0], 0 if best[2] == "center" else 1):
                        best = (err, candidate, kind, target)

        # 等距吸附：移动体夹在两个其他元素之间时使两侧间隙相等
        cur_left, cur_right = start + delta, start + delta + size
        lefts = [o.right if axis == "x" else o.bottom for o in others]
        rights = [o.x if axis == "x" else o.y for o in others]
        lefts = [v for v in lefts if v <= cur_left + tol]
        rights = [v for v in rights if v >= cur_right - tol]
        if lefts and rights:
            a, b = max(lefts), min(rights)
            gap_left, gap_right = cur_left - a, b - cur_right
            if gap_left >= -tol and gap_right >= -tol and abs(gap_left - gap_right) <= tol:
                candidate = delta + (gap_right - gap_left) / 2.0
                err = abs(candidate - delta)
                if best is None or err < best[0]:
                    best = (err, candidate, "spacing", (a + b) / 2.0)

        # 网格兜底：无参考线命中时按最近格点修正位移，不产生伪参考线
        if best is None and grid_size and float(grid_size) > 0:
            step = float(grid_size)
            candidate = round((start + delta) / step) * step - start
            if abs(candidate - delta) <= tol:
                best = (abs(candidate - delta), candidate, "grid", start + candidate)

        if best is not None:
            if axis == "x":
                dx = best[1]
            else:
                dy = best[1]
            if best[2] in GUIDE_TOKENS:
                guides.append(SnapGuide(axis, best[2], best[3], GUIDE_TOKENS[best[2]]))

    return SnapResult(dx, dy, tuple(guides))


def compute_handles(bounds: Rect) -> dict[str, tuple[float, float]]:
    """返回 8 个缩放手柄在文档坐标下的位置。"""
    cx, cy = bounds.center
    return {
        "nw": (bounds.x, bounds.y), "n": (cx, bounds.y), "ne": (bounds.right, bounds.y),
        "e": (bounds.right, cy), "se": (bounds.right, bounds.bottom),
        "s": (cx, bounds.bottom), "sw": (bounds.x, bounds.bottom), "w": (bounds.x, cy),
    }


class SelectionController:
    """画布选择/拖动编辑内核；视图坐标转换由调用方经 ``Viewport`` 完成。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry | None = None,
                 stack: CommandStack | None = None, *,
                 tolerance: float = DEFAULT_TOLERANCE,
                 min_size: float = DEFAULT_MIN_SIZE) -> None:
        self.doc = doc
        self.registry = registry
        self.stack = stack or CommandStack(doc)
        self.tolerance = _finite(tolerance, "tolerance")
        self.min_size = _finite(min_size, "min_size")
        if self.min_size <= 0:
            raise SelectionError("min_size 必须为正数")
        self._selected: list[str] = []

    @property
    def selected_ids(self) -> tuple[str, ...]:
        return tuple(self._selected)

    # ---- 选择 -----------------------------------------------------------
    def _require_screen(self, screen_id: str) -> Screen:
        return self.doc._require_screen(screen_id)

    @staticmethod
    def _editable(el: ScreenElement) -> bool:
        """图层树语义：隐藏或锁定的图元不参与画布选择/编辑。"""
        return bool(el.visible) and not bool(el.locked)

    def _selected_elements(self, screen_id: str) -> list[ScreenElement]:
        screen = self._require_screen(screen_id)
        by_id = set(self._selected)
        return [el for el in screen.elements if el.id in by_id and self._editable(el)]

    def select(self, ids: Any) -> tuple[str, ...]:
        self._selected = list(dict.fromkeys(str(i) for i in ids))
        return self.selected_ids

    def clear(self) -> None:
        self._selected = []

    def prune_selection(self, screen_id: str) -> tuple[str, ...]:
        """清理已不存在/隐藏/锁定的悬空选中 id（Undo/Redo/删画面后调用）。"""
        valid = {el.id for el in self._require_screen(screen_id).elements if self._editable(el)}
        self._selected = [eid for eid in self._selected if eid in valid]
        return self.selected_ids

    def select_all(self, screen_id: str) -> tuple[str, ...]:
        return self.select([el.id for el in self._require_screen(screen_id).elements
                            if self._editable(el)])

    def toggle(self, element_id: str) -> tuple[str, ...]:
        if element_id in self._selected:
            self._selected.remove(element_id)
        else:
            self._selected.append(element_id)
        return self.selected_ids

    def pick(self, screen_id: str, doc_x: float, doc_y: float, *,
             additive: bool = False) -> str | None:
        """z 序点选；additive 时支持 Shift 切换选中状态。"""
        screen = self._require_screen(screen_id)
        candidates = [el for el in screen.elements if self._editable(el)]
        hit = Viewport.hit_test(candidates, _finite(doc_x, "doc_x"), _finite(doc_y, "doc_y"))
        if hit is None:
            if not additive:
                self.clear()
            return None
        if additive:
            self.toggle(hit.id)
        else:
            self.select([hit.id])
        return hit.id

    def marquee(self, screen_id: str, rect: Rect, *, additive: bool = False) -> tuple[str, ...]:
        """框选与矩形相交的所有元素（按 z 升序稳定输出）。"""
        screen = self._require_screen(screen_id)
        hits = [el.id for el in sorted(screen.elements, key=lambda e: (e.z, 0))
                if self._editable(el) and rect.intersects(Rect(el.x, el.y, el.w, el.h))]
        if additive:
            return self.select([*self._selected, *hits])
        return self.select(hits)

    def bounds(self, screen_id: str, *, ids: Any = None) -> Rect | None:
        selected = self._selected_elements(screen_id) if ids is None else [
            el for el in self._require_screen(screen_id).elements if el.id in set(ids)]
        if not selected:
            return None
        x0 = min(el.x for el in selected)
        y0 = min(el.y for el in selected)
        x1 = max(el.x + el.w for el in selected)
        y1 = max(el.y + el.h for el in selected)
        return Rect(x0, y0, x1 - x0, y1 - y0)

    def handles(self, screen_id: str) -> dict[str, tuple[float, float]]:
        b = self.bounds(screen_id)
        return compute_handles(b) if b else {}

    # ---- 拖动预览与提交 --------------------------------------------------
    def _snap_others(self, screen_id: str) -> list[Rect]:
        by_id = set(self._selected)
        return [Rect(el.x, el.y, el.w, el.h)
                for el in self._require_screen(screen_id).elements
                if el.id not in by_id]

    def drag_preview(self, screen_id: str, dx: float, dy: float, *,
                     snap: bool = True, grid_size: int | float = 0,
                     tolerance: float | None = None) -> DragPreview:
        """拖动预览：仅返回目标几何与参考线，不修改文档。"""
        els = self._selected_elements(screen_id)
        if not els:
            return DragPreview(screen_id, {}, ())
        base = self.bounds(screen_id)
        assert base is not None
        snap_result = compute_snap(
            base, dx, dy, self._snap_others(screen_id),
            grid_size=grid_size,
            tolerance=self.tolerance if tolerance is None else tolerance,
            snap=snap)
        sx, sy = snap_result.dx, snap_result.dy
        deltas = {el.id: {"x": el.x + sx, "y": el.y + sy,
                          "w": el.w, "h": el.h, "z": el.z} for el in els}
        return DragPreview(screen_id, deltas, snap_result.guides, sx, sy)

    def commit_drag(self, screen_id: str, dx: float, dy: float, *,
                    snap: bool = True, grid_size: int | float = 0,
                    tolerance: float | None = None,
                    merge_key: str = "") -> GeometryPatchCommand | None:
        preview = self.drag_preview(screen_id, dx, dy, snap=snap,
                                    grid_size=grid_size, tolerance=tolerance)
        if not preview.deltas:
            return None
        patch = self._geometry_patch(screen_id, preview.deltas)
        cmd = GeometryPatchCommand(screen_id, patch, label="move", merge_key=merge_key)
        if any(before != after for before, after in patch.values()):
            return self.stack.execute(cmd)  # type: ignore[return-value]
        return None

    def _geometry_patch(self, screen_id: str, target: dict[str, Geometry]) -> GeometryPatch:
        screen = self._require_screen(screen_id)
        patch: GeometryPatch = {}
        for eid, geom in target.items():
            el = screen.get_element(eid)
            if el is None:
                raise DocumentError(f"元素不存在: {screen_id}/{eid}")
            patch[eid] = (el.geometry, {k: geom[k] for k in ("x", "y", "w", "h", "z")})
        return patch

    def nudge(self, screen_id: str, dx: float, dy: float, *,
              merge: bool = True) -> GeometryPatchCommand | None:
        """方向键微调；默认 150 ms 内连续按键合并为一条撤销记录。"""
        return self.commit_drag(screen_id, dx, dy, snap=False,
                                merge_key=f"nudge:{screen_id}" if merge else "")

    # ---- 8 手柄缩放 -----------------------------------------------------
    def resize_preview(self, screen_id: str, handle: str, dx: float, dy: float, *,
                       keep_aspect: bool = False, snap: bool = False,
                       grid_size: int | float = 0) -> DragPreview:
        """8 手柄缩放预览；多元素按整体包围盒同比缩放，保持最小尺寸不翻折。"""
        if handle not in HANDLES:
            raise SelectionError(f"未知手柄: {handle!r}（应为 {HANDLES}）")
        els = self._selected_elements(screen_id)
        base = self.bounds(screen_id)
        if not els or base is None:
            return DragPreview(screen_id, {}, ())
        dx, dy = _finite(dx, "dx"), _finite(dy, "dy")
        # 锚点：西/北手柄固定对侧边，其余手柄固定左上；保证 8 手柄语义一致
        anchor_x = base.right if "w" in handle else base.x
        anchor_y = base.bottom if "n" in handle else base.y
        raw_w = base.w + (dx if "e" in handle else (-dx if "w" in handle else 0.0))
        raw_h = base.h + (dy if "s" in handle else (-dy if "n" in handle else 0.0))
        new_w, new_h = max(self.min_size, raw_w), max(self.min_size, raw_h)
        if keep_aspect and base.w > 0 and base.h > 0:
            scale = max(new_w / base.w, new_h / base.h)
            new_w, new_h = max(self.min_size, base.w * scale), max(self.min_size, base.h * scale)
        if snap and grid_size and float(grid_size) > 0:
            step = float(grid_size)
            new_w = max(self.min_size, round(new_w / step) * step)
            new_h = max(self.min_size, round(new_h / step) * step)
        left = anchor_x - new_w if "w" in handle else anchor_x
        top = anchor_y - new_h if "n" in handle else anchor_y
        sx = new_w / base.w if base.w > 0 else 1.0
        sy = new_h / base.h if base.h > 0 else 1.0
        deltas = {
            el.id: {"x": left + (el.x - base.x) * sx,
                    "y": top + (el.y - base.y) * sy,
                    "w": max(self.min_size, el.w * sx),
                    "h": max(self.min_size, el.h * sy),
                    "z": el.z}
            for el in els
        }
        return DragPreview(screen_id, deltas)

    def commit_resize(self, screen_id: str, handle: str, dx: float, dy: float, *,
                      keep_aspect: bool = False, snap: bool = False,
                      grid_size: int | float = 0,
                      merge_key: str = "") -> GeometryPatchCommand | None:
        preview = self.resize_preview(screen_id, handle, dx, dy,
                                      keep_aspect=keep_aspect, snap=snap, grid_size=grid_size)
        if not preview.deltas:
            return None
        patch = self._geometry_patch(screen_id, preview.deltas)
        cmd = GeometryPatchCommand(screen_id, patch, label=f"resize:{handle}", merge_key=merge_key)
        if any(before != after for before, after in patch.values()):
            return self.stack.execute(cmd)  # type: ignore[return-value]
        return None

    # ---- 对齐与分布 -----------------------------------------------------
    def align(self, screen_id: str, mode: str) -> GeometryPatchCommand | None:
        if mode not in ALIGN_MODES:
            raise SelectionError(f"未知对齐模式: {mode!r}（应为 {sorted(ALIGN_MODES)}）")
        els = self._selected_elements(screen_id)
        base = self.bounds(screen_id)
        if len(els) < 2 or base is None:
            return None
        target: dict[str, Geometry] = {}
        for el in els:
            x, y = el.x, el.y
            if mode == "left":
                x = base.x
            elif mode == "hcenter":
                x = base.center[0] - el.w / 2.0
            elif mode == "right":
                x = base.right - el.w
            elif mode == "top":
                y = base.y
            elif mode == "vcenter":
                y = base.center[1] - el.h / 2.0
            elif mode == "bottom":
                y = base.bottom - el.h
            target[el.id] = {"x": x, "y": y, "w": el.w, "h": el.h, "z": el.z}
        return self._execute_target(screen_id, target, label=f"align:{mode}")

    def distribute(self, screen_id: str, axis: str = "x") -> GeometryPatchCommand | None:
        """等距分布（≥3 元素）；首末元素保持不动，中间按中心等间隔排列。"""
        if axis not in ("x", "y"):
            raise SelectionError(f"分布轴非法: {axis!r}（应为 x/y）")
        center_of = lambda e: (e.x + e.w / 2.0) if axis == "x" else (e.y + e.h / 2.0)
        els = sorted(self._selected_elements(screen_id), key=lambda e: (center_of(e), e.id))
        if len(els) < 3:
            return None
        first_center, last_center = center_of(els[0]), center_of(els[-1])
        step = (last_center - first_center) / (len(els) - 1)
        target: dict[str, Geometry] = {}
        for idx, el in enumerate(els):
            center = first_center + idx * step
            target[el.id] = {
                "x": center - el.w / 2.0 if axis == "x" else el.x,
                "y": center - el.h / 2.0 if axis == "y" else el.y,
                "w": el.w, "h": el.h, "z": el.z,
            }
        return self._execute_target(screen_id, target, label=f"distribute:{axis}")

    def z_order(self, screen_id: str, action: str) -> Command | None:
        """调整选中元素 Z 序：front / back / forward / backward。"""
        if action not in Z_ACTIONS:
            raise SelectionError(f"未知 Z 序操作: {action!r}（应为 {sorted(Z_ACTIONS)}）")
        els = self._selected_elements(screen_id)
        if not els:
            return None
        all_els = self._require_screen(screen_id).elements
        zs = [el.z for el in all_els]
        z_min, z_max = min(zs), max(zs)
        target: dict[str, Geometry] = {}
        for el in els:
            z = el.z
            if action == "front":
                z = z_max + 1
            elif action == "back":
                z = z_min - 1
            elif action == "forward":
                z = el.z + 1
            elif action == "backward":
                z = el.z - 1
            target[el.id] = {"x": el.x, "y": el.y, "w": el.w, "h": el.h, "z": z}
        return self._execute_target(screen_id, target, label=f"z:{action}")

    def _execute_target(self, screen_id: str, target: dict[str, Geometry],
                        *, label: str, merge_key: str = "") -> GeometryPatchCommand | None:
        patch = self._geometry_patch(screen_id, target)
        cmd = GeometryPatchCommand(screen_id, patch, label=label, merge_key=merge_key)
        if any(before != after for before, after in patch.values()):
            return self.stack.execute(cmd)  # type: ignore[return-value]
        return None

    # ---- 复制与删除 -----------------------------------------------------
    def duplicate(self, screen_id: str, *, offset: tuple[float, float] = (20.0, 20.0)) -> tuple[str, ...]:
        """Ctrl+D 偏移复制；新 id 自动去冲突，经 CommandStack 可撤销。"""
        els = self._selected_elements(screen_id)
        if not els:
            return ()
        screen = self._require_screen(screen_id)
        existing = screen.element_ids()
        ox, oy = _finite(offset[0], "offset.x"), _finite(offset[1], "offset.y")
        clones: list[ScreenElement] = []
        for el in els:
            n = 1
            while True:
                candidate = f"{el.id}_copy{n}"
                if candidate not in existing:
                    break
                n += 1
            existing.add(candidate)
            clone = copy.deepcopy(el)
            clone.id = candidate
            clone.x += ox
            clone.y += oy
            clone.z += 1
            clones.append(clone)
        cmd = AddElementsCommand(screen_id, clones, self.registry)
        self.stack.execute(cmd)
        return self.select([c.id for c in clones])

    def delete(self, screen_id: str) -> tuple[str, ...]:
        """删除选中元素，经 CommandStack 可撤销。"""
        els = self._selected_elements(screen_id)
        if not els:
            return ()
        removed = tuple(el.id for el in els)
        self.stack.execute(RemoveElementsCommand(screen_id, els))
        self.clear()
        return removed

    def diagnostics(self) -> dict[str, Any]:
        return {"selected": list(self._selected), **self.stack.diagnostics()}
