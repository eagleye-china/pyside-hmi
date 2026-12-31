# src/pyside_hmi/runtime/inspector_store.py
"""属性检查器视图态单一写入口：基于 pyside-orbit ``NovaStore``。

Dogfooding 边界（与方案 §4 / §7 一致）：
- 分组、字段、当前值、绑定、变量候选等交互态归 ``NovaStore``，QML 单向绑定消费；
- 字段派生、类型校验、颜色令牌约束委托 L2 ``InspectorController``，store 不复制
  属性语义；编辑经 ``CommandStack`` 的最小补丁命令，与拖拽/选择共用同一栈；
- 通过 ``NovaStore.subscribe`` 订阅 ``SelectionStore.selected_ids``，选中即联动，
  不引入第二类选中真相；
- 沿用 F-03 绕行：QML 仅声明信号，由 ``attach_panel()`` 桥接 ``@action``。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.commands import CommandStack
from ..core.document import DocumentError, ProjectDocument
from ..core.inspector import InspectorController, InspectorError
from ..symbols.registry import SymbolRegistry
from .selection_store import SelectionStore


@store("hmi:inspector")
class InspectorStore(NovaStore):
    """博途式属性检查器视图态；QML 通过 ``hmiInspector`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.screen_id: str = ""
        self.element_id: str = ""
        self.title: str = "未选中图元"
        self.type_id: str = ""
        self.type_version: str = ""
        self.symbol_mode: str = ""
        self.groups: list[dict[str, Any]] = []
        # 叶子名避开 pyside-orbit 保留字：``fields`` 会生成私有属性 ``_fields``，
        # 与 NovaStore._fields（只读 property）冲突，见 docs/DOGFOODING_FEEDBACK.md F-04。
        self.field_list: list[dict[str, Any]] = []
        self.values: dict[str, Any] = {}
        self.bindings: dict[str, str] = {}
        self.variables: list[str] = []
        self.message: str = ""
        self._doc: ProjectDocument | None = None
        self._registry: SymbolRegistry | None = None
        self._controller: InspectorController | None = None
        self._selection: SelectionStore | None = None
        self._subscription: Any = None
        self._panel_connections: list[tuple[Any, Any]] = []

    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry,
             selection: SelectionStore | None = None, *,
             stack: CommandStack | None = None,
             controller: InspectorController | None = None) -> InspectorStore:
        """绑定文档/注册中心；``stack`` 应与选择、图元库共用同一实例。"""
        self._doc = doc
        self._registry = registry
        self._selection = selection
        self._controller = controller or InspectorController(doc, registry, stack)
        if selection is not None:
            sid = selection.diagnostics().get("screen", "")
            self.patch(screen_id=sid)
            self._subscription = selection.subscribe(self._on_selection_changed,
                                                     fields=("selected_ids",))
        else:
            self.patch(screen_id=doc.screens[0].id if doc.screens else "")
        self.refresh()
        return self

    # ---- 派生只读属性 ---------------------------------------------------
    @computed("field_list", "element_id")
    def field_count(self) -> int:
        return len(self.field_list)

    @computed("element_id", "message")
    def status(self) -> str:
        if self.message:
            return "diagnostic"
        return f"inspect:{self.element_id}" if self.element_id else "empty"

    # ---- 内部：选中联动与字段刷新 ---------------------------------------
    def _require_controller(self) -> InspectorController:
        if self._controller is None:
            raise RuntimeError("InspectorStore 尚未 bind() 文档")
        return self._controller

    def _active(self) -> tuple[str, str]:
        if self._selection is None:
            return self.screen_id, self.element_id
        sid = self._selection.diagnostics().get("screen", self.screen_id)
        ids = list(self._selection.selected_ids)
        return sid, (ids[0] if ids else "")

    def _on_selection_changed(self, _name: str, _value: Any) -> None:
        self.refresh()

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def refresh(self) -> None:
        """由文档 + 清单重新派生字段描述；不修改文档。"""
        sid, eid = self._active()
        if not sid or not eid:
            self.patch(screen_id=sid, element_id="", title="未选中图元",
                       type_id="", type_version="", symbol_mode="",
                       groups=[], field_list=[], values={}, bindings={},
                       variables=sorted(v.id for v in self._doc.variables) if self._doc else [],
                       message="")
            return
        try:
            schema = self._require_controller().describe(sid, eid)
        except (InspectorError, DocumentError) as exc:
            self.patch(element_id="", groups=[], field_list=[], values={},
                       bindings={}, message=str(exc))
            return
        count = len(self._selection.selected_ids) if self._selection else 1
        suffix = f" · 共 {count} 项" if count > 1 else ""
        self.patch(
            screen_id=sid, element_id=eid,
            title=schema.displayName + suffix,
            type_id=schema.type_id, type_version=schema.typeVersion,
            symbol_mode=schema.symbolMode,
            groups=[dict(g) for g in schema.groups],
            field_list=[f.to_dict() for f in schema.fields],
            values=schema.values(), bindings=schema.bindings(),
            variables=list(schema.variables), message="",
        )

    @action
    def set_field(self, name: str, value: Any) -> None:
        """提交一个字段编辑；非法值以诊断信息呈现，不中断 UI。"""
        sid, eid = self._active()
        if not eid:
            return
        try:
            self._require_controller().set_field(sid, eid, str(name), value)
        except (InspectorError, DocumentError, ValueError) as exc:
            self.patch(message=f"编辑被拒绝: {exc}")
            return
        self.patch(message="")
        self.refresh()

    @action
    def set_binding(self, prop: str, var_id: str) -> None:
        """绑定/解绑绑定槽；空串表示解绑。"""
        sid, eid = self._active()
        if not eid:
            return
        try:
            self._require_controller().set_binding(sid, eid, str(prop),
                                                   str(var_id) if var_id else None)
        except (InspectorError, DocumentError, ValueError) as exc:
            self.patch(message=f"绑定被拒绝: {exc}")
            return
        self.patch(message="")
        self.refresh()

    @action
    def undo(self) -> None:
        if self._selection is not None:
            self._selection.undo()  # subscribe 自动触发 refresh
        else:
            self._require_controller().stack.undo()
            self.refresh()

    @action
    def redo(self) -> None:
        if self._selection is not None:
            self._selection.redo()
        else:
            self._require_controller().stack.redo()
            self.refresh()

    # ---- QML PropertyInspector 信号桥接（F-03 绕行） ---------------------
    def attach_panel(self, panel: Any) -> int:
        pairs = (
            (panel.fieldEdited, self._on_field_edited),
            (panel.bindingChanged, self._on_binding_changed),
            (panel.inspectorUndo, self._on_undo),
            (panel.inspectorRedo, self._on_redo),
        )
        for sig, slot in pairs:
            sig.connect(slot)
        self._panel_connections = list(pairs)
        return len(pairs)

    def detach_panel(self) -> None:
        for sig, slot in self._panel_connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._panel_connections = []

    def _on_field_edited(self, name: str, value: Any) -> None:
        self.set_field(str(name), value)

    def _on_binding_changed(self, prop: str, var_id: str) -> None:
        self.set_binding(str(prop), str(var_id))

    def _on_undo(self) -> None:
        self.undo()

    def _on_redo(self) -> None:
        self.redo()

    def diagnostics(self) -> dict[str, Any]:
        base = dict(super().diagnostics())
        ctrl = self._controller
        return {**base, "screen": self.screen_id, "element": self.element_id,
                "controller": ctrl.diagnostics() if ctrl else None,
                "subscribed": self._subscription is not None}
