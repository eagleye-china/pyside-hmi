# src/pyside_hmi/core/engineering.py
"""P3 博途级工程 · L2 纯 Python 零 Qt 内核（2026-12-31）。

在 P1 ``document.py`` 的领域模型（Connection / SymbolTypeRef / TagVariable /
AlarmRule / Screen / ScreenElement / ProjectDocument.validate）之上补齐
**工程语义层**，不重造、不复制领域算法：

* :class:`MasterInheritance` —— 母版继承链解析、继承元素投影、母版变更向下
  **增量**同步报告（基线快照在内存，不进入 ``to_dict()``，保证零漂移）；
* :class:`TypeInstanceDiff` —— 改库类型版本后的实例差异预览与跟随，几何裁剪
  与属性差异均委托 ``SymbolRegistry.diff_instance`` / ``sync_instance``；
  跟随经 :class:`SymbolSyncCommand` 走 ``CommandStack``，可逆、可审计；
* :class:`AlarmEngine` —— 离散/模拟量报警求值，条件求值委托
  ``ExpressionCompiler.evaluate_bool``，质量码 bad/uncertain 本帧不命中；
* :class:`ActionPipeline` —— 动作序列校验与执行（navigate / setTag），
  二次确认与 ``writeRole`` 不可关闭；
* :class:`EngineeringValidator` —— 聚合 ``ProjectDocument.validate()`` 并
  补强工程检查，输出可定位到画面的 :class:`Problem` 列表与问题面板摘要。

所有编辑经 ``CommandStack``；表达式禁 eval/exec；颜色与几何语义沿用 P1 单一
事实源；不改 L1（pyside-nova / pyside-orbit）源码。
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..symbols.manifest import SymbolInstance, SymbolManifest
from ..symbols.registry import SymbolRegistry
from .commands import Command, CommandStack
from .document import (
    ACTION_KINDS as DOC_ACTION_KINDS, MACRO_ACTION_DEPTH_LIMIT, ROLE_ORDER,
    AlarmRule, ProjectDocument, Screen, ScreenElement, ValidationIssue,
)
from .expression import ExpressionCompiler, ExpressionError
from .macro import MACRO_LIMITS, MacroEngine, MacroError, script_of

__all__ = [
    "EngineeringError", "InheritedElement", "MasterSyncReport", "MasterInheritance",
    "InstanceDiff", "SymbolSyncCommand", "TypeInstanceDiff", "AlarmEvent",
    "AlarmEvaluation", "AlarmEngine", "ActionResult", "ActionPipeline",
    "Problem", "EngineeringValidator",
]


class EngineeringError(ValueError):
    """P3 工程内核契约错误。"""


def _require_doc(doc: Any) -> ProjectDocument:
    if not isinstance(doc, ProjectDocument):
        raise EngineeringError("需要 ProjectDocument 实例")
    return doc


# ────────────────────────── 1. 母版继承 ──────────────────────────
@dataclass(frozen=True)
class InheritedElement:
    """母版链上投影到画面的只读元素（带来源与层级）。"""

    source_screen: str
    element: ScreenElement
    depth: int

    def to_dict(self) -> dict[str, Any]:
        return {"sourceScreen": self.source_screen, "depth": self.depth,
                "element": self.element.to_dict()}


@dataclass
class MasterSyncReport:
    """母版变更向下增量同步报告（不改文档，由 L4 / 命令栈决定是否应用）。"""

    master_id: str
    dependents: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed or self.updated)

    def to_dict(self) -> dict[str, Any]:
        return {"masterId": self.master_id, "dependents": list(self.dependents),
                "added": list(self.added), "removed": list(self.removed),
                "updated": list(self.updated), "changed": self.changed}


class MasterInheritance:
    """母版继承链与增量同步；继承元素为只读派生，不写回 ``Screen``。"""

    def __init__(self, doc: ProjectDocument) -> None:
        self._doc = _require_doc(doc)
        self._baselines: dict[str, dict[str, dict[str, Any]]] = {}

    def chain(self, screen_id: str) -> list[str]:
        """从画面沿 ``masterId`` 上溯，返回 [自身, 母版, 祖母版, ...]。"""
        by_id = {s.id: s for s in self._doc.screens}
        if screen_id not in by_id:
            raise EngineeringError(f"画面不存在: {screen_id}")
        out, seen, cur = [], set(), screen_id
        while cur and cur not in seen:
            seen.add(cur)
            out.append(cur)
            screen = by_id.get(cur)
            cur = screen.masterId if screen else None
        return out

    def cycles(self) -> list[list[str]]:
        """返回所有母版继承环（按起点排序，去重）。"""
        found: list[list[str]] = []
        seen_keys: set[frozenset[str]] = set()
        by_id = {s.id: s for s in self._doc.screens}
        for screen in self._doc.screens:
            chain, cur = [], screen.id
            local: set[str] = set()
            while cur:
                if cur in local:
                    key = frozenset(chain[chain.index(cur):])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        found.append(chain[chain.index(cur):] + [cur])
                    break
                local.add(cur)
                chain.append(cur)
                parent = by_id.get(cur)
                cur = parent.masterId if parent else None
        return sorted(found)

    def dependents(self, master_id: str) -> list[str]:
        """所有继承链中包含 ``master_id`` 的画面（不含母版自身）。"""
        return [s.id for s in self._doc.screens
                if s.id != master_id and master_id in self.chain(s.id)]

    def inherited_elements(self, screen_id: str) -> list[InheritedElement]:
        """从最远母版到最近母版投影元素；近母版覆盖远母版同 ID 元素。"""
        chain = self.chain(screen_id)[1:]          # 去掉自身
        by_id = {s.id: s for s in self._doc.screens}
        merged: dict[str, InheritedElement] = {}
        for depth, sid in enumerate(reversed(chain), start=1):
            screen = by_id.get(sid)
            if screen is None:
                continue
            for el in screen.elements:
                merged[el.id] = InheritedElement(sid, copy.deepcopy(el), depth)
        return [merged[k] for k in sorted(merged)]

    def snapshot(self, master_id: str | None = None) -> int:
        """记录母版元素基线，返回记录数；同步报告以此基线做增量判定。"""
        ids = [master_id] if master_id else [s.id for s in self._doc.screens
                                             if s.kind == "master"]
        n = 0
        for mid in ids:
            screen = self._doc.get_screen(mid)
            if screen is None:
                raise EngineeringError(f"母版不存在: {mid}")
            self._baselines[mid] = {e.id: e.to_dict() for e in screen.elements}
            n += len(self._baselines[mid])
        return n

    def sync(self, master_id: str) -> MasterSyncReport:
        """对比 ``master_id`` 当前元素与基线，给出向下增量同步报告。"""
        screen = self._doc.get_screen(master_id)
        if screen is None:
            raise EngineeringError(f"母版不存在: {master_id}")
        current = {e.id: e.to_dict() for e in screen.elements}
        baseline = self._baselines.setdefault(
            master_id, copy.deepcopy(current))
        rep = MasterSyncReport(master_id, self.dependents(master_id))
        rep.added = sorted(k for k in current if k not in baseline)
        rep.removed = sorted(k for k in baseline if k not in current)
        rep.updated = sorted(k for k in current
                             if k in baseline and current[k] != baseline[k])
        self._baselines[master_id] = copy.deepcopy(current)
        return rep

    def diagnostics(self) -> dict[str, Any]:
        return {"screens": len(self._doc.screens), "cycles": self.cycles(),
                "baselines": {k: len(v) for k, v in self._baselines.items()}}


# ────────────────────── 2. Type/Instance 差异与跟随 ──────────────────────
@dataclass(frozen=True)
class InstanceDiff:
    """改库类型版本后单个实例的属性差异预览。"""

    screen_id: str
    element_id: str
    type_id: str
    from_version: str
    to_version: str
    symbol_mode: str
    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[str, ...]

    @property
    def has_diff(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    def to_dict(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "element": self.element_id,
                "typeId": self.type_id, "from": self.from_version,
                "to": self.to_version, "symbolMode": self.symbol_mode,
                "added": list(self.added), "removed": list(self.removed),
                "changed": list(self.changed), "hasDiff": self.has_diff}


@dataclass
class SymbolSyncCommand(Command):
    """把一组实例的 ``SymbolInstance`` 同步到库版本的最小补丁命令（可逆）。"""

    patches: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = field(default_factory=list)
    name: str = "sync_symbol_types"

    def __post_init__(self) -> None:
        if not self.patches:
            raise EngineeringError("SymbolSyncCommand 补丁不能为空")
        self.patches = [(sid, eid, copy.deepcopy(before), copy.deepcopy(after))
                        for sid, eid, before, after in self.patches]

    def _apply(self, doc: ProjectDocument, key: int) -> None:
        for sid, eid, before, after in self.patches:
            el = doc.get_element(sid, eid)
            if el is not None:
                el.apply_symbol_instance(SymbolInstance.from_dict(
                    before if key == 0 else after))

    def apply(self, doc: ProjectDocument) -> None:
        self._apply(doc, 1)

    def revert(self, doc: ProjectDocument) -> None:
        self._apply(doc, 0)

    def detail(self) -> dict[str, Any]:
        return {"count": len(self.patches),
                "instances": [f"{s}/{e}" for s, e, _, _ in self.patches]}


class TypeInstanceDiff:
    """改库类型版本 → 实例差异预览 → 跟随（全委托 ``SymbolRegistry``）。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry) -> None:
        self._doc = _require_doc(doc)
        if not isinstance(registry, SymbolRegistry):
            raise EngineeringError("需要 SymbolRegistry 实例")
        self._registry = registry

    def _target_registry(self, type_id: str, target: SymbolManifest | dict[str, Any]):
        manifest = (target if isinstance(target, SymbolManifest)
                    else SymbolManifest.from_dict(target))
        if manifest.id != type_id:
            raise EngineeringError(
                f"目标清单类型 {manifest.id} 与待升级类型 {type_id} 不一致")
        tmp = SymbolRegistry()
        tmp.register(manifest)
        return tmp, manifest

    def preview(self, type_id: str,
                target: SymbolManifest | dict[str, Any]) -> list[InstanceDiff]:
        """不写文档，预览所有 ``follow`` 实例在新库类型下的属性差异。"""
        tmp, manifest = self._target_registry(type_id, target)
        out: list[InstanceDiff] = []
        for sid, el in self._doc.iter_elements():
            if el.typeId != type_id or el.symbolMode != "follow":
                continue
            inst = el.to_symbol_instance(self._registry)
            added, removed, changed = tmp.diff_instance(inst)
            out.append(InstanceDiff(sid, el.id, type_id, el.typeVersion,
                                    manifest.version, el.symbolMode,
                                    tuple(added), tuple(removed), tuple(changed)))
        return out

    def follow(self, type_id: str, target: SymbolManifest | dict[str, Any],
               stack: CommandStack) -> list[InstanceDiff]:
        """按目标库类型同步全部 ``follow`` 实例，经 CommandStack 可逆执行。"""
        tmp, manifest = self._target_registry(type_id, target)
        if stack.doc is not self._doc:
            raise EngineeringError("CommandStack 绑定的文档与预览文档不一致")
        patches: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
        diffs: list[InstanceDiff] = []
        for sid, el in self._doc.iter_elements():
            if el.typeId != type_id or el.symbolMode != "follow":
                continue
            inst = el.to_symbol_instance(self._registry)
            # before 快照保留元素原始 knownProperties（不传 registry 即不补齐），
            # 保证 undo 后默认态不序列化、to_dict() 与跟随前逐字节一致。
            before = el.to_symbol_instance().to_dict()
            added, removed, changed = tmp.diff_instance(inst)
            tmp.sync_instance(inst)
            after = inst.to_dict()
            diffs.append(InstanceDiff(sid, el.id, type_id, el.typeVersion,
                                      manifest.version, el.symbolMode,
                                      tuple(added), tuple(removed), tuple(changed)))
            if before != after:
                patches.append((sid, el.id, before, after))
        if patches:
            stack.execute(SymbolSyncCommand(patches))
        return diffs


