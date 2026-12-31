# Nova HMI Studio · 企业级旗舰版实施方案

| 项 | 值 |
|---|---|
| 版本 | v1.0.0（实施方案，非发布件） |
| 日期 | 2026-12-31 |
| 法源 | `docs/HMI.md`、`Configuration-Diagram/HMI-3.00-main`、`Configuration-Diagram/Mini-Designer`、博途（TIA Portal）HMI 画面构建范式 |
| 技术栈 | PySide6 ≥ 6.12.0 + QML + Python 领域核心 + `pyside-nova` 2.0.0 + `pyside-orbit` 0.3.0 + `nova-forge` |
| 执行顺序 | **先建 `pyside-hmi` 图元库 → 再建组态图设计器 → 最后接运行态与通信** |
| 状态 | 方案定稿，待批准后启动 P0 |

---

## 0. 决策摘要（先看结论）

1. **名称定案：`Nova HMI Studio`**（中文：**星诺组态工作台**；内部代号 **Aurora**）。产品族统称 **`Nova HMI Suite`**，图元库 **`Nova HMI Symbols`**，运行态 **`Nova HMI Runtime`**，CLI 配方 **`nova-forge prescript --kind hmi`（P13）**。
2. **不用 `Nova-Creater`**：`Creater` 为 `Creator` 拼写错误，且「Creator」泛指创作工具，不传达 HMI/组态语义；**不单用 `Nova-Studio`**：与 Qt Creator / Android Studio 同质化，缺少领域识别度，且未与 `pyside-hmi` 包名形成契约；**不单用 `Nova-HMI`**：更适合作为套件/运行态品牌，无法区分「设计器」与「图元库」。
3. **最高价值的缺口不是设计器外壳，而是图元库**。账实核查发现：`HMI-3.00-main/main_window/docking_windows/library_dock.py` 仅构造了一个空的 `CustomTreeWidget()`；`Mini-Designer/svg_library.json` 为 `{}`；Mini 的 44 个工业控件全部是 `QWidget` 手写 `paintEvent`，无法被 QML 场景图直接复用。因此「先建图元库」的判断在技术上完全正确，且是本方案的 P0 起点。
4. **差异化定位**：对标 Siemens TIA Portal WinCC / Ignition Perspective，以 **「博途级工程语义 + QML 场景图性能 + 全配置驱动 + 原生 AI 协同 + Nova 治理门禁」** 五项能力构建旗舰体验；不复制 WebView 路线，不污染 `pyside-nova` 的 161 类型冻结面。
5. **「世界第一」的可证伪定义**：不承诺口号，全部落为 §8 的量化门禁（2000 图元帧率、10 Hz 数据刷新帧时间、24 h soak 漂移、qmllint 0 error、a11y 100%、Dogfooding 零裸控件、API 冻结零漂移）。**未实测的指标一律标为目标值，不写作既成事实。**

---

## 1. 事实基线与账实校准

### 1.1 四份参考源的可继承资产与边界

| 来源 | 实测资产 | 可继承 | 不可直接继承 / 需重写 |
|---|---|---|---|
| `docs/HMI.md` | 六层架构、JSON Schema 1.0、P0–P5 路线、门禁指标 | 领域模型骨架、分层与治理口径 | 未覆盖博途「类型-实例库」与母版继承；图元清单偏概念 |
| `HMI-3.00-main` | 98 个 `.py`；8 菜单 / 8 工具条 / 11 Dock；`BaseGraphicObject`、`CanvasBaseScreen`（QGraphicsView/Scene）；`QUndoStack` 命令；`TagTable`/`CommentTable` 虚拟表格；`.hmi` 工程包 | **工程体系与编辑交互语义**：画面四类型（base/window/template/widget）、对齐分布、吸附、Z-order、工程树、用户设置持久化 | Widgets/QGraphicsScene 技术栈；`library_dock.py` 为空壳；无图元库、无数据模拟器 |
| `Mini-Designer` (v20) | `industrial_widgets.py` 30 类、`pid_widgets.py` 10 类、多趋势/趋势/相机各 1 类；`my_widgets.py`/`widge.py` 各 20 类（早期重复）；数据模拟器（正弦/随机游走/锯齿/手动）；工业模板库；双模代码生成；MCP JSON 文件轮询 | **工业控件语义 + 模拟验证闭环**：图元属性字典、波形驱动、工业模板、MCP 自动化思想 | `QWidget.paintEvent` 实现，需按 QML `Item` 重写；`svg_library.json` 为空 `{}`；文件轮询 MCP 需升级为结构化通道 |
| 博途 HMI | 项目树、画面母版/模板、全局库与项目库的**「类型-实例」同步**、PLC/HMI 变量与连接、动画（外观/可见性/位置/闪烁）、事件函数列表、离散/模拟量报警、用户权限、一致性检查/编译、PLCSIM 仿真、版本控制接口（VCI）、诊断缓冲区 | **企业级工程语义与合规模型**（见 §2 映射表） | 闭源专有格式与 WinCC 运行时不可迁移；须以开放 `.nhmpack` 重写 |

### 1.2 Nova 生态现状（已核实）

| 组件 | 版本 / 规模 | 与本方案的关系 |
|---|---|---|
| `pyside-hmi` | 0.1.0；`src/pyside_hmi/` 仅 5 个源文件 + `qml/main.qml`（多端自适应启动器，Dogfooding 已合门禁） | **宿主仓库**；向下兼容 `detect_platform()`、`layout_columns()`、`main.qml` 入口，不得破坏既有 0.1.0 用户 |
| `pyside-nova` | API 2.0.0；**161 类型冻结面**，fingerprint `4e1ffe57aa1352d7`：`Nova.Controls` 116 / `Nova.Behaviors` 13 / `Nova.Services` 16 / `Nova.Design` 4 / `Nova.Composite.LayoutShell` 12；a11y 161/161 | **UI 底座**；只 import，零修改，冻结面零漂移 |
| `pyside-orbit` | 0.3.0；15 类型；六层企业栈（`db`←`repositories`←`models`/`workers`←`bridge`+`runtime`）+ `NovaStore`（`QtQmlFeatures`，PySide6 ≥ 6.12.0） | **状态与持久化底座**：工程元数据/审计/报警历史用 `NovaDatabase`+`NovaAuditRepository`；编辑器视图态用 `@store`；壳用 `Nova.Orbit` |
| `nova-forge` | `scaffold` 三模板已过 Dogfooding 门禁（161 冻结面）；`prescript` P1–P12 配方（`NovaIncubator` 七槽、三主题、`NovaSegmented`） | **工程锻造与孵化**：`scaffold` 生成 Studio 骨架；新增 **P13 `hmi` 配方**孵化可运行设计器 |

### 1.3 环境锚点

- 实跑解释器：`.../envs/pyside6_nova/python.exe`（Python 3.14.7 · PySide6 6.12.1）；默认 `python` 为 3.13.14、无 Qt，不作为验证环境。
- 实跑前剔除 PATH 中 `*/mingw64/bin`（项目已记录坑位 49）。
- 离屏取证：`QT_QPA_PLATFORM=offscreen`、`QT_QUICK_BACKEND=software`、`QT_QPA_FONTDIR=C:/Windows/Fonts`。

---

## 2. 博途 HMI 语义 → Nova 架构映射（旗舰版的核心补强）

博途之所以是工业事实标准，不在于控件多，而在于**「库类型-实例、变量-连接、动画-事件、报警-权限、一致性检查」五条工程闭环**。HMI.md 与两份存量参考均未完整覆盖，本方案逐条转译：

