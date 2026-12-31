# src/pyside_hmi/runtime/runtime_view_store.py
"""运行视图 store：``@store("hmi:runtime")``（StateRule 运行视图）。

正向 Dogfooding：继承 ``pyside-orbit`` ``NovaStore``；``@action`` 受控写，
``@computed`` 派生，``patch`` 一次发布整帧解析结果供 QML 单向绑定。

规则求值全部委托 ``core.state_rules.StateRuleEngine``（白名单 AST），
本 store 不复制表达式、优先级合并或绑定解析逻辑；只读消费
``TagRuntimeStore`` 的 ``values`` / ``qualities``，不反向写标签。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.document import ProjectDocument
from ..core.state_rules import StateRuleEngine
from ..symbols.registry import SymbolRegistry
from .tag_store import TagRuntimeStore

VIEW_MODES = frozenset({"design", "preview", "runtime"})


@store("hmi:runtime")
class RuntimeViewStore(NovaStore):
    """每元素最终属性（静态 + 绑定 + 规则覆盖）的视图态入口。"""

    def __init__(self) -> None:
        super().__init__()
        self.frame: int = 0
        self.screen: str = ""
        self.mode: str = "runtime"
        self.resolved: dict[str, dict[str, Any]] = {}
        self.element_ids: list[str] = []
        self.hits: list[dict[str, Any]] = []
        self.active_alarms: list[str] = []
        self.quality_skips: int = 0
        self.compile_errors: list[str] = []
        self._doc: ProjectDocument | None = None
        self._tags: TagRuntimeStore | None = None
        self._engine: StateRuleEngine = StateRuleEngine()

    # ---- 派生只读（只依赖叶子字段） -------------------------------------
    @computed("resolved")
    def element_count(self) -> int:
        return len(self.resolved)

    @computed("hits")
    def hit_count(self) -> int:
        return len(self.hits)

    @computed("active_alarms")
    def alarm_count(self) -> int:
        return len(self.active_alarms)

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def bind(self, doc: ProjectDocument, tags_store: TagRuntimeStore,
             registry: SymbolRegistry | None = None, *,
             screen: str | None = None) -> RuntimeViewStore:
        """绑定文档、标签 store 与图元注册表；编译规则，不修改文档。"""
        self._doc = doc
        self._tags = tags_store
        self._engine = StateRuleEngine()
        errors = self._engine.bind(doc, registry)
        default_screen = screen or next((s.id for s in doc.screens if s.kind == "base"),
                                        doc.screens[0].id if doc.screens else "")
        self.patch(screen=default_screen, frame=0, compile_errors=list(errors))
        self.refresh()
        return self

    @action
    def set_screen(self, screen_id: str) -> None:
        if self._doc is not None and self._doc.get_screen(screen_id) is None:
            raise ValueError(f"画面不存在: {screen_id}")
        self.patch(screen=screen_id)
        self.refresh()

    @action
    def set_mode(self, mode: str) -> None:
        if mode not in VIEW_MODES:
            raise ValueError(f"视图模式非法: {mode!r}（应为 {sorted(VIEW_MODES)}）")
        self.patch(mode=mode)

    @action
    def refresh(self) -> dict[str, dict[str, Any]]:
        """消费标签 store 当前值，求值一帧并一次 patch 发布（帧合并）。"""
        if self._tags is None or self._doc is None or not self.screen:
            return {}
        result = self._engine.evaluate(
            self.screen, dict(self._tags.values),
            qualities=dict(self._tags.qualities))
        ids = [e.id for e in (self._doc.get_screen(self.screen).elements
                              if self._doc.get_screen(self.screen) else [])]
        self.patch(
            frame=self.frame + 1,
            resolved=result.resolved,
            element_ids=ids,
            hits=[h.to_dict() for h in result.hits],
            active_alarms=list(result.active_alarms),
            quality_skips=result.skipped_quality,
        )
        return result.resolved

    # ---- 只读查询与诊断 -------------------------------------------------
    def prop(self, element_id: str, name: str, default: Any = None) -> Any:
        return self.resolved.get(element_id, {}).get(name, default)

    def referenced_variables(self) -> set[str]:
        return self._engine.referenced_variables()

    def diagnostics(self) -> dict[str, Any]:
        return {**super().diagnostics(),
                "engine": self._engine.diagnostics(),
                "screen": self.screen, "mode": self.mode,
                "tagsStore": self._tags.store_id if self._tags is not None else None}
