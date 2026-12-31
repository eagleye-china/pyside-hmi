# src/pyside_hmi/core/library.py
"""图元库浏览与拖放内核（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.1「可发现性」与 §8 P2「图元库拖拽」落地：
- ``SymbolLibrary`` 由 ``SymbolRegistry`` 单向派生目录视图，支持中文 / 英文 /
  拼音首字母 / 标签 / 分类模糊检索、收藏夹与最近使用；
- ``LibraryDropController`` 把「拖入落点」算成 ``DropPlan``（网格吸附、画布边界
  钳制、ID 去冲突、Z 序、类型版本与已知属性物化），**规划阶段绝不写文档**；
- 松手提交经 ``CommandStack`` + ``AddElementsCommand``，Ctrl+Z/Y 100% 可逆；
- 坐标转换由上层（``ViewportStore``）完成，本模块只接受文档坐标，不依赖 Qt。

拼音检索采用轻量内置首字母表（best-effort）：覆盖内置图元清单用字，
未收录字符原样保留；不引入第三方拼音库，避免污染 L2 依赖面。
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .commands import AddElementsCommand, CommandStack
from .document import (
    MAX_ELEMENTS_PER_SCREEN,
    DocumentError,
    ProjectDocument,
    ScreenElement,
)
from ..symbols.registry import SymbolRegistry, SymbolRegistryError

KIND_LABELS = {"Primitive": "基础", "Industrial": "工业", "Composite": "复合"}
ALL_KINDS = "__all__"
FAVORITES_KIND = "__favorites__"
RECENT_KIND = "__recent__"

# 轻量 CJK 首字母表：覆盖内置 21 图元清单及常见工业词汇用字。
_CJK_INITIALS: dict[str, str] = {}
for _letter, _chars in {
    "a": "按安凹暗",
    "b": "报泵表边本白布部绑不比并背标板",
    "c": "槽常成层程初参测差产场处串垂撤查",
    "d": "单灯多道动度电端大对点定读低叠",
    "f": "阀分复方风非浮辅幅符否峰放",
    "g": "工罐光高观关格更共固广功故干故",
    "h": "化灰黄红环滑行缓回混宏厚横",
    "j": "矩角进警径基级计间简键节结构精局近减甲基解捷检",
    "k": "卡控开块宽可框扩抗快",
    "l": "离量流铝连类蓝亮历率轮零滤冷令",
    "m": "面名明密描模脉门每命",
    "n": "内钮逆能浓拟",
    "p": "屏配偏普判频平漂",
    "q": "球趋器全切区强前清曲驱权缺齐",
    "r": "容热认软让",
    "s": "三色实时势水示设数双事速缩随属闪上深生输删适",
    "t": "塔通图椭台态停提条填透头弹跳",
    "w": "位文外无网温危围未稳误",
    "x": "形线性小心信显限选项系下向新循斜销",
    "y": "仪液圆元预颜阈域压隐硬有优用页样液异验延业一",
    "z": "指直折状组中轴字自值转重整周帧主注占真张置终质诊",
}.items():
    for _ch in _chars:
        _CJK_INITIALS[_ch] = _letter


def pinyin_initials(text: str) -> str:
    """返回汉字首字母串与原文小写串的拼接检索键（best-effort）。"""
    if not isinstance(text, str):
        return ""
    initials = "".join(_CJK_INITIALS.get(ch, "") for ch in text)
    return (initials + " " + text.lower()).strip()


def normalize_query(query: str) -> list[str]:
    """查询串切分为小写词元，供 AND 模糊匹配。"""
    if not isinstance(query, str):
        return []
    return [part for part in re.split(r"\s+", query.strip().lower()) if part]


@dataclass(frozen=True)
class LibraryItem:
    """图元库目录项（由 SymbolManifest 单向投影，不复制同步规则）。"""

    id: str
    displayName: str
    kind: str
    kindLabel: str
    category: str
    version: str
    qmlComponent: str
    defaultSize: dict[str, int]
    thumbnail: str
    maxInstances: int
    bindSlots: tuple[str, ...]
    searchText: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "displayName": self.displayName,
            "kind": self.kind, "kindLabel": self.kindLabel,
            "category": self.category, "version": self.version,
            "qmlComponent": self.qmlComponent,
            "w": self.defaultSize["w"], "h": self.defaultSize["h"],
            "thumbnail": self.thumbnail, "maxInstances": self.maxInstances,
            "bindSlots": list(self.bindSlots),
        }


def _kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, kind)


class SymbolLibrary:
    """图元库目录与检索（只读视图；收藏/最近使用由 store 持有）。"""

    def __init__(self, registry: SymbolRegistry | None = None) -> None:
        self._items: list[LibraryItem] = []
        self._by_id: dict[str, LibraryItem] = {}
        if registry is not None:
            self.load(registry)

    def load(self, registry: SymbolRegistry) -> int:
        items: list[LibraryItem] = []
        for m in registry.all():
            tags = [m.displayName, m.id, m.category, m.kind, _kind_label(m.kind),
                    m.qmlComponent, *m.stateSlots, *m.bindings]
            item = LibraryItem(
                id=m.id, displayName=m.displayName, kind=m.kind,
                kindLabel=_kind_label(m.kind), category=m.category,
                version=m.version, qmlComponent=m.qmlComponent,
                defaultSize=dict(m.defaultSize), thumbnail=m.thumbnail,
                maxInstances=int(m.perf.get("maxInstances", 0) or 0),
                bindSlots=tuple(sorted(m.bindings)),
                searchText=" ".join(filter(None, (
                    m.displayName.lower(), m.id.lower(), m.category.lower(),
                    m.kind.lower(), _kind_label(m.kind).lower(),
                    pinyin_initials(m.displayName), pinyin_initials(m.category),
                    " ".join(str(t).lower() for t in tags),
                ))),
            )
            items.append(item)
        # 基础 → 工业 → 复合，同类按 displayName 后再按 id 稳定排序
        order = {"Primitive": 0, "Industrial": 1, "Composite": 2}
        items.sort(key=lambda i: (order.get(i.kind, 9), i.category, i.displayName, i.id))
        self._items = items
        self._by_id = {i.id: i for i in items}
        return len(items)

    @property
    def items(self) -> tuple[LibraryItem, ...]:
        return tuple(self._items)

    def get(self, type_id: str) -> LibraryItem | None:
        return self._by_id.get(type_id)

    def categories(self) -> list[str]:
        return sorted({i.category for i in self._items})

    def kinds(self) -> list[str]:
        return [k for k in ("Primitive", "Industrial", "Composite")
                if any(i.kind == k for i in self._items)]

    def search(self, query: str = "", *, category: str = "", kind: str = "",
               favorites: Iterable[str] = (), recent: Iterable[str] = ()) -> list[LibraryItem]:
        """中文/拼音首字母/英文/标签 AND 模糊检索 + 分类/层级过滤。

        ``kind`` 可为 ``Primitive/Industrial/Composite``、``__all__``、
        ``__favorites__`` 或 ``__recent__``；收藏/最近使用按给定顺序置顶展示。
        """
        words = normalize_query(query)
        fav, rec = list(dict.fromkeys(favorites)), list(dict.fromkeys(recent))
        pool = self._items
        if kind == FAVORITES_KIND:
            pool = [i for i in pool if i.id in set(fav)]
        elif kind == RECENT_KIND:
            pool = [i for i in pool if i.id in set(rec)]
        elif kind not in ("", ALL_KINDS):
            pool = [i for i in pool if i.kind == kind]
        if category:
            pool = [i for i in pool if i.category == category]
        hits = [i for i in pool if all(w in i.searchText for w in words)]
        if kind in (FAVORITES_KIND, RECENT_KIND):
            rank = fav if kind == FAVORITES_KIND else rec
            pos = {tid: n for n, tid in enumerate(rank)}
            hits.sort(key=lambda i: pos.get(i.id, 1 << 30))
        return hits

    def diagnostics(self) -> dict[str, Any]:
        return {"count": len(self._items), "categories": len(self.categories()),
                "kinds": self.kinds()}


@dataclass(frozen=True)
class DropPlan:
    """拖放规划结果：一份可直接物化的 ScreenElement 草案 + 落点虚影。

    ``valid=False`` 时 ``reason`` 给出不可放置原因，上层据此显示禁止落点，
    且 ``commit`` 会拒绝执行；规划本身不产生任何文档写入。
    """

    screen_id: str
    type_id: str
    element_id: str
    x: float
    y: float
    w: float
    h: float
    z: int
    typeVersion: str
    knownProperties: tuple[str, ...]
    props: dict[str, Any] = field(default_factory=dict)
    bindings: dict[str, str] = field(default_factory=dict)
    valid: bool = True
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """QML 落点虚影消费的扁平结构（不含敏感/冗余字段）。"""
        return {
            "screenId": self.screen_id, "typeId": self.type_id,
            "elementId": self.element_id,
            "x": self.x, "y": self.y, "w": self.w, "h": self.h, "z": self.z,
            "displayName": self.type_id.rsplit(".", 1)[-1],
            "valid": self.valid, "reason": self.reason,
        }

    def to_element(self) -> ScreenElement:
        if not self.valid:
            raise DocumentError(f"无效落点不可物化: {self.reason}")
        return ScreenElement(
            id=self.element_id, typeId=self.type_id, typeVersion=self.typeVersion,
            symbolMode="follow", x=self.x, y=self.y, w=self.w, h=self.h, z=self.z,
            props=copy.deepcopy(self.props), bindings=dict(self.bindings),
            knownProperties=tuple(self.knownProperties),
        )


class LibraryDropController:
    """把图元库拖入动作翻译成可逆命令；几何/ID/Z 序全部在此单一事实源计算。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry,
                 stack: CommandStack | None = None) -> None:
        self.doc = doc
        self.registry = registry
        self.stack = stack or CommandStack(doc)

    @staticmethod
    def _finite(value: Any, name: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(float(value)):
            raise DocumentError(f"{name} 必须为有限数值: {value!r}")
        return float(value)

    def _unique_id(self, screen_id: str, type_id: str) -> str:
        base = type_id.rsplit(".", 1)[-1]
        existing = self.doc._require_screen(screen_id).element_ids()
        n = 1
        while f"{base}_{n}" in existing:
            n += 1
        return f"{base}_{n}"

    def plan(self, screen_id: str, type_id: str, doc_x: float, doc_y: float, *,
            grid_size: float = 0, snap: bool = True,
            center_on_pointer: bool = True) -> DropPlan:
        """规划落点：不修改文档、不递增 revision。"""
        dx, dy = self._finite(doc_x, "doc_x"), self._finite(doc_y, "doc_y")
        try:
            screen = self.doc._require_screen(screen_id)
            manifest = self.registry.get(type_id)
        except (DocumentError, SymbolRegistryError) as exc:
            return DropPlan(screen_id, type_id, "", 0.0, 0.0, 0.0, 0.0, 0,
                            "1.0.0", (), valid=False, reason=str(exc))
        w, h = float(manifest.defaultSize["w"]), float(manifest.defaultSize["h"])
        canvas_w = float(self.doc.manifest.canvasBase.width)
        canvas_h = float(self.doc.manifest.canvasBase.height)
        if len(screen.elements) >= MAX_ELEMENTS_PER_SCREEN:
            return self._invalid(screen_id, type_id, w, h,
                                 f"单屏图元已达预算上限 {MAX_ELEMENTS_PER_SCREEN}")
        max_instances = int(manifest.perf.get("maxInstances", 0) or 0)
        if max_instances > 0:
            used = sum(1 for el in screen.elements if el.typeId == type_id)
            if used >= max_instances:
                return self._invalid(screen_id, type_id, w, h,
                                     f"{manifest.displayName} 实例数已达 {max_instances}")
        if w > canvas_w or h > canvas_h:
            return self._invalid(screen_id, type_id, w, h, "图元尺寸超出画布基准")

        x = dx - w / 2.0 if center_on_pointer else dx
        y = dy - h / 2.0 if center_on_pointer else dy
        if snap and float(grid_size) > 0:
            step = float(grid_size)
            x = round(x / step) * step
            y = round(y / step) * step
        x = min(max(0.0, x), max(0.0, canvas_w - w))
        y = min(max(0.0, y), max(0.0, canvas_h - h))
        z = max((el.z for el in screen.elements), default=-1) + 1
        return DropPlan(
            screen_id=screen_id, type_id=type_id,
            element_id=self._unique_id(screen_id, type_id),
            x=x, y=y, w=w, h=h, z=z,
            typeVersion=manifest.version,
            knownProperties=tuple(sorted(manifest.properties)),
        )

    @staticmethod
    def _invalid(screen_id: str, type_id: str, w: float, h: float,
                 reason: str) -> DropPlan:
        return DropPlan(screen_id, type_id, "", 0.0, 0.0, w, h, 0,
                        "1.0.0", (), valid=False, reason=reason)

    def commit(self, plan: DropPlan) -> tuple[str, AddElementsCommand]:
        """提交规划：一次命令、一次 Undo 即可移除，失败不产生副作用。"""
        if not plan.valid:
            raise DocumentError(f"无效落点不可提交: {plan.reason}")
        cmd = AddElementsCommand(plan.screen_id, [plan.to_element()], self.registry)
        self.stack.execute(cmd)
        return plan.element_id, cmd  # type: ignore[return-type]

    def place(self, screen_id: str, type_id: str, doc_x: float, doc_y: float, *,
              grid_size: float = 0, snap: bool = True,
              center_on_pointer: bool = True) -> tuple[str, AddElementsCommand]:
        plan = self.plan(screen_id, type_id, doc_x, doc_y,
                         grid_size=grid_size, snap=snap,
                         center_on_pointer=center_on_pointer)
        return self.commit(plan)

    def diagnostics(self) -> dict[str, Any]:
        return {**self.stack.diagnostics(), "types": len(self.registry.all())}