| 博途 HMI 概念 | Nova 对应机制 | 落地模块 / 数据结构 |
|---|---|---|
| 项目树 / 设备与连接组态 | Project Explorer + Connection Registry | `ProjectDocument.connections[]`；适配器 `Simulator / Modbus TCP / MQTT / OPC UA` |
| 基础画面 / 弹出画面 / 画面母版 / 画面模板 / 用户控件 | `ScreenKind` 五类型 + 母版继承链 | `screen.kind`, `screen.masterId`, `screen.inheritedElements`；母版变更向下增量同步 |
| **全局库 / 项目库 + 类型-实例（Type / Instance）** | **SymbolType + SymbolInstance + `syncFromType()`** | `symbols/types/*.symbol.json`；实例记 `typeId`/`typeVersion`，支持「跟随类型更新 / 转为独立副本」 |
| PLC 变量 / HMI 变量 / 变量组 / 地址映射 | `TagStore` + `TagGroup` + `AddressMap` | `variables[]` 增 `group`、`address`、`quality`、`deadband`、`scale`、`units`、`sim` |
| 动画：外观 / 可见性 / 位置 / 闪烁 | `StateRule` + `AnimationBinding`（表达式白名单沙箱） | `stateRules[].when` → `overrides`；安全色令牌独立，不受主题换肤漂移 |
| 事件 → 函数列表（SetTag / 切屏 / 弹窗 / 脚本） | `ActionPipeline`（声明式动作，禁任意 `eval`） | `actions[on][].kind`：`setTag`/`navigate`/`popup`/`macro`(受限 AST) |
| 离散量 / 模拟量报警、报警类别、确认与历史 | `AlarmEngine` + AlarmBanner / History / Ack | `alarms[]` + `pyside_orbit.repositories.NovaAuditRepository` 落库 |
| 用户管理 / 权限级别 / 写保护 | RBAC（Engineer / Operator / Guest）+ 写二次确认 + 审计 | `security.writePolicy`；写操作 JSONL + SQLite 双通道审计 |
| 一致性检查 / 编译 | `Validator` + Problem Panel + `.nhmpack` 编译产物 | 未绑定、表达式错、地址冲突、循环母版、缺失符号、性能预算超限 |
| PLCSIM 在线仿真 / 变量监控表 | `SimulatorConsole` + `F5` 设计/预览双态 | 正弦/随机游走/阶跃/手动注入；10 Hz 节流合并驱动画布 |
| 版本控制接口（VCI） | Git 友好 JSON + `.nhmpack`（zip + manifest + SHA-256） | 可 diff、可审查、可迁移（`schemaVersion` + `migration.py`） |
| 诊断缓冲区 | Diagnostic Log / 崩溃快照 | `pyside_orbit.runtime` 三钩子（sys / threading / Qt 消息）兜底 |

> **一句话差异**：HMI-3.00 给「编辑器骨架」，Mini-Designer 给「工业控件与模拟器」，博途给「工程闭环与类型库」，Nova 给「UI 底座与质量门禁」。四者合一才是企业级旗舰版。

---

## 3. 名称与产品矩阵

### 3.1 命名定案

| 角色 | 名称 | 标识 / 契约 |
|---|---|---|
| 设计器 | **Nova HMI Studio**（星诺组态工作台，代号 Aurora） | CLI `nova-hmi-studio`；入口 `python -m pyside_hmi.studio`；QML URI `Nova.HMI.Studio` |
| 图元库（先建） | **Nova HMI Symbols** | Python `pyside_hmi.symbols`；QML URI `Nova.HMI.Symbols`；`init_hmi(engine)` |
| 画布引擎 | **Nova HMI Canvas** | QML URI `Nova.HMI.Canvas` |
| 运行态 | **Nova HMI Runtime** | CLI `nova-hmi-runtime`；QML URI `Nova.HMI.Runtime` |
| 套件总称 | **Nova HMI Suite** | 发行包 `pyside-hmi[symbols,studio,runtime]`；保留发行名 `pyside-hmi` |
| 工程格式 | `.nhmpack`（zip） / `.hmi.json`（可 diff 单文件） | `hmi-schema-1.0.0.json`；独立冻结面 `hmi-api-1.0.0.json` |
| 生态配方 | P13 `hmi` → `Orbit.NovaHmiStudio` | `nova-forge prescript --kind hmi --path ...` |

命名为「Studio」的理由：准确表达 IDE 属性、与 `pyside-hmi` 发行名互补、可被 `Nova HMI Symbols/Runtime` 组成清晰产品族；「Aurora（极光）」作内部代号，取「工业数据之光」，用于图标主题与版本代号，不进入正式 API。

### 3.2 与现有 API 冻结面的边界（铁律）

- `pyside-nova` 2.0.0 的 161 类型冻结面、`nova-api-2.0.0.json` **一行不改**；
- `Nova.HMI.*` 属于 `pyside-hmi` 独立领域命名空间，建立 `api/hmi-api-1.0.0.json` 冻结基线；
- 组合壳若新增 `NovaHmiStudio` 到 `pyside-orbit`，必须同步遵循 `nova-forge/prescript/catalog.py` 的**「壳组件登记铁律」**：`INCUBABLE_SHELLS` + `KINDS` + `STAGES` + `GLYPHS` + `resources.qrc`，并通过 `tests/test_shell_incubation.py` 双向校验。

---

## 4. 总体架构（分层与依赖方向）

```
┌─────────────────────────────────────────────────────────────────────────┐
│ L7  锻造与治理  nova-forge scaffold(P13模板) / prescript / 六道门禁        │
├─────────────────────────────────────────────────────────────────────────┤
│ L6  数据网关与安全                                                        │
│     Simulator · Modbus TCP · MQTT · OPC UA │ 质量码/死区/重连退避        │
│     表达式白名单沙箱 · RBAC · 写二次确认 · JSONL/SQLite 审计 · 路径穿越校验 │
├─────────────────────────────────────────────────────────────────────────┤
│ L5  设计态 Studio 与运行态 Runtime                                        │
│     Nova.HMI.Studio（命令栏/项目树/图元库/画布/检查器/抽屉/问题面板）        │
│     Nova.HMI.Runtime（ScreenHost / AlarmBanner / Kiosk / 权限与审计）      │
├─────────────────────────────────────────────────────────────────────────┤
│ L4  QML 画布引擎  Nova.HMI.Canvas                                         │
│     Viewport(文档↔视图矩阵) · SelectionOverlay · SnapGuides · Connector    │
│     视口裁剪/缓冲带 · Instantiator+Loader · 对象池 · 10Hz→60fps 帧合并      │
├─────────────────────────────────────────────────────────────────────────┤
│ L3  图元库  Nova.HMI.Symbols   ★ 先建 ★                                   │
│     Primitives(12) · Industrial(≈44) · Composite(铝电解3+通用)             │
│     SymbolRegistry · SymbolType/SymbolInstance 同步 · qmldir + qrc          │
├─────────────────────────────────────────────────────────────────────────┤
│ L2  纯 Python 领域核心（UI 无关，可独立单测）                              │
│     Document · CommandStack · Binding/Expr AST · Validator · AlarmEngine  │
│     Pack(.nhmpack) · Migration · SimulatorEngine                           │
├─────────────────────────────────────────────────────────────────────────┤
│ L1  Nova 基座（只 import，零修改）                                         │
│     pyside-nova 2.0.0(161) · pyside-orbit 0.3.0(企业栈/Store/15壳)         │
└─────────────────────────────────────────────────────────────────────────┘
依赖方向：L5 → L4 → L3 → L2 → L1；L6 信号总线 → L5/L4；L7 只做生成与校验。
禁止：L1/L2 反向依赖 QML；图元文件内写业务数据访问；设计器外壳硬编码工业色值。
```

---

## 5. 第一战：`pyside-hmi` 图元库（P0，本方案建议的起点）

### 5.1 三层图元分类（对齐博途全局库 / 项目库）

