# Dogfooding 反向打磨清单（Nova HMI Studio → pyside-nova / pyside-orbit）

> 原则：**正向复用 + 反向打磨**。pyside-hmi 只 import L1 基座、零修改其源码与 API 冻结面；
> 使用过程中发现的缺陷、缺口与体验问题，以可复现证据登记于此，按上游版本线修复。
> 本清单不执行任何 commit / tag / 发布，也不擅自改写 `nova-api-2.0.0.json` 161 类型冻结面。

## 基线核实（2026-12-31 · `miniconda3/envs/pyside6-env`）

| 上游 | 版本 | 门禁实测 |
|---|---|---|
| `pyside-nova` | 2.0.0 | `check_api_freeze.py --quiet` 161 类型零漂移 / `4e1ffe57aa1352d7`；`check_a11y.py --quiet` 161/161 合规 |
| `pyside-orbit` | 0.5.0 | `NovaStore` 在 PySide6 6.12.1 下触发 Shiboken 写入限制（见 F-01） |
| PySide6 | 6.12.1 | `QtQmlFeatures.auto_properties` 可用；`object.__setattr__` 对 QObject 子类被拒绝 |

---

## F-01 · `pyside-orbit` 0.5.0 × PySide6 6.12.1：`object.__setattr__` 阻塞所有 NovaStore 实例化

- **级别**：P0 阻塞（已局部绕行，上游待修）
- **发现位置**：P1 `ViewportStore` 接入 `pyside-orbit.store.NovaStore` 时
- **复现证据**（最小复现，不依赖 pyside-hmi）：

```python
from PySide6.QtCore import QObject
class A(QObject): pass
object.__setattr__(A(), "_x", 1)
# TypeError: can't apply this __setattr__ to A object
# 对照：QObject.__setattr__(A(), "_x", 1) 正常
```

  `pyside-orbit` 自带 `examples/store/cart/store.py` 在同环境同样报
  `TypeError: can't apply this __setattr__ to CartStore object`。

- **根因**：PySide6 6.12.1 的 Shiboken 禁止对 QObject 子类直接调用 `object.__setattr__`；
  `pyside-orbit` 0.5.0 的 `store/base.py`（27 处）、`store/decorators.py`（5 处）、
  `store/persist.py`（2 处）共 **34 处**依赖该调用来写内部私有字段。
- **影响**：任何 `@store` 类在 6.12.1 上无法构造，`NovaStore` 的受控写、订阅、审计插件链路全部不可用。
- **上游建议修复**：抽一个 `_store_setattr(obj, name, value)`，对 `QObject` 实例委托
  `QObject.__setattr__`，其余委托 `object.__setattr__`；替换 34 处调用，并补一条 PySide6 6.12.1 实跑合同测试。
- **当前绕行（不修改 L1 源码）**：`pyside_hmi/runtime/_orbit_compat.py` 仅在探测到该限制时，
  把 orbit store 三个模块内的 `object` 名字替换为局部 `_SafeObject` 代理；不改写 `builtins.object`，
  上游修复后垫片自动失效。
- **上游验收标准**：`CartStore()` 及 orbit `tests/test_store_core.py` 在 PySide6 6.12.1 全绿，无需外部垫片。

## F-02 · `pyside-nova` 2.0.0：工业安全色令牌的归属边界

- **级别**：P2 设计建议（非缺陷，不阻塞）
- **发现位置**：P0 `HmiSafetyPalette` 单例与 P1 三主题画布视口接入
- **事实**：`NovaTheme` 提供 `positive/negative/warning/info` 品牌语义色与亮/暗主题表面色，
  但未定义工业 HMI 强约束的 `ok / alarm / warning / offline` 恒定安全色；换肤时品牌语义色会随主题变化。
- **当前做法**：pyside-hmi 在 `Nova.HMI.Symbols` 内以独立单例 `HmiSafetyPalette` 承载，
  继承 `NovaTheme` 亮度语义而保证报警色在亮/暗/深空三主题下不漂移；**未侵入 pyside-nova 161 冻结面**。
