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

## 回收机制

每完成一个 P1–P6 阶段，复核本清单：已在上游修复的条目标注版本与验收结果并移除绕行代码；
新发现的条目按同样格式追加，确保「发现 → 证据 → 上游修复 → 绕行退场」闭环，不留残影。
