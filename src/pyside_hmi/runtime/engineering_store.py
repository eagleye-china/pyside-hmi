# src/pyside_hmi/runtime/engineering_store.py
"""P3 博途级工程 · 问题面板/类型差异/母版/报警/工程包视图态。

``@store("hmi:engineering")`` 正向 Dogfooding ``pyside-orbit``：``@action``
受控写、``@computed`` 派生、``patch`` 一次发布；全部工程语义**委托**
``core.engineering`` / ``core.nhmpack`` 的 L2 内核，本 store 不复制校验、
差异、求值、打包算法。

反向边界（F-04 / F-05）：叶子名避开 ``fields``；不定义任何 ``_<leaf>``
同名辅助方法（``auto_properties`` 以 ``_<leaf>`` 作私有存储会覆盖业务方法）。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

import json

from ..core.commands import CommandStack
from ..core.document import ProjectDocument
from ..core.engineering import (
    ActionPipeline, AlarmEngine, EngineeringValidator, MasterInheritance,
    TypeInstanceDiff,
)
from ..core.macro import MACRO_LIMITS, MacroEngine, MacroError, diagnostics as macro_diag
from ..core.nhmpack import NhmPack
from ..symbols.registry import SymbolRegistry


@store("hmi:engineering")
class EngineeringStore(NovaStore):
    """博途级工程问题面板与工程语义编排入口。"""

    def __init__(self) -> None:
        super().__init__()
        self.problems: list[dict[str, Any]] = []
        self.problem_count: int = 0
        self.error_count: int = 0
        self.warning_count: int = 0
        self.located_count: int = 0
        self.query: str = ""
        self.master_chain: list[str] = []
        self.inherited_count: int = 0
        self.cycle_count: int = 0
        self.diff_list: list[dict[str, Any]] = []
        self.diff_count: int = 0
        self.active_alarms: list[dict[str, Any]] = []
        self.alarm_count: int = 0
        self.variable_count: int = 0
        self.connection_count: int = 0
        self.screen_count: int = 0
        self.pack_path: str = ""
        self.pack_sha: str = ""
        self.pack_size: int = 0
        self.screen_id: str = ""
        self.message: str = ""
        # P3 受限宏切片：控制台视图态（叶子名避开 fields 与 _<leaf> 同名方法）
        self.macro_name: str = ""
        self.macro_source: str = ""
        self.macro_statements: int = 0
        self.macro_expressions: int = 0
        self.macro_depth: int = 0
        self.macro_steps: int = 0
        self.macro_branches: int = 0
        self.macro_actions: list[dict[str, Any]] = []
        self.macro_action_count: int = 0
        self.macro_errors: list[str] = []
        self.macro_ok: bool = True
        self.macro_diag_text: str = ""
        self._doc_ref: ProjectDocument | None = None
        self._registry_ref: SymbolRegistry | None = None
        self._stack_ref: CommandStack | None = None
        self._validator: EngineeringValidator | None = None
        self._masters: MasterInheritance | None = None
        self._diffs: TypeInstanceDiff | None = None
        self._alarms: AlarmEngine | None = None
        self._pipeline: ActionPipeline | None = None
        self._macro: MacroEngine | None = None
        self._program: Any = None
        self._effects: dict[str, Any] = {}
        self._connections: list[tuple[Any, Any]] = []

    # ---- 派生只读（只依赖叶子字段） -------------------------------------
    @computed("problems", "query")
    def visible_problems(self) -> list[dict[str, Any]]:
        q = self.query.strip().lower()
        if not q:
            return list(self.problems)
        return [p for p in self.problems
                if q in str(p.get("code", "")).lower()
                or q in str(p.get("message", "")).lower()
                or q in str(p.get("screen", "")).lower()
                or q in str(p.get("element", "")).lower()]

    @computed("error_count", "problem_count")
    def gate(self) -> str:
        if self.error_count:
            return "blocked"
        return "clean" if self.problem_count == 0 else "warning"

    @computed("macro_ok", "macro_errors")
    def macro_gate(self) -> str:
        """受限宏控制台门禁：编译/执行/派生动作任一失败即阻断。"""
        return "clean" if self.macro_ok and not self.macro_errors else "blocked"

    # ---- 副作用回调（由宿主注入，L4 不自行产生 I/O）----------------------
    def attach_effects(self, *, writer=None, navigator=None,
                       popup_handler=None, context_provider=None) -> int:
        self._effects = {"writer": writer, "navigator": navigator,
                         "popup_handler": popup_handler,
                         "context_provider": context_provider}
        return sum(1 for v in self._effects.values() if v is not None)

    def _default_context(self) -> dict[str, Any]:
        """宏表达式的只读变量上下文：宿主注入优先，否则取文档变量当前值。"""
        provider = self._effects.get("context_provider")
        if provider is not None:
            return dict(provider())
        if self._doc_ref is None:
            return {}
        return {v.id: v.value for v in self._doc_ref.variables}

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry | None = None,
             stack: CommandStack | None = None) -> EngineeringStore:
        self._doc_ref = doc
        self._registry_ref = registry
        self._stack_ref = stack
        self._validator = EngineeringValidator(doc, registry)
        self._masters = MasterInheritance(doc)
        self._diffs = TypeInstanceDiff(doc, registry) if registry is not None else None
        self._alarms = AlarmEngine(doc)
        self._macro = MacroEngine()
        self._pipeline = ActionPipeline(doc, self._macro)
        self._masters.snapshot()
        self.refresh()
        return self

    @action
    def refresh(self) -> int:
        """重算问题面板、母版链、计数；不修改文档。"""
        if self._validator is None or self._doc_ref is None:
            self.patch(message="工程内核未绑定")
            return 0
        doc = self._doc_ref
        problems = [p.to_dict() for p in self._validator.check()]
        summary = self._validator.summary()
        sid = next((s.id for s in doc.screens if s.kind == "base"),
                   doc.screens[0].id if doc.screens else "")
        chain = self._masters.chain(sid) if self._masters and sid else []
        inherited = (len(self._masters.inherited_elements(sid))
                     if self._masters and sid else 0)
        cycles = self._masters.cycles() if self._masters else []
        self.patch(
            problems=problems, problem_count=summary["total"],
            error_count=summary["errors"], warning_count=summary["warnings"],
            located_count=summary["located"],
            master_chain=chain, inherited_count=inherited, cycle_count=len(cycles),
            variable_count=len(doc.variables), connection_count=len(doc.connections),
            screen_count=len(doc.screens), screen_id=sid, message="",
        )
        return len(problems)

    @action
    def set_query(self, text: str) -> int:
        self.patch(query=str(text))
        return len(self.visible_problems)

    def _resolve_target(self, type_id: str,
                        target: dict[str, Any] | None) -> dict[str, Any]:
        """空 target（或 QML QJSValue）视为「库类型版本升级」意图：bump 次版本号。"""
        # QML var 参数是 QJSValue，不是 dict；仅接受非空 Python dict 作为显式清单
        if isinstance(target, dict) and target:
            return target
        if self._registry_ref is None or not self._registry_ref.has(type_id):
            raise ValueError(f"类型 {type_id} 不存在于当前库")
        data = self._registry_ref.get(type_id).to_dict()
        parts = str(data.get("version", "1.0.0")).split(".")
        major = parts[0] if parts else "1"
        minor = parts[1] if len(parts) > 1 else "0"
        data["version"] = f"{major}.{int(minor) + 1}.0"
        return data

    @action
    def preview_type(self, type_id: str,
                     target: dict[str, Any] | None = None) -> int:
        """改库类型版本后的实例差异预览（不写文档）。"""
        if self._diffs is None:
            self.patch(message="未绑定 SymbolRegistry，无法预览类型差异")
            return 0
        try:
            diffs = self._diffs.preview(type_id, self._resolve_target(type_id, target))
        except ValueError as exc:
            self.patch(message=f"类型差异预览失败: {exc}")
            return 0
        self.patch(diff_list=[d.to_dict() for d in diffs],
                   diff_count=len(diffs), message="")
        return len(diffs)

    @action
    def follow_type(self, type_id: str,
                    target: dict[str, Any] | None = None) -> int:
        """跟随库类型版本；经 CommandStack 输出可逆最小补丁命令。"""
        if self._diffs is None or self._stack_ref is None:
            self.patch(message="未绑定 Registry 或 CommandStack，无法跟随")
            return 0
        try:
            diffs = self._diffs.follow(type_id, self._resolve_target(type_id, target),
                                       self._stack_ref)
        except ValueError as exc:
            self.patch(message=f"类型跟随失败: {exc}")
            return 0
        self.refresh()
        self.patch(diff_list=[d.to_dict() for d in diffs],
                   diff_count=len(diffs))
        return len(diffs)

    @action
    def sync_master(self, master_id: str) -> int:
        """母版变更向下增量同步报告；返回受影响画面数。"""
        if self._masters is None:
            self.patch(message="母版内核未绑定")
            return 0
        try:
            rep = self._masters.sync(master_id)
        except ValueError as exc:
            self.patch(message=f"母版同步失败: {exc}")
            return 0
        self.patch(message=(f"母版 {master_id} 增量: +{len(rep.added)} "
                            f"-{len(rep.removed)} ~{len(rep.updated)} · "
                            f"影响 {len(rep.dependents)} 画面")
                   if rep.changed else f"母版 {master_id} 无变更")
        return len(rep.dependents)

    @action
    def evaluate_alarms(self, values: dict[str, Any],
                        qualities: dict[str, str] | None = None) -> int:
        """求值报警规则并刷新活动报警列表。"""
        if self._alarms is None:
            self.patch(message="报警引擎未绑定")
            return 0
        ev = self._alarms.evaluate(values, qualities=qualities)
        self.patch(active_alarms=[e.to_dict() for e in ev.active],
                   alarm_count=len(ev.active))
        return len(ev.active)

    @action
    def pack(self, path: str) -> str:
        """导出 ``.nhmpack`` 并记录指纹。"""
        if self._doc_ref is None:
            self.patch(message="工程文档未绑定")
            return ""
        try:
            info = NhmPack.pack(self._doc_ref, path)
        except ValueError as exc:
            self.patch(message=f"打包失败: {exc}")
            return ""
        self.patch(pack_path=info.path, pack_sha=info.project_sha256,
                   pack_size=info.size, message="")
        return info.project_sha256

    @action
    def inspect_pack(self, path: str) -> str:
        """只读校验工程包（不修改当前文档）。"""
        try:
            info = NhmPack.inspect(path)
        except ValueError as exc:
            self.patch(message=f"工程包校验失败: {exc}")
            return ""
        self.patch(pack_path=info.path, pack_sha=info.project_sha256,
                   pack_size=info.size, message="")
        return info.project_sha256

    @action
    def run_actions(self, actions: list[dict[str, Any]], *, role: str = "operator",
                    confirmed: bool = False,
                    security: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """动作管线执行（写/导航回调由调用方注入时才有副作用）。"""
        if self._pipeline is None:
            return [{"kind": "", "ok": False, "detail": "动作管线未绑定"}]
        results = self._pipeline.run(actions, role=role, confirmed=confirmed,
                                     security=security,
                                     writer=self._effects.get("writer"),
                                     navigator=self._effects.get("navigator"),
                                     popup_handler=self._effects.get("popup_handler"))
        return [r.to_dict() for r in results]

    # ---- P3 受限宏控制台（@action 受控写）-------------------------------
    @action
    def set_macro_source(self, text: str) -> int:
        """控制台源文本变更：即时编译校验，不执行、不写文档。"""
        self.patch(macro_source=str(text))
        return self.compile_macro()

    @action
    def compile_macro(self) -> int:
        """编译当前宏源（JSON 语句数组），回填规模与诊断叶子。"""
        if self._macro is None:
            self.patch(macro_ok=False, macro_errors=["受限宏内核未绑定"])
            return 0
        try:
            script = json.loads(self.macro_source)
        except (ValueError, TypeError) as exc:
            self._program = None
            self.patch(macro_ok=False, macro_errors=[f"宏源非合法 JSON: {exc}"],
                       macro_statements=0, macro_expressions=0, macro_depth=0,
                       macro_actions=[], macro_action_count=0,
                       macro_steps=0, macro_branches=0)
            return 0
        try:
            prog = self._macro.compile(script)
        except MacroError as exc:
            self._program = None
            self.patch(macro_ok=False, macro_errors=[str(exc)],
                       macro_statements=0, macro_expressions=0, macro_depth=0,
                       macro_actions=[], macro_action_count=0,
                       macro_steps=0, macro_branches=0)
            return 0
        self._program = prog
        self.patch(macro_ok=True, macro_errors=[],
                   macro_statements=prog.statement_count,
                   macro_expressions=prog.expression_count,
                   macro_depth=prog.max_depth,
                   macro_name=prog.name,
                   macro_diag_text=json.dumps(
                       {"limits": MACRO_LIMITS, "engine": self._macro.diagnostics()},
                       ensure_ascii=False, sort_keys=True))
        return prog.statement_count

    @action
    def run_macro(self, *, role: str = "engineer", confirmed: bool = True,
                  macro_context: dict[str, Any] | None = None,
                  security: dict[str, Any] | None = None) -> int:
        """编译+执行受限宏；派生动作回到 ActionPipeline 统一守卫。"""
        if self._pipeline is None or self._macro is None:
            self.patch(macro_ok=False, macro_errors=["动作管线/宏内核未绑定"])
            return 0
        if not self.compile_macro() or self._program is None:
            self.patch(message="受限宏编译未通过，未执行")
            return 0
        ctx = macro_context if macro_context is not None else self._default_context()
        run = self._macro.run(self._program, ctx)
        if not run.ok:
            self.patch(macro_ok=False, macro_errors=list(run.errors),
                       macro_steps=run.steps, macro_branches=run.branches,
                       message="受限宏执行阻断: " + "; ".join(run.errors))
            return 0
        results = self._pipeline.run(
            run.actions, role=role, confirmed=confirmed,
            security=security or {}, macro_context=ctx,
            writer=self._effects.get("writer"),
            navigator=self._effects.get("navigator"),
            popup_handler=self._effects.get("popup_handler"))
        errors = [r.detail for r in results if not r.ok]
        self.patch(macro_actions=[dict(a) for a in run.actions],
                   macro_action_count=len(run.actions),
                   macro_steps=run.steps, macro_branches=run.branches,
                   macro_errors=errors, macro_ok=not errors,
                   message=(f"受限宏执行: {len(run.actions)} 派生动作 · "
                            f"{run.steps} 步 · {run.branches} 分支"))
        return len(run.actions)

    @action
    def run_popup(self, target: str) -> bool:
        """弹窗动作意图：目标必须为 popup 画面，由工程内核判定。"""
        if self._pipeline is None:
            self.patch(message="动作管线未绑定")
            return False
        res = self._pipeline.run([{"kind": "popup", "target": str(target)}],
                                 popup_handler=self._effects.get("popup_handler"))
        r = res[0]
        self.patch(message=r.detail)
        return r.ok

    # ---- QML 信号桥接（F-03 绕行）--------------------------------------
    def attach_panel(self, item: Any) -> int:
        pairs = [
            (item.problemQueryChanged, self.set_query),
            (item.problemRefreshRequested, self.refresh),
            (item.typePreviewRequested, self._on_type_preview),
            (item.masterSyncRequested, self._on_master_sync),
        ]
        for sig, slot in pairs:
            sig.connect(slot)
            self._connections.append((sig, slot))
        return len(pairs)

    def _on_type_preview(self, type_id: str, target: dict[str, Any]) -> None:
        self.preview_type(str(type_id), target)

    def _on_master_sync(self, master_id: str) -> None:
        self.sync_master(str(master_id))

    def attach_macro_console(self, item: Any) -> int:
        """MacroConsole 3 个意图信号 → @action（与 attach_panel 共用退场列表）。"""
        pairs = [
            (item.macroSourceChanged, self.set_macro_source),
            (item.macroRunRequested, self._on_macro_run),
            (item.popupRequested, self._on_popup),
        ]
        for sig, slot in pairs:
            sig.connect(slot)
            self._connections.append((sig, slot))
        return len(pairs)

    def _on_macro_run(self) -> None:
        self.run_macro()

    def _on_popup(self, target: str) -> None:
        self.run_popup(str(target))

    def detach_panel(self) -> None:
        for sig, slot in self._connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._connections = []

    def diagnostics(self) -> dict[str, Any]:
        return {**super().diagnostics(),
                "validator": self._validator.summary() if self._validator else None,
                "masters": self._masters.diagnostics() if self._masters else None,
                "alarms": self._alarms.diagnostics() if self._alarms else None,
                "pipeline": self._pipeline.diagnostics() if self._pipeline else None,
                "macro": macro_diag(),
                "attached": len(self._connections)}