- **上游建议**：若后续版本扩展领域令牌，可评估纳入安全色集合；若保持通用 UI 库定位，
  则在文档中明确「领域安全色由业务包提供」的边界，避免下游重复试错。
- **验收口径**：任一方案下，pyside-nova 161 冻结面变更必须走显式版本线与重签流程。

## F-03 · `pyside-orbit` 0.5.0：`@action` 受控写入口未暴露为 QML 可调用方法

- **级别**：P2 集成边界（已用信号桥接绕行，不阻塞）
- **发现位置**：P1 `SelectionOverlay.qml` 接入 `@store("hmi:selection")` 时
- **复现证据**（离屏 QML 实跑）：

```text
<Unknown File>:16: TypeError: Property 'pick' of object SelectionStore(...) is not a function
```

  `@computed` / 叶子字段的 QML 单向绑定均正常，但 `@action` 装饰的方法未进入 Qt meta-object 的可调用集合。
- **影响**：QML 层无法直接调用受控写入口；若改用普通 `@Slot` 绕过，会脱离 orbit `on_action` 审计链路，违背「视图态单一写入口」契约。
- **当前做法（不修改 L1 源码）**：QML `SelectionOverlay` 仅声明 6 个指针信号（`pointerPressed/Moved/Released`、`handlePressed/Moved/Released`），由 `SelectionStore.attach_overlay(overlay)` 在 Python 侧连到 `@action` 方法；`detach_overlay()` 可完整退场。实测 `violations_total=0`、审计链完整。
- **上游建议**：`@action` 装饰时同步生成 `Q_INVOKABLE`/`@Slot` 代理，并保持 `on_action` 拦截与计数语义一致，使 QML 可直接消费受控写。
- **上游验收标准**：QML 调用 `store.pick(x, y, false)` 成功且 `on_action` 捕获同名动作，`diagnostics()["violations_total"]` 不增加。

## F-04 · `pyside-orbit` 0.5.0：叶子字段名 `fields` 与 `NovaStore._fields` 私有属性冲突

- **级别**：P2 集成边界（已局部绕行，不阻塞）
- **发现位置**：P2 阶段一 `InspectorStore` 接入 `@store("hmi:inspector")`，声明叶子字段 `field_list`（初版名 `fields`）时
- **复现证据**（独立 `.py` 探针，仅依赖 PySide6 + pyside-orbit，自带 F-01 等价垫片越过 6.12.1 的 `object.__setattr__` 阻塞）：

```python
@store("probe:fields")
class ProbeFields(NovaStore):
    def __init__(self):
        super().__init__()
        self.fields: list = []
# AttributeError: property '_fields' of 'ProbeFields' object has no setter

@store("probe:field_list")
class ProbeFieldList(NovaStore):
    def __init__(self):
        super().__init__()
        self.field_list: list = []
# OK，diagnostics()["fields"] == 1
```

  对照组 `items` 同样正常；仅 `fields` 失败。**注意**：用 stdin/heredoc 内联脚本复现会触发
  `@auto_properties: no source available`，属性根本不生成，导致假阴性；必须使用真实 `.py` 文件。
- **根因**：`QtQmlFeatures.auto_properties` 为叶子字段 `f` 生成 Qt property 并以 `_f` 作私有存储；
  `pyside-orbit` 的 `store/base.py:93` 定义了只读 `@property def _fields(self) -> frozenset[str]`
  （由 `_fields_cache` 支撑）。因此业务 store 只要声明名为 `fields` 的叶子字段，就会在
  `__init__` 初值赋值时撞上只读 property；这是**字段命名保留字**问题，与 F-01 垫片无关。
- **影响**：`fields` 是视图态极自然的字段名（字段列表），任何业务 store 都易踩；
  报错指向 `auto_property_helper` 内部，缺少「字段名与保留字冲突」的可诊断信息。