| 层级 | 类别 | 数量 | 清单与来源 |
|---|---|---|---|
| **L1 基础图元** | `Primitives` | 12 | `Rect`、`RoundedRect`、`Ellipse`、`Line`、`Polyline`、`Polygon`、`Text`、`Image`、`SvgImage`、`PushButton`、`LinearProgress`、`GroupContainer`（承袭 HMI-3.00 `BaseGraphicObject` 几何语义，QML 重写） |
| **L2 工业图元** | `Industrial` | ≈44 | 由 Mini-Designer `industrial_widgets.py`(30) + `pid_widgets.py`(10) + `MultiTrendWidget`/`TrendChartWidget`/`TrendWidget`/`CameraWidget` 去重迁移：`HmiGauge`、`HmiMultiTrend`、`HmiPidPanel`、`HmiTowerLight`、`HmiTankLevel`、`HmiSiloLevel`、`HmiValveBall`、`HmiValveGate`、`HmiPump`、`HmiMotor`、`HmiPipeFlow`、`HmiHeatExchanger`、`HmiFlowMeter`、`HmiLed`、`HmiRingProgress`、`HmiDipSwitch`、`HmiStateButton`、`HmiBarChart`、`HmiToggleSwitch`、`HmiThermometer`、`HmiCountdown`、`HmiCrosshair`、`HmiBattery`、`HmiRotaryEncoder`、`HmiSegmentDisplay`、`HmiSignalStrength`、`HmiSparkline`、`HmiAlarmBanner`、`HmiRadarScan`、`HmiAxisPosition`、`HmiWaferMap`、`HmiPowerFactor`、`HmiConveyorSpeed`、`HmiDualThroughput`、`HmiValueCard`、`HmiCamera` |
| **L3 行业复合图元** | `Composite` | 3 + 通用 | 铝电解三模板（HMI.md 验收基准）：`ElectrolyticCell`（1# 电解槽）、`SeriesOverview`（系列总览）、`CellControllerStatus`（槽控机状态）；通用 `PidLoopCard`、`EquipmentHeader` |

**P0 垂直切片范围**（不做全量 59 个）：12 基础图元 + 8 高频工业图元（`Gauge / MultiTrend / TankLevel / ValveBall / Pump / TowerLight / Led / StateButton`）+ 1 复合图元（`ElectrolyticCell`）。先证明「JSON 配置驱动、零业务 QML」成立，再批量迁移其余图元。

### 5.2 图元契约：`.symbol.json`（博途 Type 的开放实现）

```json
{
  "schemaVersion": "1.0.0",
  "id": "industry.electrolytic_cell",
  "kind": "Composite",
  "category": "铝电解",
  "version": "1.0.0",
  "qmlComponent": "Nova/HMI/Symbols/Composite/ElectrolyticCell.qml",
  "thumbnail": "icons/electrolytic_cell.svg",
  "defaultSize": { "w": 260, "h": 200 },
  "ports": [
    { "id": "power_in", "side": "left", "role": "energy" },
    { "id": "status_out", "side": "right", "role": "signal" }
  ],
  "properties": {
    "cellName":   { "type": "string", "default": "1# 电解槽", "group": "常规" },
    "voltage":    { "type": "number", "default": 4.10, "unit": "V", "group": "数据" },
    "temperature":{ "type": "number", "default": 960.0, "unit": "°C", "group": "数据" },
    "statusColor":{ "type": "token", "default": "NovaTheme.positive", "group": "外观" }
  },
  "bindings": { "voltage": "tag:voltage", "temperature": "tag:temperature" },
  "stateSlots": ["normal", "warning", "fault", "offline"],
  "actions": { "onClick": ["navigate:cell_detail"] },
  "a11y": { "role": "group", "label": "电解槽单元" },
  "perf": { "maxInstances": 500, "flags": ["viewport-cullable"] },
  "dependencies": ["industry.valve_ball@^1.0.0"]
}
```

**类型-实例同步规则**（补齐 HMI.md 空白）：
- 实例持久化 `typeId` + `typeVersion` + 属性覆盖集 `overrides`；
- 库类型升版时，Studio 弹出「受影响的实例 N 个」差异预览，支持 **全部跟随 / 逐项确认 / 转为独立副本（detach）**；
- 三类来源隔离：`System`（随 pyside-hmi 发布）、`Project`（存于 `.nhmpack/symbols/`）、`User`（用户全局库，落 `NovaStorage`）。

### 5.3 目录结构与加载契约

```
pyside-hmi/src/pyside_hmi/
├── __init__.py                 # 导出 init_hmi / __version__，保留 0.1.0 兼容入口
├── main.py                     # 既有自适应启动器（不破坏）
├── utils/platform.py           # 既有平台识别（不破坏）
├── symbols/
│   ├── __init__.py             # SymbolRegistry / load_symbol_pack / schema 校验
│   ├── registry.py             # 类型注册、版本解析、依赖拓扑、Type→Instance 同步
│   ├── manifest.py             # .symbol.json dataclass + JSON Schema 校验
│   └── icons/                  # 分类图标（SVG）
├── qml/
│   ├── main.qml                # 既有（不破坏）
│   └── Nova/HMI/
│       ├── Symbols/qmldir      # module Nova.HMI.Symbols（Canvas/Studio/Runtime 各自独立 qmldir）
│       ├── Symbols/
│       │   ├── Primitives/     # HmiRect.qml ... 12
│       │   ├── Industrial/     # HmiGauge.qml ... ≈44
│       │   └── Composite/      # ElectrolyticCell.qml ...
│       └── resources.qrc       # 图元、图标、样式令牌统一 qrc 注册
├── core/                       # L2 领域核心（图元库阶段先落 document/commands/schema）
└── studio/                     # L5 设计器（P2 起）
```

- `init_hmi(engine)` 内部调用 `init_nova(engine)`（自动接入 `Nova.Services` / `Nova.Controls` / `Nova.Runtime`）并注册 `Nova.HMI.*` QML 导入路径；
- 所有图元 QML **零硬编码 hex 色、零裸 `Rectangle`/`Text` 承担 UI 语义**（图元内部以 `NovaTheme` 令牌驱动；工业安全色走独立 `HmiSafetyPalette` 单例，保证报警色在亮/暗/深空三主题下恒定可辨）；
- 图元库提供 `qmllint` 0 error、`a11y` 标签齐备、默认尺寸与 perf 预算声明三道入库门槛。

### 5.4 图元库验收（P0 出口条件）

1. `qmllint` 对 `Nova/HMI/Symbols/**` 零 error；`check_scaffold_dogfooding.py --lib` 口径下 Nova 冻结面 161/161 零漂移、a11y 161/161；
2. 12 + 8 + 1 个图元逐一离屏实例化通过，无 QML 运行时 ERROR；
3. `SymbolRegistry` 单元测试覆盖：manifest 校验、依赖拓扑、版本兼容、Type→Instance 跟随与 detach；
4. **配置驱动证明**：用 §6.3 的 JSON 配置渲染 1# 电解槽画面，画面业务部分 **0 行手写 QML**，视觉与 `docs/HMI.md` 对齐；
5. 单画面 200 图元离屏加载 ≤ 600 ms（P0 目标值，待实测记录）。

---

## 6. 第二战：`Nova HMI Studio` 设计器

### 6.1 界面设计（用户友好度与旗舰质感）

