# src/pyside_hmi/core/communication.py
"""§8 P4 通信与安全首切片 · L2 纯 Python 零 Qt 内核（2026-12-31）。

与 §8 P3 受限宏切片**并行推进**的 P4 groundwork，按 §9.3「避免半成品入库」
只交付可独立单测的 L2 内核，不实现真实协议栈、不出 QML、不宣称 P4 收官：

* :class:`ConnectionAdapter` —— 连接状态机（offline / connecting / online /
  degraded / failed）与**断线降级**：非在线状态流入的数据强制降低质量码，
  兑现方案「断线灰显 + 数据无效」语义；
* :class:`AddressRegistry` —— ``(connection, address) -> variable`` 映射与
  地址冲突检测，与 ``ProjectDocument.validate()`` 的 ``ADDRESS_CONFLICT``
  口径一致（后者是文档层，本类是适配器侧运行态）；
* :class:`WriteGuard` / :class:`AuditEntry` —— RBAC 写授权 + 二次确认 +
  **审计与业务同事务**：一次 ``authorize()`` 调用同时完成判定与审计落条，
  调用方仅在 ``entry.ok`` 时执行写回调，未授权写必然留下审计记录。

常量与领域类型复用 ``document.py`` 单一事实源（``CONNECTION_KINDS`` /
``QUALITY_CODES`` / ``SECURITY_ROLES`` / ``ROLE_ORDER`` / ``Connection`` /
``TagVariable``），不复制领域算法；不改 L1 源码、不改冻结面。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .document import (
    CONNECTION_KINDS, QUALITY_CODES, ROLE_ORDER, SECURITY_ROLES,
    Connection, ProjectDocument, TagVariable,
)

__all__ = [
    "CommunicationError", "CONNECTION_STATES", "QualitySample",
    "ConnectionAdapter", "AddressConflict", "AddressRegistry",
    "AuditEntry", "WriteGuard",
]

CONNECTION_STATES = ("offline", "connecting", "online", "degraded", "failed")


class CommunicationError(ValueError):
    """P4 通信内核契约错误。"""


@dataclass(frozen=True)
class QualitySample:
    """一次数据刷新后带质量码的变量采样（运行态，不进入文档序列化）。"""

    variable: str
    value: Any
    quality: str = "good"

    def __post_init__(self) -> None:
        if self.quality not in QUALITY_CODES:
            raise CommunicationError(f"质量码非法: {self.quality}")

    @property
    def valid(self) -> bool:
        return self.quality == "good"

    def to_dict(self) -> dict[str, Any]:
        return {"variable": self.variable, "value": self.value,
                "quality": self.quality, "valid": self.valid}


class ConnectionAdapter:
    """连接状态机 + 断线降级的质量码传播。"""

    def __init__(self, connection: Connection | str, kind: str = "simulator") -> None:
        if isinstance(connection, Connection):
            self._conn = connection
        else:
            if kind not in CONNECTION_KINDS:
                raise CommunicationError(f"连接类型非法: {kind}")
            self._conn = Connection(str(connection), kind)
        self._state = "offline"
        self._transitions: list[str] = [self._state]
        self._last_samples: list[QualitySample] = []

    @property
    def connection_id(self) -> str:
        return self._conn.id

    @property
    def kind(self) -> str:
        return self._conn.kind

    @property
    def state(self) -> str:
        return self._state

    @property
    def online(self) -> bool:
        return self._state == "online"

    def set_state(self, state: str) -> str:
        if state not in CONNECTION_STATES:
            raise CommunicationError(f"连接状态非法: {state}")
        self._state = state
        self._transitions.append(state)
        return state

    def mark_online(self) -> str:
        return self.set_state("online")

    def mark_offline(self) -> str:
        return self.set_state("offline")

    def mark_degraded(self) -> str:
        return self.set_state("degraded")

    def mark_failed(self) -> str:
        return self.set_state("failed")

    def tick(self, values: dict[str, Any], *,
             qualities: dict[str, str] | None = None) -> list[QualitySample]:
        """按连接状态传播质量码；断线/失败强制 bad，降级强制 uncertain。"""
        q = qualities or {}
        out: list[QualitySample] = []
        for name, value in values.items():
            incoming = q.get(name, "good")
            if incoming not in QUALITY_CODES:
                raise CommunicationError(f"质量码非法: {incoming}")
            if self._state in ("offline", "connecting", "failed"):
                effective = "bad"
            elif self._state == "degraded":
                effective = "uncertain" if incoming == "good" else incoming
            else:
                effective = incoming
            out.append(QualitySample(name, value, effective))
        self._last_samples = out
        return out

    @property
    def invalid_count(self) -> int:
        return sum(1 for s in self._last_samples if not s.valid)

    def diagnostics(self) -> dict[str, Any]:
        return {"id": self._conn.id, "kind": self._conn.kind,
                "pollHz": self._conn.pollHz, "state": self._state,
                "transitions": list(self._transitions),
                "samples": len(self._last_samples),
                "invalid": self.invalid_count}


@dataclass(frozen=True)
class AddressConflict:
    connection: str
    address: str
    variables: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"connection": self.connection, "address": self.address,
                "variables": list(self.variables)}


class AddressRegistry:
    """适配器侧地址映射与冲突检测（不写文档）。"""

    def __init__(self, source: ProjectDocument | Iterable[TagVariable] | None = None) -> None:
        self._owners: dict[tuple[str, str], list[str]] = {}
        if source is not None:
            self.bind(source)

    def bind(self, source: ProjectDocument | Iterable[TagVariable]) -> int:
        variables = source.variables if isinstance(source, ProjectDocument) else source
        self._owners = {}
        for v in variables:
            if not v.address:
                continue
            self._owners.setdefault((v.connection, v.address), []).append(v.id)
        return len(self._owners)

    def owner(self, connection: str, address: str) -> str | None:
        ids = self._owners.get((connection, address), [])
        return ids[0] if len(ids) == 1 else None

    def conflicts(self) -> list[AddressConflict]:
        return sorted((AddressConflict(c, a, tuple(sorted(ids)))
                       for (c, a), ids in self._owners.items() if len(ids) > 1),
                      key=lambda x: (x.connection, x.address))

    def diagnostics(self) -> dict[str, Any]:
        return {"addresses": len(self._owners),
                "conflicts": [c.to_dict() for c in self.conflicts()]}


@dataclass(frozen=True)
class AuditEntry:
    """写操作审计条目：授权判定与业务在同一次调用内完成。"""

    sequence: int
    role: str
    target: str
    value: Any
    required_role: str
    confirmed: bool
    ok: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.sequence, "role": self.role, "target": self.target,
                "value": self.value, "requiredRole": self.required_role,
                "confirmed": self.confirmed, "ok": self.ok, "reason": self.reason}


class WriteGuard:
    """RBAC 写授权 + 二次确认 + 审计同事务；角色等级复用 ROLE_ORDER。"""

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []
        self._seq = 0

    def authorize(self, *, role: str, target: str, value: Any = None,
                  required_role: str = "operator", confirm: bool = False,
                  confirmed: bool = False) -> AuditEntry:
        """一次调用完成「判定 + 落审计」，调用方仅在 ``ok`` 时执行写回调。"""
        self._seq += 1
        ok, reason = True, "授权通过"
        if role not in SECURITY_ROLES or required_role not in SECURITY_ROLES:
            ok, reason = False, f"角色或权限等级非法: {role}/{required_role}"
        elif ROLE_ORDER.index(role) < ROLE_ORDER.index(required_role):
            ok, reason = False, f"角色 {role} 无权写（需 {required_role}）"
        elif confirm and not confirmed:
            ok, reason = False, "写操作需二次确认"
        entry = AuditEntry(self._seq, role, target, value, required_role,
                           bool(confirmed), ok, reason)
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> list[AuditEntry]:
        return list(self._entries)

    def to_dict_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self._entries]

    def diagnostics(self) -> dict[str, Any]:
        return {"total": len(self._entries),
                "granted": sum(1 for e in self._entries if e.ok),
                "denied": sum(1 for e in self._entries if not e.ok),
                "roles": list(ROLE_ORDER), "last": self._entries[-1].to_dict()
                if self._entries else None}