- **当前做法（不修改 L1 源码）**：`InspectorStore` 叶子改名 `field_list`，
  QML 消费 `hmiInspector.field_list`；`pyside-nova` / `pyside-orbit` 源码零修改。
- **上游建议**：① 把内部只读汇总改名为 `_field_names_set`（或同类不冲突名）；或
  ② 在 `@store` 类校验阶段检测 `_<leaf>` 与类成员冲突并抛出明确的 `FieldViolation`；
  ③ 文档列出叶子字段保留字表。
- **上游验收标准**：`ProbeFields()` 可构造、`diagnostics()["fields"] == 1`、
  `patch(fields=[...])` 与 `subscribe(..., fields=("fields",))` 语义正常。

## F-05 · `pyside-orbit` 0.5.0：叶子字段私有存储名 `_<leaf>` 覆盖同名业务方法

- **级别**：P2 集成边界（已局部绕行，不阻塞）
- **发现位置**：P2 阶段二 `LayerStore` 接入 `@store("hmi:layers")`，同时声明叶子字段 `screen_id` 与内部方法 `_screen_id()` 时
- **复现证据**（独立 `.py` 探针，仅依赖 PySide6 + pyside-orbit，自带 F-01 等价垫片；与 F-04 相同，stdin/heredoc 会触发 `auto_properties: no source available` 假阴性，必须用真实 `.py` 文件）：

```python
@store("probe:method")
class ProbeMethod(NovaStore):
    def __init__(self):
        super().__init__()
        self.screen_id: str = ""
    def _screen_id(self) -> str:
        return "should-be-a-method"
# ProbeMethod FAIL TypeError: 'str' object is not callable

@store("probe:method_ok")
class ProbeMethodOk(NovaStore):
    def __init__(self):
        super().__init__()
        self.screen_id: str = ""
    def _active_screen_id(self) -> str:
        return "ok"
# ProbeMethodOk OK ok fields= 1
```

- **根因**：`QtQmlFeatures.auto_properties` 为叶子字段 `f` 生成 Qt property，并以 `_f` 作实例私有存储。`__init__` 中的 `self.screen_id = ""` 经 setter 写入 `self._screen_id`，**实例属性遮蔽同名类方法**；此后 `self._screen_id()` 得到的是 `str`。与 F-04 同属「`_<leaf>` 命名保留字」家族，但 F-04 撞的是 `NovaStore` 既有只读 property，本条撞的是业务自定义方法，报错更隐蔽（指向调用处而非类定义处）。
- **影响**：视图态 store 极常用 `_<leaf>_id()` / `_<leaf>_count()` 一类内部方法名，稍有重合即在运行期 TypeError；缺少「私有存储名冲突」的可诊断信息。
- **当前做法（不修改 L1 源码）**：`LayerStore` 内部方法改名 `_active_screen_id()`，QML 消费 `hmiLayers.screen_id` 不变；`pyside-nova` / `pyside-orbit` 源码零修改。
- **上游建议**：① 私有存储改用带命名空间的前缀（如 `__store_<leaf>`）；或 ② 在 `@store` 类校验阶段检测 `_<leaf>` 与类成员/方法冲突并抛出明确的 `FieldViolation`；③ 与 F-04 建议合并，输出统一的叶子字段保留字表。
- **上游验收标准**：`ProbeMethod()` 可构造且 `obj._screen_id()` 返回 `"should-be-a-method"`，`diagnostics()["fields"] == 1`，`patch(screen_id=...)` 语义正常。

---

## P1 收官复核（2026-12-31）