# ────────────────────────── 3. 报警引擎 ──────────────────────────
@dataclass(frozen=True)
class AlarmEvent:
    alarm_id: str
    variable: str
    kind: str
    priority: int
    message: str
    category: str
    ack_required: bool
    value: Any

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.alarm_id, "variable": self.variable, "kind": self.kind,
                "priority": self.priority, "message": self.message,
                "category": self.category, "ackRequired": self.ack_required,
                "value": self.value}


@dataclass
class AlarmEvaluation:
    raised: list[AlarmEvent] = field(default_factory=list)
    active: list[AlarmEvent] = field(default_factory=list)
    cleared: list[str] = field(default_factory=list)
    suppressed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"raised": [e.to_dict() for e in self.raised],
                "active": [e.to_dict() for e in self.active],
                "cleared": list(self.cleared), "suppressed": list(self.suppressed),
                "errors": list(self.errors)}


class AlarmEngine:
    """离散/模拟量报警求值；条件白名单 AST，质量码不合格本帧不命中。"""

    def __init__(self, doc: ProjectDocument,
                 compiler: ExpressionCompiler | None = None) -> None:
        self._doc = _require_doc(doc)
        self._compiler = compiler or ExpressionCompiler()
        self._rules: list[AlarmRule] = []
        self._active: dict[str, AlarmEvent] = {}
        self._errors: list[str] = []
        self.bind(doc)

    def bind(self, doc: ProjectDocument) -> int:
        self._doc = _require_doc(doc)
        self._rules = list(doc.alarms)
        self._active.clear()
        self._errors = []
        for rule in self._rules:
            try:
                self._compiler.compile(rule.condition)
            except ExpressionError as exc:
                self._errors.append(f"alarms[{rule.id}].condition: {exc}")
        return len(self._rules)

    def _quality_ok(self, names: Iterable[str], qualities: dict[str, str] | None) -> bool:
        if not qualities:
            return True
        return all(qualities.get(n, "good") == "good" for n in names)

    def evaluate(self, values: dict[str, Any], *,
                 qualities: dict[str, str] | None = None) -> AlarmEvaluation:
        out = AlarmEvaluation(errors=list(self._errors))
        now: dict[str, AlarmEvent] = {}
        for rule in self._rules:
            try:
                names = self._compiler.referenced_names(rule.condition)
            except ExpressionError:
                out.suppressed.append(rule.id)
                continue
            if not self._quality_ok(names, qualities):
                out.suppressed.append(rule.id)
                continue
            try:
                hit = self._compiler.evaluate_bool(rule.condition, values)
            except ExpressionError:
                out.suppressed.append(rule.id)
                continue
            if not hit:
                continue
            ev = AlarmEvent(rule.id, rule.variable, rule.kind, rule.priority,
                            rule.message or rule.id, rule.category,
                            bool(rule.ackRequired),
                            values.get(rule.variable))
            now[rule.id] = ev
        out.raised = [ev for rid, ev in now.items() if rid not in self._active]
        out.cleared = sorted(rid for rid in self._active if rid not in now)
        out.active = sorted(now.values(), key=lambda e: (-e.priority, e.alarm_id))
        self._active = now
        return out

    @property
    def active_ids(self) -> list[str]:
        return sorted(self._active)

    def diagnostics(self) -> dict[str, Any]:
        return {"rules": len(self._rules), "errors": list(self._errors),
                "active": self.active_ids, "compiled": self._compiler.diagnostics()}


