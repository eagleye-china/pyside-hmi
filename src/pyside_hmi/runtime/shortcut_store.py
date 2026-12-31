# src/pyside_hmi/runtime/shortcut_store.py
"""快捷键 / 命令面板视图态单一写入口：基于 pyside-orbit ``NovaStore``。

Dogfooding 边界（与方案 §4 / §7 一致）：
- 按键解析、序列冲突、命令面板检索、``when`` 上下文守卫全部委托 L2
  ``core.shortcuts``；本 store 只持有交互态（面板开关、查询词、结果、最近使用、
  待续序列、上下文快照）与**分发编排**，不复制任何算法；
- 所有动作经 ``_dispatch`` 调用其它面板 store 的 ``@action`` 受控写入口，
  编辑动作自然落到共享 ``CommandStack``，因此 ``Ctrl+Z/Y`` 对快捷键动作同样 100% 可逆；
- 沿用 F-03 绕行（QML 信号 → Python ``@action`` 桥接）、F-04/F-05 命名规避
  （叶子字段避开 ``fields``，内部方法避开 ``_<leaf>`` 私有存储名）。
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Callable

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.commands import CommandStack
from ..core.document import ProjectDocument
from ..core.shortcuts import (
    ACTION_CATALOG, CommandPalette, ShortcutController, ShortcutMap, StudioAction,
    is_enabled,
)
from ..symbols.registry import SymbolRegistry
from .inspector_store import InspectorStore
from .layer_store import LayerStore
from .library_store import LibraryStore
from .screen_tabs_store import ScreenTabsStore
from .selection_store import SelectionStore
from .viewport_store import ViewportStore

RECENT_LIMIT = 8
_NUDGE = {"up": (0.0, -1.0), "down": (0.0, 1.0),
          "left": (-1.0, 0.0), "right": (1.0, 0.0)}
_ZOOM_STEP = 1.2


def _args_of(action: StudioAction, value: str) -> tuple[Any, ...]:
    """QML 传入的可选值覆盖动作静态 args 的首项（用于重命名 / 类型 / 分组等）。"""
    if value not in ("", None):
        return (value, *action.args[1:]) if action.args else (value,)
    return action.args


# target → 分派函数（self, args）；只调用注入 store 的 @action，绝不直接写文档
_DISPATCH: dict[str, Callable[..., Any]] = {
    "app.palette": lambda s, a: s.toggle_palette(),
    "app.undo": lambda s, a: s.undo(),
    "app.redo": lambda s, a: s.redo(),
    "app.save": lambda s, a: s.save(),
    "app.validate": lambda s, a: s.validate(),
    "app.diagnostics": lambda s, a: s.diagnostics_view(),
    "app.shortcut_help": lambda s, a: s.shortcut_help(),
    "viewport.zoom_to_fit": lambda s, a: s._require("viewport").zoom_to_fit(),
    "viewport.reset_view": lambda s, a: s._require("viewport").reset_view(),
    "view.grid": lambda s, a: s.toggle_grid(),
    "view.snap": lambda s, a: s.toggle_snap(),
    "view.zoom_in": lambda s, a: s._require("viewport").zoom_by(_ZOOM_STEP),
    "view.zoom_out": lambda s, a: s._require("viewport").zoom_by(1.0 / _ZOOM_STEP),
    "view.mode": lambda s, a: s.toggle_mode(),
    "view.zoom_wheel": lambda s, a: s.zoom(float(a[0]) if a else 1.0,
                                           float(a[1]) if len(a) > 1 else 0.0,
                                           float(a[2]) if len(a) > 2 else 0.0),
    "view.pan_space": lambda s, a: s.pan(float(a[0]) if a else 0.0,
                                         float(a[1]) if len(a) > 1 else 0.0),
    "selection.duplicate": lambda s, a: s._require("selection").duplicate(),
    "selection.delete": lambda s, a: s._require("selection").delete(),
    "selection.select_all": lambda s, a: s._require("selection").select_all(),
    "selection.cycle": lambda s, a: s.cycle_selection(),
    "selection.clear": lambda s, a: s._require("selection").clear(),
    "selection.nudge": lambda s, a: s._require("selection").nudge(*_NUDGE.get(str(a[0]), (0.0, 0.0))) if a else None,
    "selection.align": lambda s, a: s._require("selection").align(str(a[0])) if a else None,
    "selection.distribute": lambda s, a: s._require("selection").distribute(str(a[0])) if a else None,
    "selection.z_order": lambda s, a: s._require("selection").z_order(str(a[0])) if a else None,
    "screens.create": lambda s, a: s._require("screens").create(),
    "screens.duplicate": lambda s, a: s._require("screens").duplicate(s._screen_id()),
    "screens.close": lambda s, a: s._require("screens").close(s._screen_id()),
    "screens.next": lambda s, a: s.step_screen(1),
    "screens.prev": lambda s, a: s.step_screen(-1),
    "screens.activate_first": lambda s, a: s._require("screens").activate(
        s._require("doc").screens[0].id if s._require("doc").screens else ""),
    "screen.rename": lambda s, a: s._require("screens").rename(
        s._screen_id(), str(a[0]) if a else "重命名画面"),
    "screen.set_kind": lambda s, a: s._require("screens").set_kind(
        s._screen_id(), str(a[0]) if a else "base"),
    "library.place_symbol": lambda s, a: s.place_symbol(str(a[0])) if a else "",
    "library.clear_filters": lambda s, a: s._require("library").clear_filters(),
    "library.show_favorites": lambda s, a: s._require("library").set_kind("__favorites__"),
    "library.show_recent": lambda s, a: s._require("library").set_kind("__recent__"),
    "layers.set_group_by": lambda s, a: s._require("layers").set_group_by(str(a[0])) if a else None,
    "layers.refresh": lambda s, a: s._require("layers").refresh(),
    "layers.toggle_visible_selected": lambda s, a: s._for_selection(
        lambda eid: s._require("layers").toggle_visible(eid)),
    "layers.toggle_locked_selected": lambda s, a: s._for_selection(
        lambda eid: s._require("layers").toggle_locked(eid)),
    "layers.rename_selected": lambda s, a: s._first_selection(
        lambda eid: s._require("layers").rename(eid, str(a[0]) if a else "新图层名")),
    "layers.reorder_selected": lambda s, a: s._first_selection(
        lambda eid: s._require("layers").reorder(eid, str(a[0]) if a else "front")),
    "layers.delete_selected": lambda s, a: s._first_selection(
        lambda eid: s._require("layers").delete(eid)),
    "inspector.refresh": lambda s, a: s._require("inspector").refresh(),
}


@store("hmi:shortcuts")
class ShortcutStore(NovaStore):
    """命令面板与快捷键视图态；QML 通过 ``hmiShortcuts`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.palette_open: bool = False
        self.query: str = ""
        self.results: list[dict[str, Any]] = []
        self.recent: list[str] = []
        self.active_chord: str = ""
        self.last_action: str = ""
        self.message: str = ""
        self.context: dict[str, Any] = {}
        self.grid_on: bool = True
        self.snap_on: bool = True
        self._doc: ProjectDocument | None = None
        self._registry: SymbolRegistry | None = None
        self._stack: CommandStack | None = None
        self._viewport: ViewportStore | None = None
        self._selection: SelectionStore | None = None
        self._library: LibraryStore | None = None
        self._inspector: InspectorStore | None = None
        self._layers: LayerStore | None = None
        self._screens: ScreenTabsStore | None = None
        self._map: ShortcutMap = ShortcutMap()
        self._palette: CommandPalette = CommandPalette()
        self._controller: ShortcutController = ShortcutController(self._map, self._palette)
        self._save_path: str = ""
        self._subscriptions: list[Any] = []
        self._connections: list[tuple[Any, Any]] = []

    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry, *,
             stack: CommandStack | None = None,
             viewport: ViewportStore | None = None,
             selection: SelectionStore | None = None,
             library: LibraryStore | None = None,
             inspector: InspectorStore | None = None,
             layers: LayerStore | None = None,
             screens: ScreenTabsStore | None = None,
             save_path: str = "") -> ShortcutStore:
        """注入全套面板 store 与共享命令栈；``stack`` 必须与其它面板共用同一实例。"""
        self._doc = doc
        self._registry = registry
        self._stack = stack or CommandStack(doc)
        self._viewport = viewport
        self._selection = selection
        self._library = library
        self._inspector = inspector
        self._layers = layers
        self._screens = screens
        self._save_path = str(save_path) or str(
            Path(tempfile.gettempdir()) / "nova_hmi_studio_e2e.hmi.json")
        if selection is not None:
            self._subscriptions.append(selection.subscribe(
                self._on_state_changed, fields=("selected_ids",)))
        if viewport is not None:
            self._subscriptions.append(viewport.subscribe(
                self._on_state_changed, fields=("active_screen", "mode")))
        self.refresh()
        return self

    # ---- 派生只读属性 ---------------------------------------------------
    @computed("results")
    def result_count(self) -> int:
        return len(self.results)

    @computed("palette_open", "query", "message")
    def status(self) -> str:
        if self.message:
            return "diagnostic"
        return f"palette:{'open' if self.palette_open else 'closed'}:{self.query}"

    # ---- 内部：上下文、刷新、分发 ---------------------------------------
    def _require(self, name: str) -> Any:
        obj = getattr(self, f"_{name}", None)
        if obj is None:
            raise RuntimeError(f"ShortcutStore 尚未 bind() {name}")
        return obj

    def _screen_id(self) -> str:
        if self._viewport is not None and self._viewport.active_screen:
            return self._viewport.active_screen
        if self._screens is not None and self._screens.active_id:
            return self._screens.active_id
        return self._doc.screens[0].id if self._doc and self._doc.screens else ""

    def _collect_context(self) -> dict[str, Any]:
        sel = self._selection
        ids = list(sel.selected_ids) if sel is not None else []
        stack = self._require("stack")
        vp = self._viewport
        return {
            "has_screen": bool(self._screen_id()),
            "has_selection": bool(ids),
            "selection_count": len(ids),
            "can_undo": stack.undo_depth > 0,
            "can_redo": stack.redo_depth > 0,
            "mode": vp.mode if vp is not None else "design",
            "palette_open": self.palette_open,
        }

    def _on_state_changed(self, _name: str, _value: Any) -> None:
        self.refresh()

    def _refresh_results(self) -> None:
        ctx = self._collect_context()
        hits = self._palette.search(self.query, recent=self.recent, context=None)
        self.patch(context=ctx,
                   results=[dict(a.to_dict(), enabled=is_enabled(a, ctx),
                                favorite=a.id in set(self.recent[:3]))
                            for a in hits])

    def _for_selection(self, fn: Callable[[str], Any]) -> None:
        for eid in list(self._require("selection").selected_ids):
            fn(eid)

    def _first_selection(self, fn: Callable[[str], Any]) -> None:
        ids = list(self._require("selection").selected_ids)
        if ids:
            fn(ids[0])

    def step_screen(self, delta: int) -> str:
        doc = self._require("doc")
        ids = [s.id for s in doc.screens]
        if not ids:
            return ""
        cur = self._screen_id()
        idx = ids.index(cur) if cur in ids else 0
        target = ids[(idx + int(delta)) % len(ids)]
        self._require("screens").activate(target)
        return target

    def cycle_selection(self) -> str:
        doc = self._require("doc")
        screen = doc.get_screen(self._screen_id())
        if screen is None:
            return ""
        ids = [e.id for e in screen.elements if e.visible and not e.locked]
        if not ids:
            return ""
        cur = list(self._require("selection").selected_ids)
        idx = ids.index(cur[0]) + 1 if cur and cur[0] in ids else 0
        target = ids[idx % len(ids)]
        self._require("selection").select([target])
        return target

    def toggle_grid(self) -> None:
        on = not self.grid_on
        self.patch(grid_on=on)
        if self._selection is not None:
            self._selection.set_snap(grid=on, edge_center=self.snap_on)
        if self._library is not None:
            self._library._grid_size = 10.0 if on else 0.0
        self.patch(message=f"网格已{'开启' if on else '关闭'}")

    def toggle_snap(self) -> None:
        on = not self.snap_on
        self.patch(snap_on=on)
        if self._selection is not None:
            self._selection.set_snap(grid=self.grid_on, edge_center=on)
        self.patch(message=f"智能吸附已{'开启' if on else '关闭'}")

    def toggle_mode(self) -> None:
        vp = self._require("viewport")
        vp.set_mode("preview" if vp.mode == "design" else "design")
        self.patch(message=f"已切换至{'预览' if vp.mode == 'preview' else '设计'}态")

    def validate(self) -> int:
        doc, reg = self._require("doc"), self._require("registry")
        issues = doc.errors(reg)
        self.patch(message=f"一致性检查: {len(issues)} 个错误"
                           + (f"（{issues[0]}）" if issues else "，工程自洽"))
        return len(issues)

    def diagnostics_view(self) -> dict[str, Any]:
        d = self.diagnostics()
        self.patch(message=f"视图态诊断: {d['bindings']} 快捷键 / {d['actions']} 动作")
        return d

    def shortcut_help(self) -> str:
        text = (f"快捷键速查: {self._map.diagnostics()['bindings']} 组绑定 / "
                f"{len(self._map.actions)} 个动作 / 2 种指针手势")
        self.patch(message=text)
        return text

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def refresh(self) -> None:
        """由各 store 实态刷新上下文与命令结果；不修改文档。"""
        self._refresh_results()

    @action
    def open_palette(self) -> None:
        self.patch(palette_open=True, query="", message="")
        self._refresh_results()

    @action
    def close_palette(self) -> None:
        self._controller.reset()
        self.patch(palette_open=False, active_chord="", message="")
        self._refresh_results()

    @action
    def toggle_palette(self) -> None:
        self.close_palette() if self.palette_open else self.open_palette()

    @action
    def set_query(self, text: str) -> None:
        self.patch(query=str(text))
        self._refresh_results()

    @action
    def key_pressed(self, combo: str) -> dict[str, Any]:
        """QML ``StudioShortcutHandler`` 上报的规范化按键串 → L2 解析 → 分发。"""
        text = str(combo)
        if not text.strip():
            # 纯修饰键按下 / QML 无法识别的键：静默忽略，不产生异常也不扰动状态
            self.patch(message="")
            return {"actionId": "", "state": "none", "sequence": [],
                    "label": "", "message": ""}
        res = self._controller.feed(text, context=self._collect_context())
        self.patch(active_chord=res.label if res.state == "pending" else "")
        if res.state == "matched":
            self._dispatch(res.action_id)
        elif res.state == "disabled":
            self.patch(message=res.message)
        elif res.state == "pending":
            self.patch(message=res.message)
        else:
            self.patch(message="")
        return res.to_dict()

    @action
    def run_action(self, action_id: str, value: str = "") -> bool:
        """命令面板点击 / 工具条触发；``value`` 覆盖动作首参。"""
        return self._dispatch(str(action_id), value=str(value))

    @action
    def place_symbol(self, type_id: str, view_x: float = -1.0,
                     view_y: float = -1.0) -> str:
        """完整拖放链路（begin → update → commit），供命令面板与端到端拖出画面。"""
        lib = self._require("library")
        doc = self._require("doc")
        if view_x < 0 or view_y < 0:
            view_x = float(doc.manifest.canvasBase.width) / 2.0
            view_y = float(doc.manifest.canvasBase.height) / 2.0
        lib.begin_drag(str(type_id))
        lib.update_drag(float(view_x), float(view_y))
        return lib.commit_drop(float(view_x), float(view_y))

    @action
    def zoom(self, factor: float, view_x: float = 0.0, view_y: float = 0.0) -> float:
        """Ctrl+滚轮手势：以指针为锚点缩放（委托 ViewportStore.@action）。"""
        return self._require("viewport").zoom_at(float(view_x), float(view_y), float(factor))

    @action
    def pan(self, dx: float, dy: float) -> None:
        """Space+拖拽手势：平移画布（委托 ViewportStore.@action）。"""
        self._require("viewport").pan_by(float(dx), float(dy))

    @action
    def undo(self) -> None:
        stack = self._require("stack")
        cmd = stack.undo()
        self._after_stack(cmd, "撤销")

    @action
    def redo(self) -> None:
        stack = self._require("stack")
        cmd = stack.redo()
        self._after_stack(cmd, "重做")

    def _after_stack(self, cmd: Any, label: str) -> None:
        """栈变更后联动各面板视图态（与 ScreenTabsStore._after_mutation 同口径）。

        撤销「新建画面」类命令后 ``active_screen`` 可能悬空指向已删除画面，
        故先由 ScreenTabsStore.refresh() 解析有效落位并回写视口，避免后续动作
        以失效画面 id 调用受控入口。
        """
        if self._screens is not None:
            self._screens.refresh()
            target = self._screens.active_id
            if self._viewport is not None and self._viewport.active_screen != target:
                self._viewport.set_active_screen(target)
        if self._selection is not None:
            self._selection.clear()
        if self._inspector is not None:
            self._inspector.refresh()
        if self._layers is not None:
            self._layers.refresh()
        self.patch(message=f"{label}: {cmd.name if cmd else '无可撤销/重做命令'}")
        self._refresh_results()

    @action
    def save(self) -> str:
        path = self._require("doc").save(self._save_path)
        self.patch(message=f"已保存 {Path(path).name}")
        return str(path)

    def _dispatch(self, action_id: str, value: str = "") -> bool:
        """按 ``ACTION_CATALOG.target`` 分发；``when`` 守卫失败不执行、不入 recent。"""
        mapping = self._map.action_by_id
        item = mapping.get(action_id)
        if item is None:
            self.patch(message=f"未知动作: {action_id}")
            return False
        ctx = self._collect_context()
        if not is_enabled(item, ctx):
            self.patch(message=f"{item.title} 当前不可用（{item.when_label}）")
            return False
        fn = _DISPATCH.get(item.target)
        if fn is None:
            self.patch(message=f"动作未接入分发器: {item.target}")
            return False
        before = self.message
        try:
            fn(self, _args_of(item, value))
        except (ValueError, RuntimeError, TypeError) as exc:
            self.patch(message=f"动作执行被拒绝: {exc}")
            return False
        # 动作自身设置了诊断信息（一致性检查/快捷键速查/撤销链）时保留，否则给默认回执
        message = self.message if self.message != before else f"已执行 {item.title}"
        recent = [action_id, *[a for a in self.recent if a != action_id]][:RECENT_LIMIT]
        self.patch(recent=recent, last_action=action_id, message=message)
        self._refresh_results()
        return True

    # ---- QML StudioShortcutHandler / CommandPalette 信号桥接（F-03 绕行）----
    def attach_handler(self, handler: Any, palette: Any = None) -> int:
        pairs: list[tuple[Any, Any]] = [
            (handler.keyPressed, self._on_key),
            (handler.zoomRequested, self._on_zoom),
            (handler.panRequested, self._on_pan),
        ]
        if palette is not None:
            pairs += [
                (palette.paletteQueryChanged, self._on_query),
                (palette.actionTriggered, self._on_action),
                (palette.paletteClosed, self._on_close),
            ]
        for sig, slot in pairs:
            sig.connect(slot)
        self._connections = pairs
        return len(pairs)

    def detach_handler(self) -> None:
        for sig, slot in self._connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._connections = []

    def _on_key(self, combo: str) -> None:
        self.key_pressed(str(combo))

    def _on_zoom(self, factor: float, x: float, y: float) -> None:
        self.zoom(float(factor), float(x), float(y))

    def _on_pan(self, dx: float, dy: float) -> None:
        self.pan(float(dx), float(dy))

    def _on_query(self, text: str) -> None:
        self.set_query(str(text))

    def _on_action(self, action_id: str) -> None:
        self.run_action(str(action_id))

    def _on_close(self) -> None:
        self.close_palette()

    def diagnostics(self) -> dict[str, Any]:
        base = dict(super().diagnostics())
        return {**base, "actions": len(self._map.actions),
                **{"bindings": self._map.diagnostics()["bindings"]},
                "controller": self._controller.diagnostics(),
                "subscribed": len(self._subscriptions),
                "savePath": Path(self._save_path).name if self._save_path else "",
                "dispatched": len(_DISPATCH)}