- **正向复用**：本轮新增 2 个 `pyside-orbit` `@store`（`hmi:tags` / `hmi:runtime`），沿用 `@action` 受控写、`@computed` 派生与 `patch` 逐键补发；`RuntimeSurface.qml` 复用 `NovaTheme` 令牌 8 处、自研 `Nova.HMI.Symbols` 图元 7 处与 `HmiSafetyPalette.stateColor()`；实测 4 态安全色与 `NovaTheme` 恒定语义色一一对应（fault=negative、warning=warning、offline=outlineStrong、normal=positive）。
- **F-01 / F-03 绕行继续有效**：`_orbit_compat.py` 条件垫片与 QML 信号→`@action` 桥接未产生新违规，两 store `violations_total=0`；上游未修复前不移除绕行。
- **本轮未发现新上游缺陷**：无新增 F 条目；P0 图元库与 `pyside-nova` / `pyside-orbit` 源码均零修改，冻结面零漂移。
- **账实校准留痕（非缺陷）**：接入过程中一度把 `HmiSafetyPalette.stateColor()` 的四态色判为失效，复现环境为内联 shell 脚本的双引号转义导致 QML 字符串字面量被剥成裸标识符；改用独立脚本/heredoc 无干扰复测并做「裸标识符 vs id 限定」对照实验后确认 P0 基线行为正确，**已撤销全部误判改动**，未向清单登记虚假缺陷。表达式语法归一化（`&&`/`||`/`!`）属 HMI 域内契约适配，不计入上游反馈。

---

## P2 阶段一复核（2026-12-31 · 图元库拖拽 + 属性检查器）

- **正向复用**：新增 2 个 `pyside-orbit` `@store`（`hmi:library` / `hmi:inspector`），沿用 `@action` 受控写、`@computed` 派生、`patch` 逐键补发与 `subscribe` 选中联动；`Nova.HMI.Studio` 三个组件复用 `pyside-nova` `NovaTheme` 令牌 24 处、`Nova.Controls` 的 `NovaInput`/`NovaSelect` 4 处、自研 `Nova.HMI.Symbols` 图元 32 处，静态扫描裸控件 / 裸 hex 均为 0。
- **新增上游条目 F-04**：叶子字段 `fields` 与 `NovaStore._fields` 只读 property 冲突；以独立 `.py` 探针（自带 F-01 等价垫片，不依赖 pyside-hmi）复现，`field_list` / `items` 对照组正常。HMI 侧改名绕行，L1 源码零修改。
- **F-01 / F-03 绕行继续有效**：条件垫片与 QML 信号→`@action` 桥接在 2 个新 store 上未产生新违规，`violations_total=0`，`attach/detach` 退场无残影。
- **账实校准留痕（非缺陷）**：F-04 首次复现用 stdin/heredoc 内联脚本，触发 `@auto_properties: no source available` 导致属性根本不生成、出现假阴性；改用真实 `.py` 文件 + 对照实验后坐实根因，未登记虚假结论。
- **冻结面零漂移**：`pyside-nova` 161 / `4e1ffe57aa1352d7`、a11y 161/161、`hmi-api` 21 / `485f322758ad`；P0 图元库与 L1 源码均零修改。

## P2 阶段二复核（2026-12-31 · 图层树 + 多画面标签；用户口语称「P3」）