# ────────────────────────── 4. 动作管线 ──────────────────────────
@dataclass
class ActionResult:
    kind: str
    ok: bool
    detail: str
    target: str = ""
    requires_confirm: bool = False
    writes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "ok": self.ok, "detail": self.detail,
                "target": self.target, "requiresConfirm": self.requires_confirm,
                "writes": list(self.writes)}


# P3 受限宏切片：popup / macro 已落地，动作管线覆盖 document.ACTION_KINDS 全集。
# 合法性判定复用 document.ACTION_KINDS，角色等级复用 document.ROLE_ORDER；
# macro 由 core/macro.MacroEngine 的受限 AST 解释器执行，禁任意 eval/exec。
EXECUTABLE_KINDS = ("navigate", "setTag", "popup", "macro")


class ActionPipeline:
    """动作序列校验与执行；写点权限与二次确认不可关闭。"""

    def __init__(self, doc: ProjectDocument, macro_engine: MacroEngine | None = None) -> None:
        self._doc = _require_doc(doc)
        self._macro = macro_engine or MacroEngine()

    def validate(self) -> list[Problem]:
        """动作目标/写变量/弹窗类型/受限宏 AST 校验，问题可定位到元素。"""
        screen_ids = {s.id for s in self._doc.screens}
        screen_kinds = {s.id: s.kind for s in self._doc.screens}
        var_ids = {v.id for v in self._doc.variables}
        problems: list[Problem] = []
        for sid, el in self._doc.iter_elements():
            for event, seq in el.actions.items():
                for idx, act in enumerate(seq):
                    # 与 document._validate_element 的 ap 口径严格一致，使两层
                    # 静态校验的同一问题可被 EngineeringValidator 按元组去重。
                    path = f"screens[{sid}].elements[{el.id}].actions[{event}][{idx}]"
                    kind = str(act.get("kind", ""))
                    if kind not in DOC_ACTION_KINDS:
                        problems.append(Problem(
                            "ACTION_KIND", "error", path,
                            f"动作类型非法: {kind!r}", sid, el.id))
                        continue
                    if kind == "navigate":
                        target = str(act.get("target", ""))
                        if target not in screen_ids:
                            problems.append(Problem(
                                "ACTION_TARGET", "error", path + ".target",
                                f"导航目标画面不存在: {target!r}", sid, el.id))
                    if kind == "popup":
                        target = str(act.get("target", ""))
                        if screen_kinds.get(target) != "popup":
                            problems.append(Problem(
                                "ACTION_POPUP_TARGET", "error", path + ".target",
                                f"弹窗目标不存在或非 popup 画面: {target!r}", sid, el.id))
                    if kind == "setTag":
                        tag = str(act.get("tag", ""))
                        if tag not in var_ids:
                            problems.append(Problem(
                                "ACTION_TAG", "error", path + ".tag",
                                f"写变量不存在: {tag!r}", sid, el.id))
                    if kind == "macro":
                        script = script_of(act)
                        # 形状问题交由 document.validate 的 ACTION_MACRO_SHAPE 报出，
                        # 此处只承担深层 AST 白名单 / 表达式编译 / 预算校验。
                        if not isinstance(script, list) or not script:
                            continue
                        for msg in self._macro.validate(script):
                            problems.append(Problem(
                                "ACTION_MACRO_AST", "error", path + ".script",
                                msg, sid, el.id))
        return problems

    def run(self, actions: list[dict[str, Any]], *, role: str = "operator",
            confirmed: bool = False, security: dict[str, Any] | None = None,
            writer=None, navigator=None, popup_handler=None,
            macro_context: dict[str, Any] | None = None,
            _depth: int = 0) -> list[ActionResult]:
        """执行动作序列；回调为鸭子类型，权限/确认守卫不可关闭。

        ``macro`` 由受限 AST 解释器编译运行，**只产出派生动作**，再递归回到
        本管线统一施加 ``writeRole`` / 二次确认 / 目标存在性守卫，递归深度由
        ``MACRO_ACTION_DEPTH_LIMIT`` 约束，权限不可绕过。
        """
        sec = security or {}
        need_confirm = bool(sec.get("confirm", False))
        required_role = str(sec.get("writeRole", "operator"))
        results: list[ActionResult] = []
        role_ok = (role in ROLE_ORDER and required_role in ROLE_ORDER
                   and ROLE_ORDER.index(role) >= ROLE_ORDER.index(required_role))
        for act in actions:
            kind = str(act.get("kind", ""))
            if kind not in DOC_ACTION_KINDS:
                results.append(ActionResult(kind, False, f"未知动作类型: {kind}"))
                continue
            if need_confirm and not confirmed:
                results.append(ActionResult(
                    kind, False, "动作需二次确认", requires_confirm=True))
                continue
            if kind == "setTag" and not role_ok:
                results.append(ActionResult(
                    kind, False, f"角色 {role} 无权写（需 {required_role}）"))
                continue
            if kind == "macro":
                if _depth >= MACRO_ACTION_DEPTH_LIMIT:
                    results.append(ActionResult(
                        kind, False, f"宏递归深度超出预算 {MACRO_ACTION_DEPTH_LIMIT}"))
                    continue
                try:
                    prog = self._macro.compile(script_of(act))
                    mr = self._macro.run(prog, macro_context or {})
                except (MacroError, ValueError) as exc:
                    results.append(ActionResult(kind, False, f"受限宏编译失败: {exc}"))
                    continue
                if not mr.ok:
                    results.append(ActionResult(
                        kind, False, "受限宏执行失败: " + "; ".join(mr.errors)))
                    continue
                derived = self.run(
                    mr.actions, role=role, confirmed=confirmed, security=security,
                    writer=writer, navigator=navigator, popup_handler=popup_handler,
                    macro_context=macro_context, _depth=_depth + 1)
                results.append(ActionResult(
                    kind, all(r.ok for r in derived),
                    f"受限宏: {len(mr.actions)} 派生动作 · {mr.steps} 步 · "
                    f"{mr.branches} 分支"))
                results.extend(derived)
                continue
            if kind == "navigate":
                target = str(act.get("target", ""))
                if not any(s.id == target for s in self._doc.screens):
                    results.append(ActionResult(kind, False, f"画面不存在: {target}", target))
                    continue
                if navigator is not None:
                    navigator(target)
                results.append(ActionResult(kind, True, "导航已下发", target))
            elif kind == "popup":
                target = str(act.get("target", ""))
                screen = self._doc.get_screen(target)
                if screen is None or screen.kind != "popup":
                    results.append(ActionResult(
                        kind, False, f"弹窗目标不存在或非 popup 画面: {target}", target))
                    continue
                if popup_handler is not None:
                    popup_handler(target)
                results.append(ActionResult(kind, True, "弹窗已下发", target))
            else:  # setTag
                tag, value = str(act.get("tag", "")), act.get("value")
                if not any(v.id == tag for v in self._doc.variables):
                    results.append(ActionResult(kind, False, f"变量不存在: {tag}", tag))
                    continue
                if writer is not None:
                    writer(tag, value)
                results.append(ActionResult(kind, True, "写命令已下发", tag,
                                            writes=[tag]))
        return results

    def diagnostics(self) -> dict[str, Any]:
        return {"problems": len(self.validate()),
                "kinds": sorted(DOC_ACTION_KINDS),
                "executable": list(EXECUTABLE_KINDS), "roles": list(ROLE_ORDER),
                "macro": {"engine": self._macro.diagnostics(),
                          "limits": dict(MACRO_LIMITS),
                          "actionDepth": MACRO_ACTION_DEPTH_LIMIT},
                "kindsCovered": set(EXECUTABLE_KINDS) == DOC_ACTION_KINDS}


