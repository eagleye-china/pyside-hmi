# src/pyside_hmi/symbols/registry.py
"""图元注册中心：类型注册、依赖拓扑、版本兼容、Type→Instance 同步。

纯 Python、零 Qt 依赖，便于独立单测；设计器 UI 只读取本模块给出的差异报告，
不自行实现类型同步规则。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .manifest import (
    INSTANCE_MODES,
    SymbolInstance,
    SymbolManifest,
    SymbolManifestError,
    validate_manifest_dict,
)

_DEP_RE = re.compile(r"^([a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+)(?:@\^(\d+)\.(\d+)\.(\d+)|@(\d+)\.(\d+)\.(\d+))?$")


class SymbolRegistryError(ValueError):
    """注册中心操作失败（重复注册、未知类型、循环依赖、版本不兼容）。"""


@dataclass
class SyncReport:
    """单个实例的类型跟随结果。"""
    instanceId: str
    typeId: str
    fromVersion: str
    toVersion: str
    changed: bool
    addedProperties: list[str] = field(default_factory=list)
    removedProperties: list[str] = field(default_factory=list)
    changedProperties: list[str] = field(default_factory=list)
    detaching: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "instanceId": self.instanceId, "typeId": self.typeId,
            "fromVersion": self.fromVersion, "toVersion": self.toVersion,
            "changed": self.changed,
            "addedProperties": self.addedProperties,
            "removedProperties": self.removedProperties,
            "changedProperties": self.changedProperties,
            "detaching": self.detaching,
        }


def parse_dependency(spec: str) -> tuple[str, tuple[int, int, int] | None, bool]:
    """解析 ``id`` / ``id@x.y.z`` / ``id@^x.y.z`` → (id, version, caret)。"""
    m = _DEP_RE.match(spec)
    if not m:
        raise SymbolRegistryError(f"dependency 格式非法: {spec!r}")
    tid = m.group(1)
    if m.group(3) is not None:
        return tid, (int(m.group(3)), int(m.group(4)), int(m.group(5))), True
    if m.group(6) is not None:
        return tid, (int(m.group(6)), int(m.group(7)), int(m.group(8))), False
    return tid, None, False


def _ver_tuple(version: str) -> tuple[int, int, int]:
    return tuple(int(x) for x in version.split("."))  # type: ignore[return-value]


def is_version_compatible(spec: str, actual_version: str) -> bool:
    """``^x.y.z`` 仅允许同主版本的向后兼容升级；无约束视为兼容。"""
    _, required, caret = parse_dependency(spec)
    if required is None:
        return True
    actual = _ver_tuple(actual_version)
    if caret:
        return actual[0] == required[0] and actual >= required
    return actual == required


class SymbolRegistry:
    """内置与项目级图元类型的统一注册与同步入口。"""

    def __init__(self) -> None:
        self._types: dict[str, SymbolManifest] = {}

    def register(self, manifest: SymbolManifest, *, replace: bool = False) -> None:
        if manifest.id in self._types and not replace:
            raise SymbolRegistryError(f"重复注册图元类型: {manifest.id}")
        self._types[manifest.id] = manifest

    def register_dict(self, data: dict[str, Any], *, replace: bool = False) -> SymbolManifest:
        errors = validate_manifest_dict(data)
        if errors:
            raise SymbolManifestError("; ".join(errors))
        manifest = SymbolManifest.from_dict(data)
        self.register(manifest, replace=replace)
        return manifest

    def load_directory(self, directory: str | Path, *, replace: bool = False) -> int:
        """加载目录下所有 ``*.symbol.json``，返回成功加载数量。"""
        root = Path(directory)
        if not root.is_dir():
            raise SymbolRegistryError(f"图元清单目录不存在: {root}")
        count = 0
        for path in sorted(root.rglob("*.symbol.json")):
            raw = Path(path).read_text(encoding="utf-8")
            import json
            data = json.loads(raw)
            errors = validate_manifest_dict(data)
            if errors:
                raise SymbolManifestError(f"{path.name}: " + "; ".join(errors))
            manifest = SymbolManifest.from_dict(data)
            object.__setattr__(manifest, "_source_path", path)
            self.register(manifest, replace=replace)
            count += 1
        return count

    def load_builtin(self) -> int:
        return self.load_directory(Path(__file__).parent / "manifests")

    def get(self, type_id: str) -> SymbolManifest:
        try:
            return self._types[type_id]
        except KeyError as exc:
            raise SymbolRegistryError(f"未知图元类型: {type_id}") from exc

    def has(self, type_id: str) -> bool:
        return type_id in self._types

    def all(self) -> list[SymbolManifest]:
        return [self._types[k] for k in sorted(self._types)]

    def by_kind(self, kind: str) -> list[SymbolManifest]:
        return [m for m in self.all() if m.kind == kind]

    def by_category(self, category: str) -> list[SymbolManifest]:
        return [m for m in self.all() if m.category == category]

    def categories(self) -> list[str]:
        return sorted({m.category for m in self._types.values()})

    def resolve_dependencies(self, type_id: str) -> list[SymbolManifest]:
        """返回按依赖优先排序的清单列表（含自身），检测循环与版本冲突。"""
        root = self.get(type_id)
        ordered: list[SymbolManifest] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(manifest: SymbolManifest) -> None:
            if manifest.id in visited:
                return
            if manifest.id in visiting:
                raise SymbolRegistryError(f"图元依赖循环: {manifest.id}")
            visiting.add(manifest.id)
            for dep in manifest.dependencies:
                dep_id, _, _ = parse_dependency(dep)
                if not self.has(dep_id):
                    raise SymbolRegistryError(f"{manifest.id} 依赖缺失: {dep_id}")
                dep_manifest = self.get(dep_id)
                if not is_version_compatible(dep, dep_manifest.version):
                    raise SymbolRegistryError(
                        f"{manifest.id} 依赖版本不兼容: {dep} (实际 {dep_manifest.version})"
                    )
                visit(dep_manifest)
            visiting.remove(manifest.id)
            visited.add(manifest.id)
            ordered.append(manifest)

        visit(root)
        return ordered

    def validate_all_dependencies(self) -> list[str]:
        """校验全库依赖拓扑；返回错误列表。"""
        errors: list[str] = []
        for manifest in self.all():
            try:
                self.resolve_dependencies(manifest.id)
            except SymbolRegistryError as exc:
                errors.append(str(exc))
        return errors

    def make_instance(
        self,
        type_id: str,
        instance_id: str,
        *,
        x: float = 0,
        y: float = 0,
        w: float | None = None,
        h: float | None = None,
        z: int = 0,
        overrides: dict[str, Any] | None = None,
        mode: str = "follow",
    ) -> SymbolInstance:
        manifest = self.get(type_id)
        if mode not in INSTANCE_MODES:
            raise SymbolRegistryError(f"symbolMode 非法: {mode!r}")
        inst = SymbolInstance(
            instanceId=instance_id,
            typeId=type_id,
            typeVersion=manifest.version,
            symbolMode=mode,
            overrides=dict(overrides or {}),
            knownProperties=tuple(sorted(manifest.properties)),
            x=float(x), y=float(y),
            w=float(w if w is not None else manifest.defaultSize["w"]),
            h=float(h if h is not None else manifest.defaultSize["h"]),
            z=z,
        )
        errs = self.validate_instance(inst)
        if errs:
            raise SymbolManifestError("; ".join(errs))
        return inst

    def validate_instance(self, inst: SymbolInstance) -> list[str]:
        errs: list[str] = []
        if not self.has(inst.typeId):
            return [f"未知图元类型: {inst.typeId}"]
        manifest = self.get(inst.typeId)
        if inst.symbolMode not in INSTANCE_MODES:
            errs.append(f"symbolMode 非法: {inst.symbolMode!r}")
        if inst.w <= 0 or inst.h <= 0:
            errs.append("实例宽高必须为正数")
        for key in inst.overrides:
            if key not in manifest.properties:
                errs.append(f"覆盖属性不存在于类型 {manifest.id}: {key}")
        return errs

    def resolved_properties(self, inst: SymbolInstance) -> dict[str, Any]:
        """求实例的最终属性集合（类型默认值 + 覆盖集）。"""
        manifest = self.get(inst.typeId)
        return {**manifest.defaults(), **inst.overrides}

    def diff_instance(self, inst: SymbolInstance) -> tuple[list[str], list[str], list[str]]:
        """比较实例已知属性集/覆盖集与当前类型定义，返回 (新增, 移除, 默认值变更) 属性名。"""
        manifest = self.get(inst.typeId)
        defaults = manifest.defaults()
        known = set(inst.knownProperties) if inst.knownProperties else set(defaults)
        added = sorted(k for k in defaults if k not in known)
        removed = sorted(k for k in known if k not in defaults)
        removed = sorted(set(removed) | {k for k in inst.overrides if k not in defaults})
        changed = sorted(k for k in defaults if k in known and k in inst.overrides
                         and inst.overrides[k] != defaults[k])
        return added, removed, changed

    def sync_instance(self, inst: SymbolInstance) -> SyncReport:
        """将 follow 模式实例跟随到当前库类型版本；detach 模式返回无变更报告。"""
        manifest = self.get(inst.typeId)
        old = inst.typeVersion
        if inst.symbolMode == "detach" or old == manifest.version:
            return SyncReport(inst.instanceId, inst.typeId, old, manifest.version, changed=False)
        defaults = manifest.defaults()
        added, removed, changed = self.diff_instance(inst)
        inst.overrides = {k: v for k, v in inst.overrides.items() if k in defaults}
        inst.knownProperties = tuple(sorted(defaults))
        inst.typeVersion = manifest.version
        return SyncReport(
            instanceId=inst.instanceId, typeId=inst.typeId,
            fromVersion=old, toVersion=manifest.version, changed=True,
            addedProperties=added,
            removedProperties=removed,
            changedProperties=changed,
        )

    def detach_instance(self, inst: SymbolInstance) -> SyncReport:
        """将实例转为独立副本：物化当前类型默认值到覆盖集并停止跟随。"""
        manifest = self.get(inst.typeId)
        before = {**manifest.defaults(), **inst.overrides}
        inst.overrides = before
        inst.knownProperties = tuple(sorted(before))
        inst.symbolMode = "detach"
        inst.typeVersion = manifest.version
        return SyncReport(inst.instanceId, inst.typeId, inst.typeVersion, manifest.version,
                          changed=True, detaching=True)

    def sync_all(self, instances: Iterable[SymbolInstance]) -> list[SyncReport]:
        return [self.sync_instance(i) for i in instances]

    def api_snapshot(self, api_version: str = "1.0.0") -> dict[str, Any]:
        """生成独立 API 冻结面快照（确定性排序）。"""
        import hashlib
        import json

        types = {m.id: {
            "kind": m.kind,
            "category": m.category,
            "version": m.version,
            "qmlComponent": m.qmlComponent,
            "properties": sorted(m.properties),
            "ports": [p.id for p in m.ports],
            "stateSlots": list(m.stateSlots),
            "dependencies": list(m.dependencies),
        } for m in self.all()}
        payload = {"schema": "hmi-api", "apiVersion": api_version, "types": types}
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        return payload