- **正向复用**：新增 2 个 `pyside-orbit` `@store`（`hmi:layers` / `hmi:screens`），沿用 `@action` 受控写、`@computed` 派生、`patch` 逐键补发与 `subscribe`（前者订阅 `selected_ids` + `active_screen` 双联动，后者订阅 `active_screen` 并编排切屏）；`Nova.HMI.Studio` 新增 2 个组件，复用 `pyside-nova` `NovaTheme` 令牌、`Nova.Controls.NovaInput`/`NovaSelect` 与自研 `Nova.HMI.Symbols` 图元，静态扫描裸控件 / 裸 hex 均为 0。
- **新增上游条目 F-05**：`auto_properties` 以 `_<leaf>` 作私有存储，覆盖同名业务方法；独立 `.py` 探针（自带 F-01 等价垫片，不依赖 pyside-hmi）坐实，`_active_screen_id` 对照组正常。HMI 侧改名绕行，L1 源码零修改。
- **F-01 / F-03 / F-04 绕行继续有效**：条件垫片、QML 信号→`@action` 桥接与 `field_list` 改名在 2 个新 store 上未产生新违规，`violations_total=0`，`attach/detach` 退场无残影。
- **账实校准留痕（非上游缺陷）**：门禁首跑① `ScreenTabBar.qml` 的 `NovaSelect.modelValue` 由 `activeTab().kind` 绑定驱动，切屏/刷新时 `onModelValueChanged` 误上报 `tabKindChanged`，反向污染共享命令栈与快照 → 加「仅与当前画面类型不同才上报意图」守卫后消除（`@action` 数 144→134、revision 41→40）；② 1000 行 QML delegate 全量实例化 2708 ms 与 L2 派生门禁口径不同 → 拆分指标并如实记录，未虚报达标。
- **冻结面零漂移**：`pyside-nova` 161 / `4e1ffe57aa1352d7`、a11y 161/161、`hmi-api` 21 / `485f322758ad`；P0 图元库与 L1 源码均零修改。

## P2 收官复核（2026-12-31 · 快捷键全覆盖 + 端到端验收）

- **正向复用**：新增 1 个 `pyside-orbit` `@store`（`hmi:shortcuts`），沿用 `@action` 受控写、`@computed` 派生、`patch` 逐键补发与 `subscribe`（订阅 `selected_ids` + `active_screen`/`mode`）；与既有 6 个 store 经同一 `CommandStack` 编排，45 个 target 分发器与 62 动作目录一一对应。`Nova.HMI.Studio` 新增 2 个组件，复用 `pyside-nova` `NovaTheme` 令牌、`Nova.Controls.NovaInput` 与自研 `Nova.HMI.Symbols` 图元，静态扫描裸控件 / 裸 hex 均为 0。
- **本轮未发现新上游缺陷**：无新增 F 条目；`pyside-nova` / `pyside-orbit` 源码零修改，冻结面零漂移。F-01（条件垫片）、F-03（QML 信号→`@action` 桥接）、F-04（`field_list` 改名）、F-05（`_active_screen_id` 改名）绕行在新 store 上继续有效，`violations_total=0`。
- **自研内核打磨（非上游）**：`core/library.py` 的轻量 CJK 首字母表补约 20 个动作常用字，使命令面板拼音首字母检索对「撤销 / 命令面板 / 快捷键 / 检查器 / 适配」等词生效（`cx`→`edit.undo`、`mlmb`→`file.command_palette`、`kjj`→`tools.shortcut_help`）；既有图元检索基线不变，单测 121/121 无回归。
- **账实校准留痕（非上游缺陷）**：① QML `signal queryChanged` 与只读属性自动生成的 `queryChanged` 变更信号重名，`qmllint` 未捕获但 QML 引擎报 `Duplicate signal name` → 改名 `paletteQueryChanged`，记录工具链静态检查与引擎行为差异；② 命令面板 Repeater 在结果数收缩、delegate 销毁期仍重算绑定导致越界 `TypeError` → 加完整默认 `entry` 后运行时 ERROR 0；③ `ShortcutStore._after_stack` 在撤销「新建画面」后未回写 `viewport.active_screen`，造成后续 action 以悬空画面 id 调用 → 由 `ScreenTabsStore.refresh()` 解析有效落位并回写；④ 端到端脚本 `align_element` 未先选中目标元素（检查器选中即联动）→ 对齐前经 `SelectionStore.select` 选中，修复后重建画面 5/5 语义一致，未把脚本缺陷虚报为引擎问题。
- **冻结面零漂移**：`pyside-nova` 161 / `4e1ffe57aa1352d7`、a11y 161/161、`hmi-api` 21 / `485f322758ad`；P0 图元库与 L1 源码均零修改。

## P5 虚拟化复核（2026-12-31 · 行窗口化 + 视口裁剪 + 对象池/帧预算）

