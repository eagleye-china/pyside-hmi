# src/pyside_hmi/core/shortcuts.py
"""快捷键与命令面板领域内核（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.1「键盘优先」与 §8「P2 快捷键全覆盖」的可证伪落地：

- ``Ctrl+K`` 命令面板覆盖当前已实现的全部菜单/工具条动作；
- ``G`` 网格、``Space``+拖拽平移、``Ctrl+滚轮`` 缩放、``↑↓←→`` 微调、
  ``Tab`` 遍历选中、``Ctrl+D`` 偏移复制、``Ctrl+Z/Y`` 撤销重做、``F5`` 设计/预览；
- 按键解析、序列（chord）冲突检测、命令面板检索、上下文启用条件全部在 L2，
  可被零 Qt 单测覆盖；**分发到 pyside-orbit 视图态 store 的 @action 属于 L4**
  （见 ``runtime/shortcut_store.py``），本模块只产出 ``target`` 字符串，不 import Qt。

设计铁律：与 ``core.library`` / ``core.inspector`` 一致，**catalog 是单一事实源**；
chord 冲突在 ``ShortcutMap`` 构造期硬失败，避免运行期静默抢占；动作能否执行由
``when`` 上下文守卫判定，L4 分发前复核，保证「命令可达」与「命令可用」分离。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .library import normalize_query, pinyin_initials

# ---- 按键组合规范化 -----------------------------------------------------
_MOD_ORDER = ("Alt", "Ctrl", "Meta", "Shift")
_MOD_ALIASES = {
    "alt": "Alt", "option": "Alt",
    "ctrl": "Ctrl", "control": "Ctrl", "ctl": "Ctrl",
    "meta": "Meta", "cmd": "Meta", "command": "Meta", "super": "Meta", "win": "Meta",
    "shift": "Shift",
}
_KEY_ALIASES = {
    "↑": "Up", "↓": "Down", "←": "Left", "→": "Right",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "space": "Space", " ": "Space", "spacebar": "Space",
    "enter": "Enter", "return": "Enter", "ret": "Enter",
    "esc": "Escape", "escape": "Escape",
    "del": "Delete", "delete": "Delete", "backspace": "Backspace",
    "tab": "Tab", "plus": "=", "minus": "-",
    "home": "Home", "end": "End", "pgup": "PageUp", "pgdown": "PageDown",
}
_FKEY_RE = re.compile(r"^f(\d{1,2})$", re.IGNORECASE)
_MODIFIERless_KEYS = frozenset({
    "Up", "Down", "Left", "Right", "Space", "Enter", "Escape", "Delete",
    "Backspace", "Tab", "Home", "End", "PageUp", "PageDown",
})


class ShortcutError(ValueError):
    """快捷键目录或按键序列非法。"""


@dataclass(frozen=True)
class KeyCombo:
    """规范化后的单段按键组合；修饰键固定顺序，主键统一大小写。"""

    modifiers: frozenset[str]
    key: str

    def __str__(self) -> str:
        return "+".join([m for m in _MOD_ORDER if m in self.modifiers] + [self.key])

    def to_dict(self) -> dict[str, Any]:
        return {"modifiers": [m for m in _MOD_ORDER if m in self.modifiers],
                "key": self.key, "label": str(self)}


def _norm_key(token: str) -> str:
    if not token:
        raise ShortcutError("按键组合主键不能为空")
    low = token.lower()
    if low in _KEY_ALIASES:
        return _KEY_ALIASES[low]
    m = _FKEY_RE.match(token)
    if m:
        return f"F{int(m.group(1))}"
    if len(token) == 1 and token.isalpha():
        return token.upper()
    if len(token) == 1 and token in "0123456789=-[]\\;,./`":
        return token
    return token  # 允许 "?" / "F1" 等已规范形式与自定义主键


def parse_chord(text: str) -> KeyCombo:
    """把 ``Ctrl+Shift+Z`` / ``↑`` / ``G`` / ``F5`` 解析为规范化 ``KeyCombo``。"""
    if not isinstance(text, str) or not text.strip():
        raise ShortcutError("按键组合必须是非空字符串")
    # "Ctrl++" 里的 '+' 作主键时归一为 "="；尾部悬空的 "+" 视为非法
    parts = [p.strip() for p in text.strip().replace("++", "+=").split("+")]
    mods: set[str] = set()
    keys: list[str] = []
    for part in parts:
        if not part:
            raise ShortcutError(f"按键组合主键不能为空: {text!r}")
        if part.lower() in _MOD_ALIASES:
            mods.add(_MOD_ALIASES[part.lower()])
        else:
            keys.append(part)
    if len(keys) != 1:
        raise ShortcutError(f"按键组合必须恰有一个主键: {text!r}")
    key = _norm_key(keys[0])
    if key.lower() in _MOD_ALIASES:
        raise ShortcutError(f"修饰键不能作主键: {text!r}")
    if key in _MODIFIERless_KEYS and mods:
        # 方向键 / Space / Tab 等可与修饰键组成 Ctrl+Tab、Shift+Space 等合法组合，
        # 此处不禁止；仅保留只读集合用于 QML 侧提示。
        pass
    return KeyCombo(frozenset(mods), key)


def parse_sequence(text: str) -> tuple[KeyCombo, ...]:
    """解析多段序列（空白分隔，如 ``G G`` / ``Space P``）；单段亦返回长度 1 元组。"""
    if not isinstance(text, str) or not text.strip():
        return ()
    return tuple(parse_chord(tok) for tok in text.split())


def combo_label(text: str) -> str:
    """供 QML/诊断消费的规范化展示串。"""
    return " ".join(str(c) for c in parse_sequence(text))


# ---- 动作目录 -----------------------------------------------------------
WHEN_CONTEXTS = frozenset({
    "always", "has_screen", "has_selection", "multi_selection", "multi3",
    "can_undo", "can_redo", "design_mode", "palette_open",
})


@dataclass(frozen=True)
class StudioAction:
    """命令面板 / 快捷键目录项；``target`` 为 L4 分发光标（``域.动词``）。"""

    id: str
    title: str
    category: str
    target: str
    shortcut: str = ""
    alternates: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    when: str = "always"
    args: tuple[Any, ...] = ()
    gesture: str = ""
    description: str = ""

    @property
    def chords(self) -> tuple[str, ...]:
        return tuple(c for c in (self.shortcut, *self.alternates) if c)

    @property
    def when_label(self) -> str:
        return {
            "always": "", "has_screen": "需打开画面", "has_selection": "需选中图元",
            "multi_selection": "需多选", "multi3": "需选中≥3 个",
            "can_undo": "需可撤销", "can_redo": "需可重做",
            "design_mode": "仅设计态", "palette_open": "命令面板内",
        }.get(self.when, "")

    @property
    def search_text(self) -> str:
        return " ".join(filter(None, (
            self.title.lower(), pinyin_initials(self.title),
            self.id.lower(), self.category.lower(), pinyin_initials(self.category),
            self.shortcut.lower(), " ".join(a.lower() for a in self.alternates),
            " ".join(str(k).lower() for k in self.keywords),
            self.target.lower(), self.description.lower(),
        )))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "title": self.title, "category": self.category,
            "target": self.target, "shortcut": combo_label(self.shortcut) if self.shortcut else "",
            "alternates": [combo_label(c) for c in self.alternates],
            "when": self.when, "whenLabel": self.when_label,
            "gesture": self.gesture, "description": self.description,
            "args": list(self.args),
        }


def _a(id_: str, title: str, category: str, target: str,
       shortcut: str = "", *, alternates: tuple[str, ...] = (),
       keywords: tuple[str, ...] = (), when: str = "always",
       args: tuple[Any, ...] = (), gesture: str = "", description: str = "") -> StudioAction:
    return StudioAction(id_, title, category, target, shortcut, alternates,
                        keywords, when, args, gesture, description)


# 目录覆盖方案 §6.1 界面八菜单与工具条中**当前已实现能力**的动作；
# 变量表 / 连接 / 报警引擎类菜单动作属 P3/P4，未纳入本轮目录（不虚报能力）。
ACTION_CATEGORIES = ("文件", "编辑", "视图", "画面", "图元", "图层", "检查器", "工具")

ACTION_CATALOG: tuple[StudioAction, ...] = (
    # ── 文件 ────────────────────────────────────────────────────────────
    _a("file.save", "保存工程", "文件", "app.save", "Ctrl+S",
       keywords=("保存", "baocun", "save", "project"), when="has_screen",
       description="原子写入当前工程到 .hmi.json"),
    _a("file.new_screen", "新建画面", "文件", "screens.create", "Ctrl+N",
       keywords=("新建画面", "xinjian", "new screen")),
    _a("file.command_palette", "命令面板", "文件", "app.palette", "Ctrl+K",
       keywords=("命令面板", "mingling", "command palette", "cmd")),

    # ── 编辑 ────────────────────────────────────────────────────────────
    _a("edit.undo", "撤销", "编辑", "app.undo", "Ctrl+Z",
       keywords=("撤销", "chexiao", "undo"), when="can_undo"),
    _a("edit.redo", "重做", "编辑", "app.redo", "Ctrl+Y",
       alternates=("Ctrl+Shift+Z",), keywords=("重做", "chongzuo", "redo"), when="can_redo"),
    _a("edit.duplicate", "偏移复制", "编辑", "selection.duplicate", "Ctrl+D",
       keywords=("复制", "fuzhi", "duplicate"), when="has_selection"),
    _a("edit.delete", "删除选中", "编辑", "selection.delete", "Delete",
       alternates=("Backspace",), keywords=("删除", "shanchu", "delete"), when="has_selection"),
    _a("edit.select_all", "全选", "编辑", "selection.select_all", "Ctrl+A",
       keywords=("全选", "quanxuan", "select all"), when="has_screen"),
    _a("edit.cycle_selection", "遍历选中", "编辑", "selection.cycle", "Tab",
       keywords=("遍历", "bianli", "tab", "focus"), when="has_screen"),
    _a("edit.clear_selection", "取消选中", "编辑", "selection.clear", "Escape",
       keywords=("取消选中", "escape", "quxiao"), when="has_selection"),
    _a("edit.nudge_up", "上移微调", "编辑", "selection.nudge", "Up",
       alternates=("↑",), keywords=("上移", "微调", "nudge"), when="has_selection", args=("up",)),
    _a("edit.nudge_down", "下移微调", "编辑", "selection.nudge", "Down",
       alternates=("↓",), keywords=("下移", "微调", "nudge"), when="has_selection", args=("down",)),
    _a("edit.nudge_left", "左移微调", "编辑", "selection.nudge", "Left",
       alternates=("←",), keywords=("左移", "微调", "nudge"), when="has_selection", args=("left",)),
    _a("edit.nudge_right", "右移微调", "编辑", "selection.nudge", "Right",
       alternates=("→",), keywords=("右移", "微调", "nudge"), when="has_selection", args=("right",)),

    # ── 视图 ────────────────────────────────────────────────────────────
    _a("view.toggle_grid", "网格显隐", "视图", "view.grid", "G",
       keywords=("网格", "wangge", "grid")),
    _a("view.toggle_snap", "吸附开关", "视图", "view.snap", "Shift+G",
       keywords=("吸附", "xifu", "snap")),
    _a("view.zoom_in", "放大", "视图", "view.zoom_in", "Ctrl+=",
       alternates=("Ctrl+Plus",), keywords=("放大", "fangda", "zoom in")),
    _a("view.zoom_out", "缩小", "视图", "view.zoom_out", "Ctrl+-",
       alternates=("Ctrl+Minus",), keywords=("缩小", "suoxiao", "zoom out")),
    _a("view.zoom_fit", "适配画布", "视图", "viewport.zoom_to_fit", "Ctrl+0",
       keywords=("适配", "fit", "zoom fit"), when="has_screen"),
    _a("view.reset", "重置视图", "视图", "viewport.reset_view", "Ctrl+Shift+R",
       keywords=("重置", "chongzhi", "reset view"), when="has_screen"),
    _a("view.preview", "设计/预览切换", "视图", "view.mode", "F5",
       keywords=("预览", "yulan", "preview", "设计态")),
    _a("view.zoom_wheel", "Ctrl+滚轮缩放", "视图", "view.zoom_wheel", "",
       keywords=("滚轮", "缩放", "wheel", "zoom"), gesture="Ctrl+Wheel",
       description="指针手势：按住 Ctrl 滚动滚轮，以指针为锚点缩放"),
    _a("view.pan_space", "Space 拖拽平移", "视图", "view.pan_space", "",
       keywords=("空格", "平移", "space", "pan"), gesture="Space+Drag",
       description="指针手势：按住 Space 拖拽画布平移"),

    # ── 画面 ────────────────────────────────────────────────────────────
    _a("screen.duplicate", "复制画面", "画面", "screens.duplicate", "Ctrl+Shift+D",
       keywords=("复制画面", "fuzhi", "duplicate screen"), when="has_screen"),
    _a("screen.close", "关闭画面", "画面", "screens.close", "Ctrl+W",
       keywords=("关闭画面", "guanbi", "close screen"), when="has_screen"),
    _a("screen.rename", "重命名画面", "画面", "screen.rename", "Ctrl+F2",
       keywords=("重命名", "chongmingming", "rename"), when="has_screen"),
    _a("screen.next", "下一画面", "画面", "screens.next", "Ctrl+Tab",
       keywords=("下一画面", "next screen"), when="has_screen"),
    _a("screen.prev", "上一画面", "画面", "screens.prev", "Ctrl+Shift+Tab",
       keywords=("上一画面", "prev screen"), when="has_screen"),
    _a("screen.activate_first", "激活首个画面", "画面", "screens.activate_first", "Ctrl+1",
       keywords=("首画面", "activate first"), when="has_screen"),
    _a("screen.set_popup", "设为弹出画面", "画面", "screen.set_kind", "",
       keywords=("弹出画面", "popup", "kind"), when="has_screen", args=("popup",)),

    # ── 图元 ────────────────────────────────────────────────────────────
    _a("symbol.place_cell", "放置电解槽单元", "图元", "library.place_symbol", "",
       keywords=("电解槽", "dianjiecao", "electrolytic cell", "铝电解"),
       when="has_screen", args=("industry.electrolytic_cell",)),
    _a("symbol.place_gauge", "放置工业仪表", "图元", "library.place_symbol", "",
       keywords=("仪表", "yibiao", "gauge", "电压"), when="has_screen",
       args=("industry.hmi_gauge",)),
    _a("symbol.place_text", "放置文本", "图元", "library.place_symbol", "",
       keywords=("文本", "wenben", "text"), when="has_screen", args=("basic.hmi_text",)),
    _a("symbol.place_tower", "放置塔灯", "图元", "library.place_symbol", "",
       keywords=("塔灯", "tadeng", "tower light"), when="has_screen",
       args=("industry.hmi_tower_light",)),
    _a("symbol.place_button", "放置状态按钮", "图元", "library.place_symbol", "",
       keywords=("按钮", "anniu", "state button"), when="has_screen",
       args=("industry.hmi_state_button",)),
    _a("symbol.clear_filters", "清除图元筛选", "图元", "library.clear_filters", "",
       keywords=("筛选", "shaixuan", "clear filters")),
    _a("symbol.favorites", "图元收藏夹", "图元", "library.show_favorites", "",
       keywords=("收藏", "shoucang", "favorites")),
    _a("symbol.recent", "最近使用图元", "图元", "library.show_recent", "",
       keywords=("最近", "zuijin", "recent")),
    _a("symbol.align_left", "左对齐", "图元", "selection.align", "",
       keywords=("左对齐", "duiqi", "align left"), when="multi_selection", args=("left",)),
    _a("symbol.align_hcenter", "水平居中", "图元", "selection.align", "",
       keywords=("水平居中", "duiqi", "align hcenter"), when="multi_selection", args=("hcenter",)),
    _a("symbol.align_right", "右对齐", "图元", "selection.align", "",
       keywords=("右对齐", "duiqi", "align right"), when="multi_selection", args=("right",)),
    _a("symbol.align_top", "顶对齐", "图元", "selection.align", "",
       keywords=("顶对齐", "duiqi", "align top"), when="multi_selection", args=("top",)),
    _a("symbol.align_vcenter", "垂直居中", "图元", "selection.align", "",
       keywords=("垂直居中", "duiqi", "align vcenter"), when="multi_selection", args=("vcenter",)),
    _a("symbol.align_bottom", "底对齐", "图元", "selection.align", "",
       keywords=("底对齐", "duiqi", "align bottom"), when="multi_selection", args=("bottom",)),
    _a("symbol.distribute_x", "水平等距分布", "图元", "selection.distribute", "",
       keywords=("等距", "fenbu", "distribute"), when="multi3", args=("x",)),
    _a("symbol.distribute_y", "垂直等距分布", "图元", "selection.distribute", "",
       keywords=("等距", "fenbu", "distribute"), when="multi3", args=("y",)),
    _a("symbol.z_front", "置于顶层", "图元", "selection.z_order", "",
       keywords=("顶层", "z", "bring to front"), when="has_selection", args=("front",)),
    _a("symbol.z_back", "置于底层", "图元", "selection.z_order", "",
       keywords=("底层", "z", "send to back"), when="has_selection", args=("back",)),
    _a("symbol.z_forward", "上移一层", "图元", "selection.z_order", "",
       keywords=("上移一层", "z", "forward"), when="has_selection", args=("forward",)),
    _a("symbol.z_backward", "下移一层", "图元", "selection.z_order", "",
       keywords=("下移一层", "z", "backward"), when="has_selection", args=("backward",)),

    # ── 图层 ────────────────────────────────────────────────────────────
    _a("layer.group_kind", "按层级分组", "图层", "layers.set_group_by", "",
       keywords=("层级", "分组", "group by kind"), args=("kind",)),
    _a("layer.group_category", "按分类分组", "图层", "layers.set_group_by", "",
       keywords=("分类", "分组", "group by category"), args=("category",)),
    _a("layer.refresh", "刷新图层树", "图层", "layers.refresh", "F3",
       keywords=("刷新", "shuaxin", "refresh layers")),
    _a("layer.toggle_visible", "显隐选中图层", "图层", "layers.toggle_visible_selected", "V",
       keywords=("显隐", "xianyin", "visibility"), when="has_selection"),
    _a("layer.toggle_locked", "锁定选中图层", "图层", "layers.toggle_locked_selected", "L",
       keywords=("锁定", "suoding", "lock"), when="has_selection"),
    _a("layer.rename", "重命名选中图层", "图层", "layers.rename_selected", "F2",
       keywords=("重命名", "chongmingming", "rename"), when="has_selection"),
    _a("layer.bring_front", "图层置于顶层", "图层", "layers.reorder_selected", "",
       keywords=("置顶", "图层", "front"), when="has_selection", args=("front",)),
    _a("layer.delete", "删除选中图层", "图层", "layers.delete_selected", "",
       keywords=("删除", "shanchu", "delete layer"), when="has_selection"),

    # ── 检查器 ──────────────────────────────────────────────────────────
    _a("inspector.refresh", "刷新属性检查器", "检查器", "inspector.refresh", "F4",
       keywords=("检查器", "属性", "inspector", "refresh")),

    # ── 工具 ────────────────────────────────────────────────────────────
    _a("tools.validate", "一致性检查", "工具", "app.validate", "F7",
       keywords=("一致性检查", "yizhixing", "validate", "诊断"), when="has_screen"),
    _a("tools.diagnostics", "视图态诊断", "工具", "app.diagnostics", "",
       keywords=("诊断", "zhenduan", "diagnostics")),
    _a("tools.shortcut_help", "快捷键速查", "工具", "app.shortcut_help", "F1",
       keywords=("快捷键", "kuaijiejian", "shortcut", "help")),
)

ACTION_BY_ID: dict[str, StudioAction] = {a.id: a for a in ACTION_CATALOG}


# ---- 快捷键映射 ---------------------------------------------------------
class ShortcutMap:
    """``按键序列 → 动作 id`` 单一映射；构造期检测冲突与目录完整性。"""

    def __init__(self, actions: Iterable[StudioAction] = ACTION_CATALOG) -> None:
        self._actions = tuple(actions)
        self._by_sequence: dict[tuple[KeyCombo, ...], str] = {}
        self._by_action: dict[str, list[tuple[KeyCombo, ...]]] = {}
        self._action_by_id: dict[str, StudioAction] = {}
        ids: set[str] = set()
        for action in self._actions:
            if action.id in ids:
                raise ShortcutError(f"动作 id 重复: {action.id}")
            ids.add(action.id)
            self._action_by_id[action.id] = action
            if action.when not in WHEN_CONTEXTS:
                raise ShortcutError(f"{action.id} 的 when 上下文非法: {action.when}")
            if action.category not in ACTION_CATEGORIES:
                raise ShortcutError(f"{action.id} 的分组非法: {action.category}")
            if not action.target or "." not in action.target:
                raise ShortcutError(f"{action.id} 缺少合法 target")
            self._by_action[action.id] = []
            for chord in action.chords:
                seq = parse_sequence(chord)
                if not seq:
                    raise ShortcutError(f"{action.id} 的 chord 为空: {chord!r}")
                if seq in self._by_sequence:
                    other = self._by_sequence[seq]
                    if other == action.id:
                        continue  # 同一动作的别名规范化后重合（如 ↑ 与 Up）
                    raise ShortcutError(
                        f"快捷键冲突: {' '.join(str(c) for c in seq)} "
                        f"同时绑定 {other} 与 {action.id}")
                self._by_sequence[seq] = action.id
                self._by_action[action.id].append(seq)

    @property
    def actions(self) -> tuple[StudioAction, ...]:
        return self._actions

    @property
    def action_by_id(self) -> dict[str, StudioAction]:
        return self._action_by_id

    def resolve(self, sequence: Iterable[KeyCombo]) -> str | None:
        return self._by_sequence.get(tuple(sequence))

    def has_prefix(self, sequence: Iterable[KeyCombo]) -> bool:
        seq = tuple(sequence)
        return any(len(bound) > len(seq) and bound[:len(seq)] == seq
                   for bound in self._by_sequence)

    def sequences(self, action_id: str) -> tuple[tuple[KeyCombo, ...], ...]:
        return tuple(self._by_action.get(action_id, ()))

    def labels(self, action_id: str) -> list[str]:
        return [" ".join(str(c) for c in seq) for seq in self.sequences(action_id)]

    def diagnostics(self) -> dict[str, Any]:
        return {"actions": len(self._actions), "bindings": len(self._by_sequence),
                "categories": len({a.category for a in self._actions}),
                "gestures": len([a for a in self._actions if a.gesture]),
                "when": len({a.when for a in self._actions})}


# ---- 上下文启用条件 -----------------------------------------------------
def is_enabled(action: StudioAction, context: dict[str, Any] | None) -> bool:
    """按 ``when`` 判定动作当前是否可用；context 由 L4 从各 store 实时采集。"""
    ctx = context or {}
    when = action.when
    if when == "always":
        return True
    if when == "has_screen":
        return bool(ctx.get("has_screen"))
    if when == "has_selection":
        return bool(ctx.get("has_selection"))
    if when == "multi_selection":
        return int(ctx.get("selection_count", 0)) >= 2
    if when == "multi3":
        return int(ctx.get("selection_count", 0)) >= 3
    if when == "can_undo":
        return bool(ctx.get("can_undo"))
    if when == "can_redo":
        return bool(ctx.get("can_redo"))
    if when == "design_mode":
        return ctx.get("mode") == "design"
    if when == "palette_open":
        return bool(ctx.get("palette_open"))
    return False


# ---- 命令面板 -----------------------------------------------------------
class CommandPalette:
    """动作目录检索：中文/拼音首字母/英文/分类/target AND 模糊匹配 + 最近使用置顶。"""

    def __init__(self, actions: Iterable[StudioAction] = ACTION_CATALOG) -> None:
        self._actions = tuple(actions)

    @property
    def actions(self) -> tuple[StudioAction, ...]:
        return self._actions

    def search(self, query: str = "", *, recent: Iterable[str] = (),
               context: dict[str, Any] | None = None,
               enabled_only: bool = False) -> list[StudioAction]:
        words = normalize_query(query)
        rank = {rid: n for n, rid in enumerate(dict.fromkeys(recent))}
        hits = [a for a in self._actions
                if all(w in a.search_text for w in words)
                and (not enabled_only or is_enabled(a, context))]
        hits.sort(key=lambda a: (rank.get(a.id, 1 << 30),
                                 ACTION_CATEGORIES.index(a.category), a.id))
        return hits

    def categories(self, query: str = "") -> list[str]:
        return [c for c in ACTION_CATEGORIES
                if any(a.category == c for a in self.search(query))]

    def diagnostics(self) -> dict[str, Any]:
        return {"actions": len(self._actions),
                "indexed": sum(len(a.search_text) for a in self._actions)}


# ---- 序列控制器 ---------------------------------------------------------
@dataclass(frozen=True)
class Resolution:
    """一次按键馈入的解析结果。"""

    action_id: str
    state: str  # matched / disabled / pending / none
    sequence: tuple[KeyCombo, ...]
    message: str = ""

    @property
    def label(self) -> str:
        return " ".join(str(c) for c in self.sequence)

    def to_dict(self) -> dict[str, Any]:
        return {"actionId": self.action_id, "state": self.state,
                "sequence": [c.to_dict() for c in self.sequence],
                "label": self.label, "message": self.message}


class ShortcutController:
    """累积多段 chord、解析匹配/前缀/未命中，并按上下文守卫输出可用状态（零 Qt）。"""

    def __init__(self, shortcut_map: ShortcutMap | None = None,
                 palette: CommandPalette | None = None) -> None:
        self.map = shortcut_map or ShortcutMap()
        self.palette = palette or CommandPalette(self.map.actions)
        self._pending: tuple[KeyCombo, ...] = ()
        self._history: list[Resolution] = []

    @property
    def pending(self) -> tuple[KeyCombo, ...]:
        return self._pending

    @property
    def pending_label(self) -> str:
        return " ".join(str(c) for c in self._pending)

    def reset(self) -> None:
        self._pending = ()

    def _resolve(self, seq: tuple[KeyCombo, ...], *, context: dict[str, Any] | None,
                 state_prefix: str = "") -> Resolution | None:
        action_id = self.map.resolve(seq)
        if action_id is None:
            return None
        action = self.map.action_by_id[action_id]
        enabled = is_enabled(action, context)
        res = Resolution(
            action_id=action_id if enabled else "",
            state="matched" if enabled else "disabled",
            sequence=seq,
            message="" if enabled else f"{action.title} 当前不可用（{action.when_label}）",
        )
        return res

    def feed(self, combo: KeyCombo | str, *,
             context: dict[str, Any] | None = None) -> Resolution:
        """馈入单段按键；多段序列命中前返回 ``pending`` 并保留前缀。"""
        item = parse_chord(combo) if isinstance(combo, str) else combo
        candidate = self._pending + (item,)
        hit = self._resolve(candidate, context=context)
        if hit is not None:
            self._pending = ()
            self._history.append(hit)
            return hit
        if self.map.has_prefix(candidate):
            self._pending = candidate
            res = Resolution("", "pending", candidate, f"等待后续按键（{self.pending_label}）")
            self._history.append(res)
            return res
        # 前缀断裂：尝试以当前按键作为新序列起点，避免吞掉有效单键
        self._pending = ()
        fresh = (item,)
        hit = self._resolve(fresh, context=context)
        if hit is not None:
            self._history.append(hit)
            return hit
        if self.map.has_prefix(fresh):
            self._pending = fresh
            res = Resolution("", "pending", fresh, f"等待后续按键（{self.pending_label}）")
            self._history.append(res)
            return res
        res = Resolution("", "none", fresh, "未绑定快捷键")
        self._history.append(res)
        return res

    def diagnostics(self) -> dict[str, Any]:
        return {**self.map.diagnostics(), "palette": self.palette.diagnostics(),
                "pending": self.pending_label,
                "history": len(self._history),
                "last": self._history[-1].to_dict() if self._history else None}
