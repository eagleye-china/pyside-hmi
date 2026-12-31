# src/pyside_hmi/runtime/layer_store.py
"""图层树视图态单一写入口：基于 pyside-orbit ``NovaStore``。

Dogfooding 边界（与方案 §4 / §7 一致）：
- 检索词、分组模式、节点列表、显隐/锁定镜像等交互态归 ``NovaStore``，QML 单向绑定消费；
- 图层派生与编辑语义委托 L2 ``LayerTree`` / ``LayerController``，store 不复制 z 序、
  检索或最小补丁算法；编辑经共享 ``CommandStack``，与拖放/选择/检查器 100% 可逆；
- 以 ``NovaStore.subscribe`` 订阅 ``SelectionStore.selected_ids`` 与
  ``ViewportStore.active_screen``，实现「画布选中即高亮、切屏即刷新」，不引入第二类真相；
- 沿用 F-03 绕行：QML 仅声明信号，由 ``attach_panel()`` 桥接 ``@action``，
  ``detach_panel()`` 完整退场；叶子名避开 F-04 保留字。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.commands import CommandStack
from ..core.document import ProjectDocument
from ..core.layers import LAYER_GROUP_MODES, LayerController, LayerError
from ..core.virtualization import DEFAULT_OVERSCAN, VirtualWindow
from ..symbols.registry import SymbolRegistry
from .selection_store import SelectionStore
from .viewport_store import ViewportStore


@store("hmi:layers")
class LayerStore(NovaStore):
    """图层树面板视图态；QML 通过 ``hmiLayers`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.screen_id: str = ""
        self.query: str = ""
        self.group_by: str = "kind"
        self.nodes: list[dict[str, Any]] = []
        self.groups: list[dict[str, Any]] = []
        self.hidden_ids: list[str] = []
        self.locked_ids: list[str] = []
        self.selected_ids: list[str] = []
        self.total: int = 0
        self.hidden_count: int = 0
        self.locked_count: int = 0
        self.selected_count: int = 0
        self.max_z: int = -1
        self.message: str = ""
        # P5 行窗口化状态（视图态叶子；QML 以 window_count + window_start 复用 delegate）
        self.scroll_y: float = 0.0
        self.row_stride: float = 46.0
        self.viewport_height: float = 588.0
        self.overscan: float = DEFAULT_OVERSCAN
        self.window_start: int = 0
        self.window_count: int = 0
        self._virt: VirtualWindow = VirtualWindow(
            0, self.viewport_height, self.row_stride, overscan=self.overscan)
        self._doc: ProjectDocument | None = None
        self._registry: SymbolRegistry | None = None
        self._controller: LayerController | None = None
        self._selection: SelectionStore | None = None
        self._viewport: ViewportStore | None = None
        self._subscriptions: list[Any] = []
        self._panel_connections: list[tuple[Any, Any]] = []

    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry,
             selection: SelectionStore | None = None,
             viewport: ViewportStore | None = None, *,
             stack: CommandStack | None = None,
             controller: LayerController | None = None) -> LayerStore:
        """绑定文档/注册中心；``stack`` 与拖放、选择、检查器、标签栏共用同一实例。"""
        self._doc = doc
        self._registry = registry
        self._selection = selection
        self._viewport = viewport
        self._controller = controller or LayerController(doc, registry, stack)
        if selection is not None:
            self._subscriptions.append(selection.subscribe(
                self._on_selection_changed, fields=("selected_ids",)))
        if viewport is not None:
            self._subscriptions.append(viewport.subscribe(
                self._on_screen_changed, fields=("active_screen",)))
        self.refresh()
        return self

    # ---- 派生只读属性 ---------------------------------------------------
    @computed("nodes", "screen_id")
    def node_count(self) -> int:
        return len(self.nodes)

    @computed("nodes", "query", "message", "total")
    def status(self) -> str:
        if self.message:
            return "diagnostic"
        return f"layers:{self.group_by}:{self.query}:{len(self.nodes)}/{self.total}"

    # P5 窗口化投影（只读；QML 用 window_count/window_start 复用 delegate）
    @computed("nodes", "window_start", "window_count")
    def window_nodes(self) -> list[dict[str, Any]]:
        return list(self.nodes[self.window_start:self.window_start + self.window_count])

    @computed("window_start", "row_stride")
    def window_offset(self) -> float:
        return self.window_start * self.row_stride

    @computed("nodes", "window_count")
    def instantiated(self) -> int:
        return min(self.window_count, len(self.nodes))

    # ---- 内部：真相获取与刷新 -------------------------------------------
    def _require_controller(self) -> LayerController:
        if self._controller is None:
            raise RuntimeError("LayerStore 尚未 bind() 文档")
        return self._controller

    def _active_screen_id(self) -> str:
        if self._viewport is not None and self._viewport.active_screen:
            return self._viewport.active_screen
        if self._selection is not None:
            sid = self._selection.diagnostics().get("screen", "")
            if sid:
                return sid
        return self._doc.screens[0].id if self._doc and self._doc.screens else ""

    def _selected(self) -> list[str]:
        return list(self._selection.selected_ids) if self._selection is not None else []

    def _on_selection_changed(self, _name: str, _value: Any) -> None:
        self.refresh()

    def _on_screen_changed(self, _name: str, _value: Any) -> None:
        self.patch(query="")
        self.refresh()

    def _sync_selection(self) -> None:
        """触发画布 Overlay 重算（不改选中集），用于 Z 序/显隐后的手柄刷新。"""
        if self._selection is not None:
            self._selection.select(list(self._selection.selected_ids))

    @action
    def refresh(self) -> None:
        """由文档 + 清单重新派生图层节点；不修改文档。"""
        sid = self._active_screen_id()
        if not sid:
            self.patch(screen_id="", nodes=[], groups=[], hidden_ids=[], locked_ids=[],
                       selected_ids=[], total=0, hidden_count=0, locked_count=0,
                       selected_count=0, max_z=-1, message="")
            self._sync_window()
            return
        try:
            snap = self._require_controller().describe(
                sid, selected_ids=self._selected(), query=self.query,
                group_by=self.group_by)
        except (LayerError, ValueError) as exc:
            self.patch(message=f"图层刷新失败: {exc}")
            return
        self.patch(
            screen_id=sid, nodes=[n.to_dict() for n in snap.nodes],
            groups=[dict(g) for g in snap.groups],
            hidden_ids=[n.element_id for n in snap.nodes if not n.visible],
            locked_ids=[n.element_id for n in snap.nodes if n.locked],
            selected_ids=[n.element_id for n in snap.nodes if n.selected],
            total=snap.total, hidden_count=snap.hidden_count,
            locked_count=snap.locked_count, selected_count=snap.selected_count,
            max_z=snap.max_z, message="",
        )
        self._sync_window()

    # ---- P5 窗口化编排（L2 内核为唯一投影事实源）-----------------------
    def _sync_window(self, *, force: bool = False) -> bool:
        """把 ``VirtualWindow`` 的投影同步到视图态叶子；返回窗口区间是否变化。"""
        self._virt.configure(total=len(self.nodes), viewport_size=self.viewport_height,
                             item_stride=self.row_stride, overscan=self.overscan)
        if force:
            self._virt.set_scroll(self._virt.scroll, force=True)
        sl = self._virt.slice
        changed = sl.start != self.window_start or sl.count != self.window_count
        updates: dict[str, Any] = {}
        if changed:
            updates["window_start"] = sl.start
            updates["window_count"] = sl.count
        if changed or sl.scroll != self.scroll_y:
            updates["scroll_y"] = sl.scroll
        if updates:
            self.patch(**updates)
        return changed

    @action
    def scroll_to(self, y: float) -> float:
        """滚动到内容坐标；窗口未越界时只更新 scroll_y，不重建 delegate。"""
        self._virt.set_scroll(float(y))
        self._sync_window()
        return self.scroll_y

    @action
    def set_viewport(self, height: float) -> None:
        if float(height) <= 0:
            raise ValueError("viewport_height 必须为正数")
        self.patch(viewport_height=float(height))
        self._sync_window(force=True)

    @action
    def set_row_stride(self, stride: float) -> None:
        if float(stride) <= 0:
            raise ValueError("row_stride 必须为正数")
        self.patch(row_stride=float(stride))
        self._sync_window(force=True)

    @action
    def set_overscan(self, value: float) -> None:
        if not 0.0 <= float(value) < 1.0:
            raise ValueError("overscan 应在 [0, 1) 内")
        self.patch(overscan=float(value))
        self._sync_window(force=True)

    @action
    def ensure_visible(self, index: int) -> float:
        """把第 index 行滚入可视区（键盘导航 / 选中联动）。"""
        self._virt.ensure_visible(int(index))
        self._sync_window()
        return self.scroll_y

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def set_query(self, text: str) -> None:
        self.patch(query=str(text))
        self.refresh()

    @action
    def set_group_by(self, mode: str) -> None:
        if mode not in LAYER_GROUP_MODES:
            self.patch(message=f"未知分组模式: {mode}")
            return
        self.patch(group_by=mode)
        self.refresh()

    @action
    def select(self, element_id: str, additive: bool = False) -> None:
        """图层行选中 → 画布选中集（subscribe 自动刷新高亮与检查器）。"""
        if self._selection is None:
            self.refresh()
            return
        ids = list(self._selection.selected_ids)
        if additive:
            ids = [i for i in ids if i != element_id] if element_id in ids else [*ids, element_id]
        else:
            ids = [element_id]
        self._selection.select(ids)
        self.refresh()

    def _edit(self, fn, *args: Any) -> None:
        try:
            fn(self._active_screen_id(), *args)
        except (LayerError, ValueError) as exc:
            self.patch(message=f"图层操作被拒绝: {exc}")
            return
        self.patch(message="")
        self._sync_selection()
        self.refresh()

    @action
    def toggle_visible(self, element_id: str) -> None:
        ctrl = self._require_controller()
        self._edit(ctrl.toggle_visible, str(element_id))

    @action
    def toggle_locked(self, element_id: str) -> None:
        ctrl = self._require_controller()
        self._edit(ctrl.toggle_locked, str(element_id))

    @action
    def rename(self, element_id: str, name: str) -> None:
        ctrl = self._require_controller()
        self._edit(ctrl.rename, str(element_id), str(name))

    @action
    def reorder(self, element_id: str, action_name: str) -> None:
        ctrl = self._require_controller()
        self._edit(ctrl.reorder, str(element_id), str(action_name))

    @action
    def delete(self, element_id: str) -> None:
        ctrl = self._require_controller()
        self._edit(ctrl.delete, [str(element_id)])

    @action
    def undo(self) -> None:
        self._require_controller().stack.undo()
        self._sync_selection()
        self.refresh()

    @action
    def redo(self) -> None:
        self._require_controller().stack.redo()
        self._sync_selection()
        self.refresh()

    # ---- QML LayerTreePanel 信号桥接（F-03 绕行） ------------------------
    def attach_panel(self, panel: Any) -> int:
        pairs = (
            (panel.layerQueryChanged, self._on_query),
            (panel.layerGroupChanged, self._on_group),
            (panel.layerSelected, self._on_select),
            (panel.layerVisibilityToggled, self._on_visible),
            (panel.layerLockToggled, self._on_lock),
            (panel.layerRenamed, self._on_rename),
            (panel.layerReordered, self._on_reorder),
            (panel.layerDeleted, self._on_delete),
            (panel.layersUndo, self._on_undo),
            (panel.layersRedo, self._on_redo),
        )
        for sig, slot in pairs:
            sig.connect(slot)
        self._panel_connections = list(pairs)
        return len(pairs)

    def attach_scroll(self, panel: Any) -> int:
        """P5 增量契约：单独桥接滚动意图，不改变 ``attach_panel`` 的 10 信号基线。"""
        pair = (panel.layerScrolled, self._on_scroll)
        pair[0].connect(pair[1])
        self._panel_connections.append(pair)
        return 1

    def _on_scroll(self, delta: float) -> None:
        self.scroll_to(self.scroll_y + float(delta))

    def detach_panel(self) -> None:
        for sig, slot in self._panel_connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._panel_connections = []

    def _on_query(self, text: str) -> None:
        self.set_query(str(text))

    def _on_group(self, mode: str) -> None:
        self.set_group_by(str(mode))

    def _on_select(self, eid: str, additive: bool) -> None:
        self.select(str(eid), bool(additive))

    def _on_visible(self, eid: str) -> None:
        self.toggle_visible(str(eid))

    def _on_lock(self, eid: str) -> None:
        self.toggle_locked(str(eid))

    def _on_rename(self, eid: str, name: str) -> None:
        self.rename(str(eid), str(name))

    def _on_reorder(self, eid: str, act: str) -> None:
        self.reorder(str(eid), str(act))

    def _on_delete(self, eid: str) -> None:
        self.delete(str(eid))

    def _on_undo(self) -> None:
        self.undo()

    def _on_redo(self) -> None:
        self.redo()

    def diagnostics(self) -> dict[str, Any]:
        base = dict(super().diagnostics())
        ctrl = self._controller
        return {**base, "screen": self.screen_id,
                "controller": ctrl.diagnostics() if ctrl else None,
                "subscribed": len(self._subscriptions),
                "virtualization": self._virt.diagnostics(),
                "windowNodes": len(self.window_nodes),
                "instantiated": self.instantiated}