- **正向复用**：新增 1 个 `pyside-orbit` `@store("hmi:virtualization")`，沿用 `@action` 受控写、`@computed` 派生与 `patch` 逐键补发；`Viewport.qml` 复用 `pyside-nova` 的 `Nova.Controls.NovaResizeObserver`（附录 C 遗留「QML 视口尺寸需回写 `set_view_size()`」边界随之闭环），QML 尺寸信号按 F-03 绕行由 Python 侧桥接 `@action`。`LayerTreePanel.qml` / `RuntimeSurface.qml` 保持 100% `NovaTheme` 令牌 + 自研 `Nova.HMI.Symbols` 图元，裸控件 0 / 裸 hex 0。
- **本轮未发现新上游缺陷**：无新增 F 条目；`pyside-nova` / `pyside-orbit` 源码零修改，冻结面零漂移。F-01（条件垫片）、F-03（QML 信号→`@action` 桥接）、F-04（`field_list` 改名）、F-05（`_active_screen_id` 改名）绕行在新 store 上继续有效；新增 store 的叶子名再次避开 `_<leaf>` 私有存储与 `fields` 保留字。
- **自研内核打磨（非上游）**：`core/virtualization.py` 的 `VirtualWindow` 采用「可视区 + 缓冲带」滞回滑动（配置不变时不强制重建），使滚动在窗口覆盖范围内不换模型；`LayerStore.attach_scroll()` 作为增量契约单独桥接滚动意图，`attach_panel` 的 10 信号基线不变，既有 P2 阶段二门禁零改动回归。
- **账实校准留痕（非上游缺陷）**：① 门禁脚本曾直接赋值 `virt.cull_margin`（绕过 `@action`），触发 `pyside-orbit` 的 `non_action_writes` 违规 → 删除该行后双 store `violations_total=0`，印证 `@action` 受控写铁律有效；② `pyside6-rcc` 把资源名编码进十六进制 `qt_resource_names` 段，明文匹配造成 28 项假阳性 → 改为同工具链重编 `resources_rc.py` 后逐字节比较；③ 帧预算累计样本口径把前一批超预算帧带入 p95 → 改为「先达标、后退化」两段，退化 `frame_ok=False` 可证伪；④ **`NovaResizeObserver` 首次尺寸变化仅记基线**（其既有观察器语义），门禁需两次 resize 才触发 `resize(w,h)` 回写；⑤ 离屏 `QT_QPA_PLATFORM=offscreen` 无渲染帧，`findChildren(QObject)` 恒 88、`children()` 恒 11，**QML Repeater 的 delegate 实体并不实例化** → 不以 QML 对象数作虚拟化证据，改以「模型规模 + `refresh`/`cull` 耗时（2708.10 → 60.95 ms，44.4×）」为可证伪口径，并在门禁输出与方案附录 I 明示边界；2000 图元 ≥30 fps、24 h soak 与真实渲染帧 delegate 计数仍需 GUI 渲染帧实测，本轮不宣称达标。
- **冻结面零漂移**：`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api` 21 / `485f322758ad`；qrc 35 项逐字节一致；`qmllint` 32 文件 0 诊断、QML 运行时 ERROR 0。

## 带渲染帧性能 + P3 单垂直切片复核（2026-12-31）