**外壳承载**：`Orbit.NovaHmiStudio`（P13 组合壳，遵循 `Nova.Orbit` 组合根范式）＋ `NovaWindow` / `NovaThreeColumn` / `NovaTabShell` / `NovaDrawerPanel` / `NovaTopNavigation` / `NovaSegmented`。

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Nova HMI Studio   文件 编辑 视图 画面 图元 变量 报警 工具    [设计|预览|运行]   │
│  [撤销][重做] [选择|矩形|文本|管道|连接] [对齐分布] [网格/吸附] [▶模拟] [三象◐] │
├──────────────┬──────────────────────────────────────────┬───────────────────┤
│ 项目树        │  画面标签栏  [1#电解槽×][系列总览][+]      │ 属性检查器          │
│ ├ 画面        │ ┌──────────────────────────────────────┐ │ ┌ 常规 ▾ ┐         │
│ ├ 图元库      │ │  标尺 · 网格 · 吸附参考线              │ │ │ 几何   │         │
│ │  [基础]     │ │                                      │ │ │ 外观   │         │
│ │  [工业]     │ │      ◆ 组态画布 (Viewport 矩阵)       │ │ │ 动画   │         │
│ │  [复合]     │ │      ┌─ 选择框 / 8 手柄 / 端口 ─┐     │ │ │ 事件   │         │
│ │  [项目库]   │ │      │  ElectrolyticCell 实例    │     │ │ │ 权限   │         │
│ ├ 变量表      │ │      └──────────────────────────┘     │ │ └ 绑定/规则 ┘      │
│ ├ 报警        │ │                                      │ │                   │
│ └ 图层树      │ └──────────────────────────────────────┘ │ [实时预览值]        │
│              │  状态栏: 1920×1080 | 100% | 图元 42 | FPS │                   │
├──────────────┴──────────────────────────────────────────┴───────────────────┤
│ 底部 Drawer: [变量表][模拟器][报警][问题/一致性检查][诊断]  ← NovaDrawerPanel  │
└──────────────────────────────────────────────────────────────────────────────┘
```

**交互与友好度设计（工程化，不靠堆功能）**：

| 维度 | 设计 |
|---|---|
| 三态一致 | `设计 / 预览(F5) / 运行` 共用同一套 QML 图元，预览隐藏编辑 Overlay；避免「设计态好看、运行态走样」 |
| 三套主题 | 沿用 prescript 三象：亮色 `#F2F4F7`+品牌蓝、深空 `#070B18`+青（默认）、暗色 `#121216`；右上角 `NovaSegmented` 一键切换；**工业安全色（报警红/警告黄/正常绿/离线灰）独立令牌，不随主题漂移** |
| 键盘优先 | `Ctrl+K` 命令面板（覆盖全部菜单/工具条动作）；`G` 网格、`Space`+拖拽平移、`Ctrl+滚轮` 缩放、`↑↓←→` 微调、`Tab` 遍历选中、`Ctrl+D` 偏移复制；`NovaFocusRing` + `NovaA11y` 键盘可达 |
| 博途式检查器 | 属性分组（常规/几何/外观/动画/事件/权限），选中即联动；变量可拖拽到属性形成绑定；表达式带自动补全与即时语法诊断 |
| 智能吸附 | 网格 + 边/中心/等距三色参考线（红=边缘、蓝=居中、绿=等距，承袭 Mini-Designer 语义），算法在 Python 侧便于单测 |
| 可发现性 | 图元库支持中文/拼音/英文/标签模糊搜索、收藏夹、最近使用；首次启动提供「铝电解单槽」示例工程一键打开 |
| AI 协同 | 继承 Mini-Designer MCP 思想，升级为 `nova-hmi-mcp` 结构化指令（`add_element` / `bind_tag` / `set_rule` / `capture` / `validate`）；**所有 AI 写入必须经 CommandStack 并写审计**，支持一键撤销 |

### 6.2 画布引擎与性能预算

| 技术手段 | 说明 |
|---|---|
| 视口矩阵 | 文档坐标 ↔ 视图坐标单一变换；缩放/平移只更新 `Viewport.transform`，不触碰图元模型 |
| 视口裁剪 + 缓冲带 | 仅实例化可视区 + 10% 缓冲带内图元；`Instantiator` + `Loader` 按可见性懒加载 |
| 拖拽合成层 | 拖动仅更新 `SelectionOverlay` 与图元 `x/y`，不重算绑定与规则 |
| 数据帧合并 | 网关 10 Hz 采样 → `TagStore` 合并到 QML 渲染帧（≤60 fps），避免信号风暴 |
| 对象池 | 高频创建的参考线/手柄/趋势点走对象池，减少 GC 抖动 |
| C++ 升级阈值 | 当实测 >2000 图元或单趋势 >5000 点时，启用自定义 `QQuickItem`/QSG 渲染器 |

**量化目标（须在 P5 实测验收，未测不宣称达标）**：2000 图元缩放/拖拽 ≥30 fps（目标 60 fps）；10 Hz 刷新下帧时间 p95 ≤16.7 ms；首屏加载 ≤1.5 s；24 h soak 内存漂移 <5%；dark/light/深空三主题视觉基线通过；A11y 键盘可达 100%；`qmllint` 0 error。

### 6.3 领域模型（JSON Schema 1.0，兼容 HMI.md 并扩展博途语义）

```json
{
  "schemaVersion": "1.0.0",
  "manifest": {
    "id": "al-electrolysis", "name": "铝电解监控工程", "theme": "deepspace",
    "canvasBase": { "width": 1920, "height": 1080 },
    "hmiApiBaseline": "1.0.0"
  },
  "connections": [
    { "id": "sim", "kind": "simulator", "pollHz": 10 },
    { "id": "plc1", "kind": "modbus-tcp", "host": "127.0.0.1", "port": 502,
      "reconnect": { "strategy": "exponential", "maxMs": 30000 } }
  ],
  "symbolTypes": [
    { "id": "industry.electrolytic_cell", "version": "1.0.0", "source": "system" }
  ],
  "variables": [
    { "id": "voltage", "type": "float", "group": "电解槽/1#", "unit": "V",
      "connection": "sim", "address": "sim:voltage", "deadband": 0.005,
      "sim": { "wave": "random", "min": 4.0, "max": 4.3 } },
    { "id": "temperature", "type": "float", "group": "电解槽/1#", "unit": "°C",
      "connection": "sim", "address": "sim:temperature",
      "sim": { "wave": "sine", "min": 955, "max": 965, "period": 60 } }
  ],
  "alarms": [
    { "id": "high_voltage", "variable": "voltage", "kind": "analog",
      "condition": "voltage > 4.2", "priority": 2, "ackRequired": true }
  ],
  "screens": [
    {
      "id": "cell_1", "name": "1# 电解槽", "kind": "base", "masterId": "master_default",
      "grid": { "size": 10, "visible": true, "snap": true },
      "elements": [
        {
          "id": "cell_symbol", "typeId": "industry.electrolytic_cell",
          "typeVersion": "1.0.0", "symbolMode": "follow",
          "x": 80, "y": 120, "w": 260, "h": 200, "z": 1,
          "props": { "cellName": "1# 电解槽" },
          "bindings": { "voltage": "voltage", "temperature": "temperature" },
          "stateRules": [
            { "when": "voltage > 4.2",
              "overrides": { "statusColor": "hmi.alarm", "statusText": "电压偏高" } },
            { "when": "voltage >= 4.0 && voltage <= 4.2",
              "overrides": { "statusColor": "hmi.ok", "statusText": "运行正常" } }
          ],
          "actions": { "onClick": [{ "kind": "navigate", "target": "cell_detail" }] },
          "security": { "writeRole": "operator", "confirm": false }
        }
      ]
    }
  ]
}
```

**模型铁律**：几何用文档坐标；绑定/规则引用变量 ID；颜色优先令牌而非裸 hex；所有编辑经 `CommandStack` 支持 Undo/Redo；表达式采用白名单 AST 解释器（禁 `eval`/`exec`）；Schema 版本化 + `migration.py` 逐级迁移；`.nhmpack` 解包做 ZIP 路径穿越与大小/条目上限校验。

---

## 7. Dogfooding 与生态复用落地矩阵

| 目标 | 具体落地 | 校验依据 |
|---|---|---|
| **pyside-nova 复用** | 设计器 UI 100% 由 161 类型承载；零裸 `Rectangle`/`Text`/`QtQuick.Layouts`、零硬编码 hex；`NovaTheme` / `NovaI18n` / `NovaA11y` / `NovaMotion` 全覆盖 | `check_scaffold_dogfooding.py --lib`、`check_a11y.py`、`check_api_freeze.py` |
| **pyside-orbit 复用** | 工程/报警/审计持久化用 `NovaDatabase` + `NovaMigration` + `NovaRepository` + `NovaAuditRepository`（审计与业务同事务）；编辑器视图态用 `@store`；崩溃兜底用 `runtime` 三钩子 | `pytest` 契约测试（参照 `test_qtqmlfeatures_contract.py`）；`check_all.py` |
| **nova-forge scaffold 复用** | 用 `nova-forge scaffold`（desktop/adaptive 模板）生成 Studio 工程骨架与 CI，再叠加 `core/` + `qml/Nova/HMI/`；沿用 720/1200 断点单一事实源 | `check_scaffold_dogfooding.py`（裸控件 0 / Nova 类型 ≥6 / 令牌 ≥6 / 断点一致） |
| **nova-forge prescript 复用** | 新增 **P13 `hmi` 配方**（`NovaHmiStudio` 壳 + 三主题 + 真实铝电解舞台 + CARF 四阶段 + 人工封版闸门），接入 `NovaIncubator` 七槽；按「壳组件登记铁律」同步 5 处登记 | `tests/test_shell_incubation.py`、`verify_prescript_app.py`、`verify_prescript_gui.py` |
| **真 Dogfooding** | Studio **用自己开发的 `Nova HMI Symbols` 图元库**绘制 Studio 的验收组态画面与 prescript P13 舞台；Studio 的界面原型先以 `.hmi.json` 描述再由自身渲染 | P0/P1 验收用例即为自证 |
| **向后兼容** | 保留 `pyside-hmi` 0.1.0 的 `detect_platform()`、`layout_columns()`、`src/pyside_hmi/qml/main.qml`；新增能力以子包与 extras 形式叠加 | 既有入口离屏加载回归 |

---

## 8. 分阶段路线图与量化门禁

| 阶段 | 交付物 | 验收标准（可执行、可证伪） |
|---|---|---|
| **P0 图元库**（起点） | `symbols/` Registry + Manifest Schema；12 基础 + 8 工业 + 1 复合图元；`qmldir`/`qrc`/`init_hmi`；`hmi-api-1.0.0.json` 初版 | 21 图元离屏实例化 0 ERROR；`qmllint` 0 error；Type→Instance 同步单测全绿；200 图元加载 ≤600 ms |
| **P1 垂直切片** | `core/document.py`、`Viewport`、选择/拖动、TagStore + Simulator、StateRule、Runtime 视图 | JSON 配置复刻 1# 电解槽画面，业务 QML 0 行；模拟器 10 Hz 驱动数值/颜色/状态正确 |
| **P2 设计器核心** | 图元库拖拽、8 手柄缩放、吸附/对齐分布、图层树、属性检查器、CommandStack Undo/Redo、多画面标签 | 从空白拖出电解槽画面并保存/重载一致；Ctrl+Z/Y 100% 可逆；快捷键全覆盖 |
| **P3 博途级工程** | 母版继承、Type/Instance 同步 UI、变量表/连接、报警引擎、动作管线、`.nhmpack`、Validator/问题面板、一致性检查 | 改库类型版本后实例差异预览与跟随正确；地址冲突/未绑定/表达式错可定位到元素 |
| **P4 通信与安全** | Modbus TCP / MQTT / OPC UA；断线降级；报警确认/历史；RBAC；写二次确认与审计 | 断线灰显+「数据无效」；未授权写被拒且审计记录与业务同事务；`check_cve.py` 通过 |
| **P5 产业化性能** | C++ QSG 可选渲染、管道路由、历史趋势、模板市场、精简 Runtime 打包 | 2000 图元缩放/拖拽 ≥30 fps；10 Hz 帧时间 p95 ≤16.7 ms；24 h soak 内存漂移 <5%；三主题视觉基线通过 |
| **P6 生态封版** | prescript P13、scaffold 模板升级、文档与示例、独立 API 冻结 | `tests/test_shell_incubation.py` 双向对齐；`check_all.py` 全绿；`verify_prescript_app.py` 0 ERROR |

**统一门禁命令集**（纳入 `audit_domains.py` 与 CI）：
```
check_qmllint.py  check_api_freeze.py(hmi-api-1.0.0.json)  check_a11y.py
check_visual.py   check_perf.py       check_soak.py        check_cve.py
check_scaffold_dogfooding.py --lib    verify_prescript_app.py
tests/test_shell_incubation.py        check_all.py
```

---

## 9. 风险、边界与「世界第一」的可证伪定义

1. **不污染核心冻结面**：所有 HMI 能力限定在 `Nova.HMI.*` 与 `pyside_hmi` 子包；`pyside-nova` 161 类型与 API 指纹保持 `4e1ffe57aa1352d7`。若组合壳确需进 `pyside-orbit`，走登记铁律与独立版本线。
2. **存量兼容风险**：`pyside-hmi` 已有 PyPI 0.1.0 用户；升级须保留 `main.py` 与 adaptive `main.qml` 既有行为，以 extras/子包增量交付，禁止破坏性改入口。
3. **复杂度风险**：博途「类型-实例同步 + 母版继承 + 受限宏」是最大工程量来源；P0–P2 刻意不实现宏与完整继承，先用 P3 单垂直切片验证，避免半成品入库。
4. **工业安全边界**：表达式禁用任意 `eval`；报警安全色不随主题改变；写点权限与二次确认不可关闭；工程包解包做路径穿越与资源白名单校验。依赖 CVE 复用 `check_cve.py`。
5. **性能边界**：QML 图元在 2000 以内有把握达标；超过 2000 或高密度趋势曲线须切 C++ QSG，该路径在 P5 前不承诺指标。
6. **「世界第一」的判定口径**：只在四个可测维度竞争——**命名与品牌一致性、界面（三主题 + 键盘优先 + 博途式检查器）、性能（2000 图元/10 Hz/24 h soak 实测数字）、用户友好度（配置驱动 0 业务 QML + 一键模拟 + AI 协同可撤销）**。任何未跑出门禁的数字均标注为目标值。

---

## 10. 立即执行的下一步（P0 首周）

1. **批准命名与架构**（本方案 §0 / §3 / §4），确认 `Nova HMI Studio` 与 `.nhmpack` 契约；
2. **建立目录骨架**：在 `pyside-hmi` 下新增 `symbols/`、`core/`、`qml/Nova/HMI/`、`api/hmi-api-1.0.0.json`、`schemas/hmi-schema-1.0.0.json`，保持 0.1.0 入口不变；
3. **落地 `SymbolManifest` + `SymbolRegistry` + 12 基础图元 + 8 高频工业图元 + `ElectrolyticCell`**，运行 `qmllint` 与离屏实例化；
4. **产出 P0 验收报告**（21 图元通过清单、200 图元加载耗时、Dogfooding 静态扫描结果），再进入 P1；
5. 并行（非阻塞）在 `nova-forge` 侧登记 P13 `hmi` 配方壳名与主题令牌，待 P2 完成后接入可运行舞台。

> 铁律遵守：史料不圆场 · 账实必校准 · 退场不留残影 · 法源链不悬空 · 半成品不入库；发布（commit / tag / PyPI）须明示授权，本方案不执行任何发布动作。

---

## 附录 A · P0 图元库落地实测（2026-12-31）

| 项 | 实测结果 |
|---|---|
| 内置图元 | 21 个（12 基础 + 8 工业 + 1 复合），对应 21 份 `*.symbol.json` + 22 份 QML（含 `HmiSafetyPalette` 单例） |
| 依赖拓扑 | 21/21 通过，0 循环、0 版本冲突 |
| API 冻结面 | `api/hmi-api-1.0.0.json`，21 类型，fingerprint `485f322758ad` |
| `pyside-nova` 冻结面 | 161 类型 / `4e1ffe57aa1352d7`，零漂移 |
| `qmllint` | 22 文件，0 error / 0 warning |
| Dogfooding 静态 | 硬编码 hex 0、裸布局 0 |
| 离屏实跑 | 21 图元实例化 0 ERROR；200 图元加载 **34.2 ms**（目标 ≤600 ms）；QML 运行时 ERROR 0 |
| 配置驱动 | `examples/electrolyzer/cell_1.json` 渲染 1# 电解槽（电压 4.10 V、温度 960.0 °C、仪表联动），业务 QML 0 行 |
| 统一门禁 | `scripts/check_p0_gates.py` **6/6 PASS**；单测 11/11 OK |
| 实跑环境 | `miniconda3/envs/pyside6-env`：Python 3.12.16 · PySide6 6.12.1 · pyside-nova 2.0.0 |
| 未做 / 边界 | 未执行 commit / tag / PyPI；`src/pyside_hmi/main.py` 的 1 行既有未提交改动非本次产生，保持原样 |

## 附录 B · P1 阶段一 `core/document.py` 落地实测（2026-12-31）

| 项 | 实测结果 |
|---|---|
| 领域模型 | `src/pyside_hmi/core/document.py`（纯 Python 零 Qt）：`ProjectManifest` / `Connection` / `SymbolTypeRef` / `TagVariable` + `SimSpec` / `AlarmRule` / `Screen` + `ScreenGrid` / `ScreenElement` + `StateRule` + `ElementSecurity`；原子保存、快照恢复、`revision` 递增编辑 API |
| 类型-实例桥接 | `ScreenElement.to_symbol_instance()` / `apply_symbol_instance()` 直接复用 P0 `SymbolRegistry`；`sync_symbol_types()` 与 `detach_element()` 输出 `SyncReport`；detach 实例不要求 `typeVersion` 跟随库版本 |
| 一致性校验 | 覆盖重复 ID、未知连接、地址冲突、未知绑定变量、非法绑定槽、母版循环、非法表达式记号、裸 hex 令牌警告、动作目标/写变量校验、性能预算 warning；`P0` 21 类型清单联合校验 |
| Schema 与样例 | `schemas/hmi-schema-1.0.0.json` 补强 `$defs`；`examples/electrolyzer/cell_1.json`（P0）与 `cell_1_full.json`（P1 全语义：连接/类型表/变量组/模拟/报警/母版/状态规则/动作/权限）双样例 0 error / 0 warning |
| 性能实测 | 2000 图元文档：`add_element` + `knownProperties` 物化 **73.8 ms**，全量 `validate` **9.0 ms**（门禁阈值 ≤300 ms / ≤100 ms） |
| 回归验证 | `scripts/check_p1_document.py` **6/6 PASS**；`scripts/check_p0_gates.py` **6/6 PASS**；`tests/` 单测 **25/25 OK**；`pyside-nova` 冻结面 161 / `4e1ffe57aa1352d7` 与 `hmi-api-1.0.0.json` 21 / `485f322758ad` 零漂移 |
| 边界 / 待续 | 表达式白名单 AST 解释器与受限宏仍属 P3；P1 后续模块依次为 `Viewport`（文档↔视图矩阵）、选择/拖动、`TagStore` + 10 Hz `Simulator`、`StateRule` 运行视图；未执行任何发布动作 |

## 附录 C · P1 阶段二 Viewport + Dogfooding 双向闭环实测（2026-12-31）

| 项 | 实测结果 |
|---|---|
| 纯 Python 变换核心 | `src/pyside_hmi/core/viewport.py`：`ViewportTransform`（`view = doc*zoom + offset`）、`Viewport`（有界缩放/锚点缩放/适配/平移/居中/10% 缓冲带/视口裁剪/网格吸附/z 序命中测试），零 Qt 依赖 |
| pyside-orbit 视图态 | `src/pyside_hmi/runtime/viewport_store.py`：`@store("hmi:viewport")` 继承 `NovaStore`，11 叶子字段 + 3 `@computed`（`matrix`/`zoom_percent`/`visible_rect`），`@action` 受控写；几何计算全部委托 core，文档 `revision` 不变 |
| pyside-nova 画布侧 | `qml/Nova/HMI/Canvas/Viewport.qml` + `qmldir`（模块 `Nova.HMI.Canvas`）：`default property alias contentData` 注入图元，表面/网格色取 `NovaTheme`，过渡取 `NovaMotion.duration()`；零裸控件 / 零 hex |
| Python↔QML 一致性 | fit / pan / anchor / center / reset 5 场景 `toView`/`toDocument`/`visibleDocumentRect` 误差 <1e-5；`mapToItem` 层级变换 `(75.000, 50.000)` 与 Python `(75.000, 50.000)` 完全一致 |
| 性能实测 | 1000 图元视口裁剪 **1.33 ms**（保留 240，QML/Python 判定 0 不一致，门禁 ≤50 ms） |
| 门禁汇总 | `scripts/p1_verify_viewport.py` **13/13 PASS**；`scripts/p1_verify_viewport.py` 全量 `qmllint` 23 文件 0 诊断、QML 运行时 ERROR 0；`tests/` 单测 **32/32 OK**；P0 6/6、P1 document 6/6 零回归 |
| Dogfooding 反向打磨 | `docs/DOGFOODING_FEEDBACK.md` 登记 **F-01**（`pyside-orbit` 0.5.0 × PySide6 6.12.1：`object.__setattr__` 34 处阻塞 `NovaStore` 实例化；pyside-hmi 以局部条件垫片绕行、L1 零修改）与 **F-02**（工业安全色令牌归属边界建议）；pyside-nova 161 / `4e1ffe57aa1352d7` 与 a11y 161/161 零漂移 |
| 边界 / 待续 | QML 视口尺寸需由 `NovaResizeObserver` 回调 `set_view_size()` 同步（本轮离屏实测显式调用）；P1 下一步为选择/拖动、`TagStore` + 10 Hz `Simulator`、`StateRule` 运行视图；未执行任何发布动作 |

## 附录 D · P1 阶段三 选择/拖动 + 可逆命令栈落地实测（2026-12-31）

| 项 | 实测结果 |
|---|---|
| 可逆命令栈 | `src/pyside_hmi/core/commands.py`（纯 Python 零 Qt）：`Command` 抽象 + `GeometryPatchCommand`（最小几何补丁，150 ms 合并窗口内连续微调合并为单条撤销）/ `AddElementsCommand` / `RemoveElementsCommand` / `BatchCommand`；`CommandStack` 最大深度、Undo/Redo、结构化审计日志；失败命令不入栈 |
| 选择/拖动内核 | `src/pyside_hmi/core/selection.py`（零 Qt）：z 序点选、Shift/Ctrl 切换、框选、包围盒与 8 手柄、拖动预览（**零文档写入**）、8 手柄缩放（最小尺寸防翻折、等比、网格吸附）、6 种对齐、2 轴等距分布、Z-order、偏移复制与删除；全部写经 `CommandStack` |
| 智能吸附 | 网格兜底 + 边/中心/等距参考线三色语义（红 `NovaTheme.negative` = edge、蓝 `NovaTheme.info` = center、绿 `NovaTheme.positive` = spacing），承袭 Mini-Designer；1000 元素吸附 + 信号往返 **5.98 ms**（门禁 ≤50 ms） |
| pyside-orbit 视图态 | `src/pyside_hmi/runtime/selection_store.py`：`@store("hmi:selection")` 继承 `NovaStore`，11 叶子字段 + 2 `@computed`，`@action` 受控写；几何委托 core，`ViewportStore.selected_ids` 仅作只读镜像；`attach_overlay()` / `detach_overlay()` 完成 QML 信号桥接与退场；`violations_total=0` |
| pyside-nova / 自研图元复用 | `qml/Nova/HMI/Canvas/SelectionOverlay.qml` + `qmldir`：100% 以自研 `Hmi.HmiRect`/`Hmi.HmiLine` 绘制选框、8 手柄、三色参考线与拖动虚影；`NovaTheme` 令牌 5 处；零裸 Rectangle/Text/Layouts、零 hex；线宽与手柄按 zoom 反向补偿保持屏幕恒定尺寸 |
| 离屏实跑验收 | `scripts/p1_verify_selection.py` **13/13 PASS**：QML 6 信号 → `@action` 审计链、点选镜像与 8 手柄、预览零文档写入、提交一次命令 + Undo/Redo 精确还原、框选、SE 手柄缩放、1000 元素性能、qmllint 24 文件 0 诊断、运行时 ERROR 0 |
| 回归汇总 | `tests/` 单测 **45/45 OK**；P0 6/6、P1 document 6/6、P1 viewport 13/13 零回归；`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api-1.0.0.json` 21 / `485f322758ad` 零漂移 |
| Dogfooding 反向打磨 | 新增登记 **F-03**（`pyside-orbit` 0.5.0 `@action` 未暴露 Q_INVOKABLE；HMI 侧以 QML 信号 → Python `@action` 桥接绕行，保住审计链，L1 零修改） |
| 边界 / 待续 | 指针事件经 QML 信号桥接（F-03 上游修复后可直连）；`TagStore` + 10 Hz `Simulator`、`StateRule` 运行视图已于附录 E 收官；未执行任何 commit / tag / 发布 |

## 附录 E · P1 收官 TagStore + 10 Hz Simulator + StateRule 运行视图实测（2026-12-31）

| 项 | 实测结果 |
|---|---|
| L2 模拟器与标签核心 | `core/simulator.py`（sine / random / step / manual 四波形、可注入 rng 保证确定性、手动注入优先、质量码独立通道、帧合并「一帧每 tag 至多 1 样本」）；`core/tags.py`（`TagStore` 死区过滤、质量码传播、`scale` 工程值、变更集与命令写），均零 Qt 依赖 |
| 白名单 AST 与规则引擎 | `core/expression.py`（`ast.parse` + 节点白名单，显式拒绝 Call/Attribute/Subscript/Lambda/推导式/IfExp/f-string/海象，禁止记号复核，引用变量提取）；`core/state_rules.py`（规则编译、priority 升序合并、绑定解析、`resolved_props`、报警条件求值、坏质量码护栏、诊断） |
| L4/L5 视图态与时钟 | `runtime/tag_store.py`（`@store("hmi:tags")`，12 字段 + 2 `@computed`）、`runtime/runtime_view_store.py`（`@store("hmi:runtime")`，12 字段 + 3 `@computed`）、`runtime/simulator_clock.py`（`QTimer` 按 `poll_hz` 10 Hz 驱动，`pump(n)` 离屏确定性推进且与定时器共用同一 `_on_timeout`）；一次 tick 仅一次 `patch`，10 Hz 采样合并为 10 Hz 渲染帧 |
| QML 运行视图 | `qml/Nova/HMI/Canvas/RuntimeSurface.qml` + `qmldir`/`qrc`/`resources_rc.py`：元素模型来自 `view.element_ids`、属性来自 `view.resolved`、实时值来自 `tags.values`，**业务 QML 0 行**；100% 复用自研 `HmiRect`/`HmiText` 与 `NovaTheme`/`HmiSafetyPalette` 令牌；零裸控件、零 hex |
| 契约账实校准 | ① 方案 §6.3 样例用博途式 `&&`/`||`/`!`，Python AST 只接受 and/or/not → 加入**词法归一化**（跳过字符串字面量，非任意替换）；② `random` 默认 `step=1.0` 在小量程（4.0~4.35 V）会退化为阶跃 → 步长按量程 1/4 自适应约束；③ 质量码 bad/uncertain 的规则本帧不命中，避免坏数据误触发动画 |
| 离屏实跑验收 | `scripts/p1_verify_runtime.py` **21/21 PASS**：四态安全色 ↔ `NovaTheme` 令牌一致；10 Hz 时钟 20 帧 → `@action=20`、`doc.revision` 恒定；死区抑制生效；`patch` 后 QML `statusText`/`tagValue` 实时刷新；规则优先级 `4.4→fault / 4.25→warning+报警 / 4.1→normal`；质量码降级文字转红且 hits=0；`qmllint` 25 文件 0 诊断、运行时 ERROR 0 |
| 性能实测 | 100 帧 10 Hz 刷新 **73.4 ms = 0.73 ms/帧**（门禁 5 ms/帧）；`pyside-orbit` 两 store `violations_total=0` |
| 回归汇总 | `tests/` 单测 **69/69 OK**（新增 `test_runtime_core.py` 24 例）；P0 6/6、P1 document 6/6、P1 viewport 13/13、P1 selection 13/13 全绿；`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api-1.0.0.json` 21 / `485f322758ad` 零漂移 |
| 边界 / 待续 | **P1 垂直切片收官**：JSON 配置复刻 1# 电解槽、业务 QML 0 行、10 Hz 驱动数值/颜色/状态正确已实测。受限宏 AST 解释器与完整报警引擎仍属 P3，Modbus/MQTT/OPC UA 适配器与 RBAC 属 P4，2000 图元帧率 / 24 h soak 属 P5；QML 视口尺寸仍需 `NovaResizeObserver` 回写；未执行任何 commit / tag / 发布 |

## 附录 F · P2 阶段一 图元库拖拽 + 属性检查器实测（2026-12-31）

| 项 | 实测结果 |
|---|---|
| L2 图元库内核 | `core/library.py`（纯 Python 零 Qt）：`SymbolLibrary` 由 `SymbolRegistry` 单向派生目录，中文/拼音首字母/英文/标签 AND 模糊检索（内置轻量 CJK 首字母表，best-effort 无第三方依赖）、分类/层级/收藏/最近使用；`LibraryDropController.plan()` 输出 `DropPlan`（中心对齐落点、网格吸附、画布边界钳制、ID 去冲突、Z 序、`maxInstances`/单屏预算校验），**规划阶段零文档写入** |
| L2 检查器内核 | `core/inspector.py`：`InspectorController.describe()` 由清单 + 元素单向派生六大分组（常规/几何/外观/动画/事件/权限）与字段元信息（类型/单位/枚举/只读/绑定槽/来源组）；`set_field()` / `set_binding()` 做类型归一、颜色令牌拒绝裸 hex、只读与非法槽拒绝 |
| 可逆命令扩展 | `core/commands.py` 追加 `PropertyPatchCommand`（`MISSING` 哨兵支持清除属性、150 ms 合并窗口）、`BindingPatchCommand`、`SecurityPatchCommand`；全部为最小补丁，与拖入/选择共用**同一 CommandStack** |
| pyside-orbit 视图态 | `runtime/library_store.py`（`@store("hmi:library")`，15 叶子 + 2 `@computed`，`attach_panel()` 桥接 9 个 QML 信号）、`runtime/inspector_store.py`（`@store("hmi:inspector")`，14 叶子 + 2 `@computed`，桥接 4 个信号，并以 `NovaStore.subscribe` 订阅 `selected_ids` 实现选中即联动）；两 store `violations_total=0` |
| pyside-nova / 自研图元复用 | `qml/Nova/HMI/Studio/` 新模块：`qmldir` + `SymbolLibraryPanel.qml` / `PropertyInspector.qml` / `DropGhost.qml`；`NovaTheme` 令牌 24 处、`Nova.Controls.NovaInput`/`NovaSelect` 4 处、自研 `HmiRect`/`HmiText` 32 处；零裸控件、零 hex；`resources.qrc` + `resources_rc.py` 重编 |
| 交互闭环 | QML 面板信号 → Python `@action` 受控写 → L2 规划/字段内核 → 共享 `CommandStack` → `NovaStore` 单向绑定 → QML 卡片/分组/虚影刷新；跨面板坐标经 `mapToItem(Viewport)` 映射为视图坐标，再由 `ViewportStore.to_document()` 转文档坐标，实测 `mappedX=500.0` → 落点 `(420,220)` |
| 离屏实跑验收 | `scripts/p2_verify_library_inspector.py` **24/24 PASS**：拼音检索 21→1、层级筛选 21→8、收藏、拖拽虚影、提交一次命令 + 选中即联动（6 分组 / 24 字段）、字段编辑、绑定槽、裸 hex 即时诊断、撤销/重做精确还原、全量撤销/重做与快照一致、取消拖拽零写入、双击画布中心放置、1000 元素规划性能、双 store 零违规、attach/detach 无残影、qmllint 28 文件 0 诊断、运行时 ERROR 0 |
| 性能实测 | 1000 元素拖放规划 + 信号往返 **1.09 ms**（门禁 ≤50 ms）；全量单测 **91/91 OK**（新增 `tests/test_p2_library_inspector.py` 22 例） |
| 回归与冻结面 | P0 6/6、P1 document 6/6、P1 viewport 13/13、P1 selection 13/13、P1 runtime 21/21 全绿；`pyside-nova` 161 / `4e1ffe57aa1352d7`、a11y 161/161、`hmi-api` 21 / `485f322758ad` 零漂移 |
| Dogfooding 反向打磨 | 新增登记 **F-04**（`pyside-orbit` 0.5.0 叶子字段 `fields` 与其内部只读 `_fields` property 冲突；纯 orbit 最小复现坐实，HMI 侧改名 `field_list` 绕行，L1 零修改）；F-01/F-03 绕行继续有效 |
| 边界 / 待续 | **P2 尚未收官**：本轮交付「图元库拖拽 + 属性检查器」两项；P2 余下的图层树、多画面标签、快捷键全覆盖（`Ctrl+K`/`G`/`Space`/`Ctrl+D` 等）与「从空白工程拖出完整电解槽画面」端到端验收属后续。8 手柄缩放、吸附/对齐分布、CommandStack Undo/Redo 已于 P1 阶段三交付并回归通过；未执行任何 commit / tag / 发布 |

## 附录 G · P2 阶段二 图层树 + 多画面标签实测（2026-12-31；用户口语称「P3」）

> **阶段账实校准**：本批交付物为 §8 路线图中 **P2 设计器核心**的余项「图层树、多画面标签」（按推进节奏称 P2 阶段二，用户在对话中称「接着做 P3」）。§8 的 **P3「博途级工程」**（母版继承、Type/Instance 同步 UI、变量表/连接、报警引擎、动作管线、`.nhmpack`、Validator/问题面板、一致性检查）**本轮未启动**，不改写阶段表、不宣称 P3 收官。

| 项 | 实测结果 |
|---|---|
| L2 文档模型扩展 | `ScreenElement` 增 3 个可选元数据 `name`/`visible`/`locked`（默认态不序列化，既有工程 `to_dict` 零漂移）；`schemas/hmi-schema-1.0.0.json` 同步；`ProjectDocument` 增 `set_element_meta` / `insert_screen` / `patch_screen` / `move_screen` / `screen_references` 显式 API；`SelectionController` 过滤隐藏/锁定图元，使图层显隐/锁定在画布产生真实语义闭环 |
| L2 图层树内核 | `core/layers.py`：`LayerTree` 由文档 + 清单**单向派生**（z 降序顶层在上、kind/category 分组统计、中文/拼音首字母/英文/类型/ID 多词 AND 检索）；`LayerController` 把重命名/显隐/锁定/Z 序重排/删除翻译为最小补丁命令，规划派生零文档写入 |
| L2 多画面内核 | `core/screens.py`：`ScreenTabCatalog` 单向投影标签（数组顺序即标签顺序，当前画面真相仍归 `ViewportStore.active_screen`）；`ScreenTabController` 支持新建/复制/关闭/重命名/改类型/排序、ID 与元素 ID 去冲突、**关闭引用护栏**（母版/导航/弹窗引用未清理时拒绝并给出定位） |
| 可逆命令扩展 | `core/commands.py` 追加 `ElementMetaPatchCommand`、`ScreenAddCommand`、`ScreenRemoveCommand`、`ScreenPatchCommand`、`ScreenMoveCommand`；均为最小补丁，与拖放/选择/检查器共用**同一 CommandStack** |
| pyside-orbit 视图态 | `runtime/layer_store.py`（`@store("hmi:layers")`，订阅 `selected_ids` + `active_screen` 双联动，桥接 10 个 QML 信号）、`runtime/screen_tabs_store.py`（`@store("hmi:screens")`，切屏编排回写视口→清选中→联动检查器/图层树/运行视图，桥接 9 个信号）；两 store `violations_total=0` |
| pyside-nova / 自研图元复用 | `qml/Nova/HMI/Studio/` 增 `LayerTreePanel.qml` / `ScreenTabBar.qml` + qmldir/qrc 重编（33 项逐文件一致）；Studio 5 组件静态扫描：`NovaTheme` 令牌 44 处、`Nova.Controls` 输入控件 8 处、自研 `HmiRect`/`HmiText` 76 处，裸控件 0、裸 hex 0 |
| 交互闭环 | QML 面板信号 → Python `@action` 受控写 → L2 领域内核 → 共享 CommandStack → `NovaStore` 单向绑定 → QML 节点行/标签刷新；切屏联动 5 处视图态一致；显隐/锁定即时裁剪画布选中集与检查器 |
| 离屏实跑验收 | `scripts/p3_verify_layers_screens.py` **29/29 PASS**：节点 5 / 标签 3 绑定、10+9 信号桥接、拼音检索、分类分组、选中联动、显隐/锁定/重命名/Z 序、删除+撤销重做、新建+切屏编排、复制、关闭护栏（母版被 2 处引用→拒绝）、重命名/类型/排序、全量撤销重做快照一致、双 store 零违规、attach/detach 无残影、qmllint 30 文件 0 诊断、运行时 ERROR 0 |
| 性能实测 | 1000 元素 **L2 图层派生（含检索）16.28 ms**（门禁 ≤50 ms）；`qmllint` 30 文件 0 诊断；`hmi-api` 21 / `485f322758ad` 零漂移 |
| 回归与冻结面 | 全量单测 **105/105 OK**（新增 `tests/test_p3_layers_screens.py` 14 例）；P0 6/6、P1 document 6/6、viewport 13/13、selection 13/13、runtime 21/21、P2 阶段一 24/24 全绿；`pyside-nova` 161 / `4e1ffe57aa1352d7`、a11y 161/161 零漂移 |
| Dogfooding 反向打磨 | 新增登记 **F-05**（`pyside-orbit` 0.5.0 `auto_properties` 以 `_<leaf>` 作私有存储，覆盖同名业务方法；纯 orbit 最小复现坐实，HMI 侧改名 `_active_screen_id` 绕行，L1 零修改）；F-01/F-03/F-04 绕行继续有效 |
| 账实校准留痕 | 门禁首跑暴露 2 处：① `NovaSelect.modelValue` 绑定切屏时误触发 `tabKindChanged`，反向污染命令栈与快照 → QML 侧加「仅与当前画面类型不同才上报意图」守卫；② 1000 行 QML delegate 全量实例化 **2708.10 ms**，与 L2 派生门禁不同口径 → 拆为「L2 派生 ≤50 ms」与「QML 全量行实例化成本如实记录（P5 虚拟化优化项）」两项，未虚报达标 |
| 边界 / 待续 | **P2 尚未收官**：快捷键全覆盖（`Ctrl+K`/`G`/`Space`/`Ctrl+D` 等）与「从空白工程拖出完整电解槽画面」端到端验收仍属后续；QML 1000 行全量实例化 2708 ms 需 P5 虚拟化/对象池优化；§8 的 P3 博途级工程未启动；未执行任何 commit / tag / 发布 |