# ────────────────────── 5. Validator / 问题面板 ──────────────────────
@dataclass(frozen=True)
class Problem:
    code: str
    severity: str
    path: str
    message: str
    screen_id: str = ""
    element_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "severity": self.severity, "path": self.path,
                "message": self.message, "screen": self.screen_id,
                "element": self.element_id}


_SCREEN_RE = re.compile(r"screens\[([^\]]+)\]")
_ELEMENT_RE = re.compile(r"\.elements\[([^\]]+)\]")


def _locate(path: str) -> tuple[str, str]:
    sm = _SCREEN_RE.search(path)
    em = _ELEMENT_RE.search(path)
    return (sm.group(1) if sm else "", em.group(1) if em else "")


class EngineeringValidator:
    """聚合文档校验 + P3 工程检查，产出可定位到元素的问题列表。"""

    def __init__(self, doc: ProjectDocument,
                 registry: SymbolRegistry | None = None) -> None:
        self._doc = _require_doc(doc)
        self._registry = registry
        self._pipeline = ActionPipeline(doc)
        self._masters = MasterInheritance(doc)

    def check(self) -> list[Problem]:
        out: list[Problem] = []
        for issue in self._doc.validate(self._registry):
            sid, eid = _locate(issue.path)
            out.append(Problem(issue.code, issue.severity, issue.path,
                               issue.message, sid, eid))
        out.extend(self._pipeline.validate())
        for cycle in self._masters.cycles():
            out.append(Problem("MASTER_CYCLE_P3", "error",
                               f"screens[{cycle[0]}].masterId",
                               "母版继承环: " + " -> ".join(cycle), cycle[0]))
        for ref in self._doc.symbolTypes:
            if self._registry is not None and self._registry.has(ref.id):
                manifest = self._registry.get(ref.id)
                if manifest.version != ref.version:
                    out.append(Problem(
                        "TYPE_VERSION_DRIFT", "warning",
                        f"symbolTypes[{ref.id}].version",
                        f"类型表版本 {ref.version} 与库版本 {manifest.version} 不一致",
                    ))
        # 文档层静态校验与工程层编译校验对同一位置可能给出同一条问题（如
        # ACTION_POPUP_TARGET）：按完整元组去重，避免问题面板重复计数；语义
        # 不同的项（shape / op / AST 编译）仍各自保留。
        seen: set[Problem] = set()
        unique: list[Problem] = []
        for p in out:
            if p not in seen:
                seen.add(p)
                unique.append(p)
        return unique

    def errors(self) -> list[Problem]:
        return [p for p in self.check() if p.severity == "error"]

    def summary(self) -> dict[str, Any]:
        problems = self.check()
        by_code: dict[str, int] = {}
        for p in problems:
            by_code[p.code] = by_code.get(p.code, 0) + 1
        return {"total": len(problems),
                "errors": sum(1 for p in problems if p.severity == "error"),
                "warnings": sum(1 for p in problems if p.severity == "warning"),
                "located": sum(1 for p in problems if p.element_id),
                "codes": by_code}