- **正向复用**：新增第 9 个 `pyside-orbit` `@store("hmi:engineering")`（`EngineeringStore`），沿用 `@action` 受控写、`@computed` 派生与 `patch` 逐键补发；`ProblemPanel.qml` 复用 `pyside-nova` `NovaTheme` 令牌、`Nova.Controls.NovaInput` 与自研 `Nova.HMI.Symbols` 图元，裸控件 0 / 裸 hex 0；`render_frame_harness.py` 以 Qt Quick `QQuickView.show()` + `grabWindow()` 启动真实渲染循环，补齐附录 I 遗留的「离屏无渲染帧」证据缺口。L2 内核 `engineering.py` / `nhmpack.py` 复用 `document.py` 常量、`SymbolRegistry.diff_instance/sync_instance`、`ExpressionCompiler.evaluate_bool` 与 `ProjectDocument.validate()`，不复制领域算法。
- **本轮未发现新上游缺陷**：无新增 F 条目；`pyside-nova` / `pyside-orbit` 源码零修改，冻结面零漂移（`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api` 21 / `485f322758ad`）。F-01（条件垫片）、F-03（QML 信号→`@action` 桥接）、F-04（`field_list` 改名）、F-05（`_active_screen_id` 改名）绕行在新 store 上继续有效；`EngineeringStore` 叶子名再次避开 `fields` 保留字，且**不定义任何 `_<leaf>` 同名辅助方法**，`violations_total=0`。
- **账实校准留痕（非上游缺陷，Qt/QML 工具链与自研脚本口径）**：
  ① **QQuickItem 必须用 `setParentItem()`**（visual parent）而非 QObject 的 `setParent()`，否则 root 不进入可视场景树，Repeater delegate 永不实例化；`QQuickRenderControl` 手动循环在 software 后端下不触发 delegate 实例化，最终以 `QQuickView.show()` + `processEvents()` 启动渲染循环、`grabWindow()` 强制同步帧坐实（`isExposed=True`、delegate `Component.onCompleted` 计数 17 / 1017）。此为附录 I「离屏无渲染帧」边界的**正向闭环**，不是上游缺陷。
  ② **§6.2 裁剪节流必要性**：每拖拽帧同时执行视图变换 + `virt.cull()` 触发 `visible_ids` 模型重建，产生 `p95=178.36 ms` 重帧；节流后 `p95=2.212 ms`。分离变量坐实（单独 zoom/cull 均 ~2 ms），作为设计约束登记，未虚报为上游问题。
  ③ `engineering.py` 首版自定义 `ACTION_KINDS`/角色等级与 `document.py` 契约（含 `popup`/`macro`、`guest/operator/engineer`）不一致 → 改为复用单一事实源。
  ④ `SymbolSyncCommand` 的 `before` 快照经 `to_symbol_instance(registry)` 补齐 `knownProperties`，undo 后 `to_dict()` 多出字段 → 改用 `el.to_symbol_instance()` 保留原始默认态。
  ⑤ `NhmPack.inspect` 把 `manifest.json` 自身纳入 entries 比对（自引用哈希不可能）→ 排除后逐条目校验；QML 信号 `var` 传 `{}` 为 `QJSValue` 而非 dict → `_resolve_target` 加 `isinstance` 守卫；门禁 static check 首版 `or` 优先级恒真 → 改纯 `and` 链，消除假 PASS；
  ⑥ 回归环境负载下 `check_perf` 出现偶发假 FAIL，根因为 `FrameStats.diagnostics()` 对分位数 `round(4)` 而断言容差用 `1e-6` → 按输出精度校准为 `5e-4` 并连续 3 次复跑 0 FAIL，**未放宽任何性能阈值**，非上游缺陷。
- **门禁与冻结面**：`check_perf.py` 14/14、`check_soak.py` 12/12、`p3_verify_engineering.py` 31/31、`tests/test_p3_engineering.py` 22 例、全量单测 171/171；11 套门禁 + `compileall` 全绿；`qmllint` 33 文件 0 诊断、QML ERROR 0；qrc 36 项 + `pyside6-rcc` 重编逐字节一致；`attach/detach` 退场无残影。

## P3 受限宏 + P4 并行首切片复核（2026-12-31）

