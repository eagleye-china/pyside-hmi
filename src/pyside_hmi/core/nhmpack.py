# src/pyside_hmi/core/nhmpack.py
"""P3 博途级工程 · ``.nhmpack`` 打包/解包（纯 Python 零 Qt，2026-12-31）。

对齐方案 §2 / §6.3 / §9.4：
* 开放格式：zip + ``manifest.json``（format/schemaVersion/条目 SHA-256）+ ``project.hmi.json``；
* Git 友好：``.hmi.json`` 单文件可 diff，``.nhmpack`` 可审查、可迁移；
* 工业安全边界：解包做 **ZIP 路径穿越**、条目数/单文件大小/整包大小上限、
  SHA-256 逐条目复核、format 与 schemaVersion 校验，禁止任意路径写盘；
* ``unpack`` 返回 ``ProjectDocument``，不改 L1 源码、不复制 ``document.py`` 序列化。
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .document import DOCUMENT_SCHEMA_VERSION, ProjectDocument

__all__ = ["NhmPackError", "PackInfo", "NhmPack",
           "NHMPACK_FORMAT", "NHMPACK_FORMAT_VERSION", "NHMPACK_PROJECT",
           "NHMPACK_MANIFEST", "MAX_ENTRIES", "MAX_ENTRY_BYTES", "MAX_PACK_BYTES"]

NHMPACK_FORMAT = "nhmpack"
NHMPACK_FORMAT_VERSION = "1.0.0"
NHMPACK_PROJECT = "project.hmi.json"
NHMPACK_MANIFEST = "manifest.json"
MAX_ENTRIES = 256
MAX_ENTRY_BYTES = 16 * 1024 * 1024       # 单条目 16 MiB
MAX_PACK_BYTES = 64 * 1024 * 1024        # 整包 64 MiB


class NhmPackError(ValueError):
    """.nhmpack 契约/安全校验错误。"""


@dataclass
class PackInfo:
    path: str
    entries: dict[str, str] = field(default_factory=dict)   # name -> sha256
    count: int = 0
    project_sha256: str = ""
    size: int = 0
    schema_version: str = DOCUMENT_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "entries": dict(self.entries),
                "count": self.count, "projectSha256": self.project_sha256,
                "size": self.size, "schemaVersion": self.schema_version}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(name: str) -> bool:
    """拒绝路径穿越、绝对路径、盘符、反斜杠与控制字符。"""
    if not name or name.endswith("/"):
        return False
    if "\x00" in name or "\\" in name or ":" in name:
        return False
    if name.startswith("/") or name.startswith("~"):
        return False
    parts = name.split("/")
    return all(p not in ("", ".", "..") for p in parts)


class NhmPack:
    """``.nhmpack`` 打包器；所有方法为静态纯函数。"""

    @staticmethod
    def pack(doc: ProjectDocument, path: str | Path) -> PackInfo:
        if not isinstance(doc, ProjectDocument):
            raise NhmPackError("需要 ProjectDocument 实例")
        payload = (json.dumps(doc.to_dict(), ensure_ascii=False, indent=2)
                   + "\n").encode("utf-8")
        entries = {NHMPACK_PROJECT: _sha(payload)}
        manifest = {
            "format": NHMPACK_FORMAT,
            "formatVersion": NHMPACK_FORMAT_VERSION,
            "schemaVersion": DOCUMENT_SCHEMA_VERSION,
            "project": NHMPACK_PROJECT,
            "projectSha256": entries[NHMPACK_PROJECT],
            "entries": entries,
            "count": len(entries),
        }
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2)
                          + "\n").encode("utf-8")
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(NHMPACK_PROJECT, payload)
            zf.writestr(NHMPACK_MANIFEST, manifest_bytes)
        return PackInfo(str(p), dict(entries), len(entries),
                        entries[NHMPACK_PROJECT], p.stat().st_size,
                        DOCUMENT_SCHEMA_VERSION)

    @staticmethod
    def inspect(path: str | Path) -> PackInfo:
        """只读校验并给出包信息；不做文档反序列化。"""
        p = Path(path)
        if not p.is_file():
            raise NhmPackError(f"工程包不存在: {p}")
        size = p.stat().st_size
        if size > MAX_PACK_BYTES:
            raise NhmPackError(f"工程包超过 {MAX_PACK_BYTES} 字节上限: {size}")
        with zipfile.ZipFile(p, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ENTRIES:
                raise NhmPackError(f"条目数超过上限 {MAX_ENTRIES}: {len(infos)}")
            for info in infos:
                if not _safe_name(info.filename):
                    raise NhmPackError(f"非法条目名（路径穿越）: {info.filename!r}")
                if info.file_size > MAX_ENTRY_BYTES:
                    raise NhmPackError(
                        f"条目 {info.filename} 超过 {MAX_ENTRY_BYTES} 字节上限")
            names = {i.filename for i in infos}
            if NHMPACK_MANIFEST not in names or NHMPACK_PROJECT not in names:
                raise NhmPackError("缺少 manifest.json 或 project.hmi.json")
            manifest_raw = zf.read(NHMPACK_MANIFEST)
            project_raw = zf.read(NHMPACK_PROJECT)
        try:
            manifest = json.loads(manifest_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NhmPackError(f"manifest.json 解析失败: {exc}") from exc
        if not isinstance(manifest, dict):
            raise NhmPackError("manifest.json 必须是对象")
        if manifest.get("format") != NHMPACK_FORMAT:
            raise NhmPackError(f"format 非法: {manifest.get('format')!r}")
        if manifest.get("formatVersion") != NHMPACK_FORMAT_VERSION:
            raise NhmPackError(f"formatVersion 不支持: {manifest.get('formatVersion')!r}")
        if manifest.get("schemaVersion") != DOCUMENT_SCHEMA_VERSION:
            raise NhmPackError(
                f"schemaVersion 不支持: {manifest.get('schemaVersion')!r}")
        if manifest.get("project") != NHMPACK_PROJECT:
            raise NhmPackError(f"project 入口非法: {manifest.get('project')!r}")
        declared = manifest.get("entries")
        # manifest.json 自身不列入 entries（避免自引用哈希），比对其余条目
        expected = names - {NHMPACK_MANIFEST}
        if not isinstance(declared, dict) or set(declared) != expected:
            raise NhmPackError("manifest.entries 与实际条目不一致")
        with zipfile.ZipFile(p, "r") as zf:
            for name, digest in declared.items():
                raw = zf.read(name)
                if not isinstance(digest, str) or digest != _sha(raw):
                    raise NhmPackError(f"条目 {name} SHA-256 校验失败")
        if manifest.get("projectSha256") != _sha(project_raw):
            raise NhmPackError("projectSha256 与工程文件不一致")
        return PackInfo(str(p), dict(declared), int(manifest.get("count", len(names))),
                        str(manifest.get("projectSha256", "")), size,
                        str(manifest.get("schemaVersion", "")))

    @staticmethod
    def unpack(path: str | Path) -> tuple[ProjectDocument, PackInfo]:
        """校验并解包为 ``ProjectDocument``；异常时不产生任何落盘文件。"""
        info = NhmPack.inspect(path)
        with zipfile.ZipFile(Path(path), "r") as zf:
            raw = zf.read(NHMPACK_PROJECT)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NhmPackError(f"project.hmi.json 解析失败: {exc}") from exc
        try:
            doc = ProjectDocument.from_dict(data)
        except ValueError as exc:
            raise NhmPackError(f"工程文档契约错误: {exc}") from exc
        return doc, info

    @staticmethod
    def roundtrip_bytes(doc: ProjectDocument) -> io.BytesIO:
        """内存包（供门禁做零落盘的往返一致性验证）。"""
        buf = io.BytesIO()
        payload = (json.dumps(doc.to_dict(), ensure_ascii=False, indent=2)
                   + "\n").encode("utf-8")
        entries = {NHMPACK_PROJECT: _sha(payload)}
        manifest = {
            "format": NHMPACK_FORMAT, "formatVersion": NHMPACK_FORMAT_VERSION,
            "schemaVersion": DOCUMENT_SCHEMA_VERSION, "project": NHMPACK_PROJECT,
            "projectSha256": entries[NHMPACK_PROJECT],
            "entries": entries, "count": len(entries),
        }
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(NHMPACK_PROJECT, payload)
            zf.writestr(NHMPACK_MANIFEST,
                        (json.dumps(manifest, ensure_ascii=False, indent=2)
                         + "\n").encode("utf-8"))
        buf.seek(0)
        return buf