- **正向复用**：`EngineeringStore` 继续以 `pyside-orbit` `@action` 受控写、`@computed` 派生、`patch` 一次发布承载受限宏控制台；新增 `@computed macro_gate`、11 个宏叶子与 `attach_macro_console()` 3 信号桥接，保持 `attach_panel` 4 信号基线不变（F-03 绕行模式）。`MacroConsole.qml` 复用 `pyside-nova` `NovaTheme` 令牌、`Nova.Controls.NovaInput` 与自研 `Nova.HMI.Symbols` 图元，裸控件 0 / 裸 hex 0。L2 侧 `core/macro.py` 委托 `ExpressionCompiler` 的白名单 AST、`core/communication.py` 委托 `document.py` 的 `CONNECTION_KINDS` / `QUALITY_CODES` / `SECURITY_ROLES` / `ROLE_ORDER`，不复制领域算法；`ROLE_ORDER` 由 `engineering.py` 局部派生提升至 `document.py`，成为 P3/P4 共用单一事实源。
- **本轮未发现新上游缺陷**：无新增 F 条目；`pyside-nova` / `pyside-orbit` 源码零修改，冻结面零漂移（`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api` 21 / `485f322758ad`）。F-01（条件垫片）、F-03（QML 信号→`@action` 桥接）、F-04（`field_list` 改名）、F-05（`_active_screen_id` 改名）绕行在新增叶子上继续有效；新叶子名再次避开 `fields` 保留字，且**未定义任何 `_<leaf>` 同名辅助方法**，`violations_total=0`。
- **自研内核打磨（非上游）**：① 受限宏采用「结构化 AST 数组」而非源码字符串，表达式走既有白名单解释器，从结构上消除任意 `eval`/`exec`/调用攻击面，并叠加编译期与运行期双重预算；② `ActionPipeline` 的 `macro` 派生动作**递归回到同一管线**，使 `writeRole` / 二次确认 / 目标校验对宏内部动作同样生效；③ `EngineeringValidator` 对文档层与工程层同一 `Problem` 元组去重，避免问题面板重复计数；④ P4 的 `WriteGuard.authorize()` 把授权判定与审计落条合并在一次调用内，兑现「未授权写被拒且审计记录与业务同事务」。
- **账实校准留痕（非上游缺陷，自研 L2/L4/QML 口径）**：① 离屏实跑发现 QML 意图信号触发 `run_macro()` 时无变量上下文，`voltage` 未定义使 `macro_gate=blocked` → 增 `attach_effects(context_provider=...)` / `_default_context()`（宿主注入优先，否则取文档变量当前值），修复后派生动作与副作用均正确；② 文档层 `ap` 与管线层 `path` 口径不一致（`.actions.clicked[0]` vs `.actions[clicked][0]`），使按 `Problem` 元组去重失效（同一 `ACTION_POPUP_TARGET` 报 2 条）→ 统一到 `document` 口径并对齐 message 措辞，去重后 1 条；③ qrc 由 36 增至 37 项，`p3_verify_engineering.py` / `p5_verify_virtualization.py` 的项数断言同步校准为 37；④ 既有 `test_macro_not_executable` 按新语义改为 `test_macro_executable_and_guard`，改为验证「macro 可执行 + 派生动作仍受守卫」而非删除断言；⑤ 后台首次回归恰逢文件持续编辑出现一次 `unittest=FAIL` 瞬态，代码稳定后完整重跑 34/34 全绿，未把编辑瞬态虚报为上游问题。
- **门禁与冻结面**：`p3_verify_macro.py` 34/34、`p4_verify_communication.py` 12/12、`tests/test_p3_macro.py` 27 例、`tests/test_p4_communication.py` 17 例、全量单测 216/216；13 套门禁 + `compileall` 全绿；`qmllint` 34 文件 0 诊断、QML ERROR 0、qrc 37 项 + `pyside6-rcc` 重编逐字节一致；`attach/detach` 退场无残影。

## 回收机制

每完成一个 P1–P6 阶段，复核本清单：已在上游修复的条目标注版本与验收结果并移除绕行代码；
新发现的条目按同样格式追加，确保「发现 → 证据 → 上游修复 → 绕行退场」闭环，不留残影。
