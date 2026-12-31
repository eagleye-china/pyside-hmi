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
| 边界 / 待续 | 本行系 P2 阶段二当时的进度快照；**快捷键全覆盖与端到端验收已于附录 H 收官**，以附录 H 为准。QML 1000 行全量实例化 2708 ms 需 P5 虚拟化/对象池优化；§8 的 P3 博途级工程未启动；未执行任何 commit / tag / 发布 |

## 附录 H · P2 收官 快捷键全覆盖 + 端到端验收实测（2026-12-31）

> **阶段账实校准**：本批交付物为 §8 路线图 **P2 设计器核心**的最后两项「快捷键全覆盖」与
> 「从空白拖出电解槽画面并保存/重载一致；Ctrl+Z/Y 100% 可逆」。至此 **P2 出口条件全部实测收官**。
> §8 的 **P3「博途级工程」**（母版继承、Type/Instance 同步 UI、变量表/连接、报警引擎、
> 动作管线、`.nhmpack`、Validator/问题面板、一致性检查）**本轮未启动**，不改写阶段表。

| 项 | 实测结果 |
|---|---|
| L2 快捷键内核 | `core/shortcuts.py`（纯 Python 零 Qt）：`KeyCombo`/`parse_chord`/`parse_sequence` 规范化与别名（`↑`→`Up`、`Cmd`→`Meta`、`Ctrl+Plus`→`Ctrl+=`）；`StudioAction` + `ACTION_CATALOG` **62 动作 / 8 分组**，覆盖当前已实现的全部菜单与工具条动作；`ShortcutMap` 构造期**冲突硬失败**与序列/前缀解析；`CommandPalette` 中文/拼音首字母/英文/分类/快捷键 AND 模糊检索 + 最近使用置顶；`ShortcutController` 多段 chord 累积、`when` 上下文守卫（9 类）与诊断 |
| 快捷键覆盖 | **36 组 chord 绑定 + 2 种指针手势**；§6.1 明确列举的 `Ctrl+K`/`G`/`Space+拖拽`/`Ctrl+滚轮`/`↑↓←→`/`Tab`/`Ctrl+D`/`Ctrl+Z`/`Ctrl+Y`/`F5` 全部落地，门禁对 25 组按键逐一实测；`Ctrl+Shift+Z` 备用重做、`Ctrl+N`/`Ctrl+W`/`Ctrl+Tab`/`Ctrl+1`/`F1`/`F7` 等扩展快捷键同步落地 |
| L4/L5 视图态与分发 | `runtime/shortcut_store.py`（`@store("hmi:shortcuts")`，10 叶子 + 2 `@computed`，`subscribe` 选中/画面/模式双联动）；`_DISPATCH` **45 个 target** 与目录一一对应，所有动作经其它面板 store 的 `@action` 受控写 → 共享 `CommandStack`；`bind` 注入全套 7 个 store；`when` 守卫、recent/last_action/message 留痕、撤销后视口回写编排 |
| QML 组件 | `qml/Nova/HMI/Studio/` 增 `StudioShortcutHandler.qml`（`Keys.onPressed` → 规范化 combo 信号、Space 平移态、Ctrl+滚轮锚点缩放、`emitKey/emitZoom/emitPan` 注入口）与 `CommandPalette.qml`（`NovaInput` 检索 + 结果行/快捷键徽标/可用态/最近使用）；qmldir/qrc 重编（**35 项逐文件一致**）；全量静态扫描：Studio 7 组件 `NovaTheme` 令牌 57 处、`Nova.Controls` 9 处、自研图元 92 处，裸控件 0 / 裸 hex 0 |
| 交互闭环 | QML 键盘/面板信号 → `@action` → L2 解析/检索 → 跨 store 分发 → 共享 CommandStack 最小补丁 → `NovaStore` 单向绑定 → QML 刷新；7 组件全信号桥接 **6+9+4+10+9**，指针手势经 handler 信号接入 `@action` |
| 端到端验收 | `scripts/p2_verify_shortcuts_e2e.py` **44/44 PASS**：从空白工程（1 空画面）经命令面板 + **5 次完整拖放链路**（begin/update/commit）+ 检查器 29 次字段/绑定提交，重建的 `cell_1` 画面与 `cell_1_full.json` 参考画面 **5/5 元素几何/props/bindings 逐项一致**；25 组快捷键与 2 手势逐一实测；`Ctrl+S` 保存/重载一致；**全量 Ctrl+Z（40 条命令）回到空白工程、全量 Ctrl+Y 回到最终快照，100% 可逆** |
| 门禁汇总 | 全量单测 **121/121 OK**（新增 `tests/test_p2_shortcuts.py` 16 例）；八套离屏门禁全绿（P0 6/6、P1 document 6/6、viewport 13/13、selection 13/13、runtime 21/21、P2 阶段一 24/24、P2 阶段二 29/29、P2 收官 44/44）；`qmllint` **32 文件 0 诊断**、QML 运行时 ERROR 0；62 动作全目录分发可达零硬失败 |
| 性能实测 | 全量 Ctrl+Z **390.3 ms** / Ctrl+Y **326.9 ms**（40 条最小补丁命令，含各面板视图态联动）；62 动作全目录分发 **1667.3 ms**（含每次 62 结果重算，非 P5 帧率口径，如实记录） |
| 回归与冻结面 | `pyside-nova` 161 / `4e1ffe57aa1352d7`、a11y 161/161、`hmi-api` 21 / `485f322758ad` 零漂移；`compileall` OK；7 个 store `violations_total=0`，`attach/detach` 退场无残影 |
| Dogfooding 反向打磨 | **本轮未发现新上游缺陷**，F-01/F-03/F-04/F-05 绕行继续有效；L1 源码零修改。自研 L2 打磨：补全 `core/library.py` 轻量 CJK 首字母表约 20 个动作常用字（`cx`→撤销、`mlmb`→命令面板、`kjj`→快捷键速查可检索） |
| 账实校准留痕 | ① 门禁首跑 `align_element` 未先选中目标元素，检查器「选中即联动」使编辑误落最后一个选中图元 → 对齐每个元素前经 `SelectionStore.select` 选中，修复后 5/5 语义一致；② 撤销「新建画面」后 `viewport.active_screen` 悬空，后续 `screen.*` 动作报「画面不存在」→ `_after_stack` 由 `ScreenTabsStore.refresh()` 解析有效落位并回写视口；③ QML `signal queryChanged` 与只读属性自动变更信号重名（qmllint 未捕获、引擎报 `Duplicate signal name`）→ 改名 `paletteQueryChanged`；④ 命令面板结果收缩时 delegate 销毁期绑定重算越界 → 加完整默认 `entry`，运行时 ERROR 0；⑤ `Ctrl+Tab` 循环切回首画面属预期，断言口径改为「active 变化」，未虚报缺陷 |
| 边界 / 待续 | **P2 设计器核心收官**：图元库拖拽、8 手柄缩放、吸附/对齐分布、图层树、属性检查器、CommandStack Undo/Redo、多画面标签、快捷键全覆盖、空白工程端到端验收均已实测。§8 的 **P3 博途级工程未启动**；QML 1000 行全量实例化 2708 ms 与 2000 图元帧率 / 24 h soak 属 P5 产业化性能；未执行任何 commit / tag / 发布。**本行系 P2 收官当时的进度快照；P5 虚拟化第一刀已于附录 I 落地，以附录 I 为准** |

## 附录 I · P5 虚拟化性能优化第一刀实测（2026-12-31）

> **阶段账实校准**：本批交付物为 §8 路线图 **P5「产业化性能」的虚拟化第一刀**（行窗口化 + 视口裁剪/缓冲带 + 对象池/帧预算 + `NovaResizeObserver` 尺寸回写），**不是 P5 全阶段收官**：C++ QSG 可选渲染、管道路由、历史趋势、模板市场、精简 Runtime 打包均未启动；§8 P5 的「2000 图元缩放/拖拽 ≥30 fps」「24 h soak 内存漂移 <5%」「三主题视觉基线通过」尚未在带渲染帧的环境实测，按 §9.6 口径不宣称达标。§8 阶段表与 §9 边界条款均未改写。

| 项 | 实测结果 |
|---|---|
| L2 虚拟化内核 | `core/virtualization.py`（纯 Python 零 Qt）：`VirtualWindow`（`core_rows + 2*overscan_rows` 容量、10% 缓冲带、**滞回阈值滑动**、`ensure_visible`）、`WindowSlice`、`ObjectPool`（数据槽复用率统计）、`FrameStats`（p50/p95/p99 与 16.7 ms 预算判定）、`cull_rects` / `cull_ratio`（委托 `Rect.intersects`）；几何与分位数算法不复制领域语义 |
| L4 视图态 | `runtime/layer_store.py` 增 6 个窗口叶子 + 3 个 `@computed`（`window_nodes` / `window_offset` / `instantiated`）与 `scroll_to` / `set_viewport` / `set_row_stride` / `set_overscan` / `ensure_visible` 受控写；新增 `@store("hmi:virtualization")` 的 `VirtualizationStore`（裁剪编排、对象池、帧预算、`set_view_size` 回写）；`attach_scroll()` 增量桥接保持 `attach_panel` 10 信号基线不变 |
| QML 接线 | `LayerTreePanel.qml` 行 `Repeater` 由全量 `nodes` 改为 `window_count` + `window_start` 绝对索引模型（窗口滑动只重算 delegate 绑定，整数模型不换）；加 `layerScrolled` 滚动意图采集；`RuntimeSurface.qml` 可选绑定 `virtualization.visible_ids` / `visible_indices`（未绑定退化为全量，存量兼容）；`Viewport.qml` 以 `observeResize` 开关挂 `Nova.Controls.NovaResizeObserver`，闭环附录 C 遗留的 `set_view_size()` 回写边界 |
| 性能实测（行窗口化） | 1000 行 `layers.refresh()` 由附录 G 基线 **2708.10 ms → 60.95 ms（44.4×）**；`window_count=17`（`core=13 + 2×overscan=2`），全量节点 1005、QML 行 17；窗口投影与 L2 `VirtualWindow`、Python/QML 首行三项一致；小滚动不滑动窗口，大滚动/`ensure_visible`/检索过滤/`overscan` 配置后窗口语义均实测 |
| 性能实测（视口裁剪） | 2000 图元 `cull` **41.80 ms**（≤50 ms），可见矩形 `640×480` + 10% 缓冲带下 `kept=185`（保留率 0.0925）；L2 `cull_rects` / `ViewportStore.cull` / `VirtualizationStore.visible_ids` **三方逐 ID 一致**；`visible_indices` 与全量索引一致；视口平移后重新裁剪 185→224 且 QML 同步刷新 |
| 对象池 / 帧预算 | 8 个数据槽 10 帧：`created=8`、`reused=72`、复用率 **0.900**、`peak=8`；100 帧含 4 帧 40 ms → `p95=1.00 ms`、`frame_ok=True`；再 100 帧含 20 帧 40 ms → `p95=40.00 ms`、`frame_ok=False`、`budget_hits=24`，退化可证伪 |
| 尺寸回写 | `NovaResizeObserver` 首次尺寸变化仅记基线、第二次触发 `resize(w,h)`；桥接 `@action set_view_size` 后 `viewport 420×300`、store 同步、重裁剪 `kept=99`；非法尺寸给出诊断且不污染视口 |
| 离屏门禁 | `scripts/p5_verify_virtualization.py` **33/33 PASS**：八套既有门禁 + 全量单测 + `compileall` 全绿；`tests/test_p5_virtualization.py` 28 例，全量单测 **149/149 OK**；`qmllint` **32 文件 0 诊断**、QML 运行时 ERROR 0、8 store `violations_total=0`、`attach/detach` 无残影、`@action` 审计链 240 动作 |
| Dogfooding 正向复用 | Studio + Canvas 10 组件静态扫描：`NovaTheme` 令牌 74 处、自研 `HmiRect`/`HmiText` 104 处、`Nova.Controls` 9 处、`NovaResizeObserver` 1 处，裸控件 0 / 裸 hex 0；qrc 35 项 + `pyside6-rcc` 重编逐字节一致；`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api` 21 / `485f322758ad` 零漂移 |
| 账实校准留痕 | 门禁首跑暴露 4 处：① 门禁脚本直接写 `virt.cull_margin` 触发 `non_action_writes` 违规 → 删除该行后双 store 违规 0；② rcc 资源名编码在十六进制 `qt_resource_names` 段，明文匹配产生 28 项假阳性 → 改为同工具链重编逐字节比较；③ 帧预算累计样本口径把前批超预算帧带入 p95 → 改为「先达标后退化」两段；④ 离屏无渲染帧、`findChildren(QObject)` 恒 88，delegate 实体不实例化 → **不以 QML 对象数作证据**，改以「模型规模 + refresh/cull 耗时」为可证伪口径并在门禁输出明示边界 |
| 边界 / 待续 | **P5 虚拟化第一刀落地**：§6.2 的窗口化/裁剪/对象池/帧预算与附录 C 的 `NovaResizeObserver` 回写均已实测。§8 P5 全阶段未收官；2000 图元 ≥30 fps、10 Hz 帧时间 p95、24 h soak、三主题视觉基线、C++ QSG 可选渲染、真实渲染帧 delegate 计数需 GUI 渲染帧实测；`RuntimeSurface` 仍为配置驱动的示意网格布局（按绝对索引排布，非文档几何定位）；§8 的 P3 博途级工程未启动；未执行任何 commit / tag / 发布。**本行系 P5 虚拟化第一刀当时的进度快照；带渲染帧实测已由附录 J 闭环，P3 单垂直切片已由附录 K 启动，以附录 J / K 为准** |

## 附录 J · 带渲染帧的帧率与 24 h soak 实测（2026-12-31）

> **口径突破**：附录 I 的八套离屏门禁以 `QQmlComponent.create()` + `processEvents()` 加载 QML，不启动 Qt 渲染循环，QML `Repeater` delegate 实体不实例化（`findChildren(QObject)` 恒为常量），故按 §9.6 未宣称 2000 图元帧率达标。本轮新增 `scripts/render_frame_harness.py`，以 `QQuickView.show()` + `QGuiApplication.processEvents()` 在 `QT_QPA_PLATFORM=offscreen` / `QT_QUICK_BACKEND=software` 下启动**真实 Qt Quick 渲染循环**，以 `QQuickWindow.grabWindow()` 强制同步渲染帧；delegate 实例化由 QML 侧 `Component.onCompleted` 精确计数，帧耗时取 `grabWindow()` 墙钟时间。
>
> **边界（不虚报）**：software 后端 + offscreen 平台、无 GPU / 无窗口合成器 / 无真实显示刷新率；折算 fps 为场景图 CPU 渲染成本倒数，仅作同环境可复现的相对证据，不等同于生产 GPU 帧率；三主题视觉基线与真实 GPU 帧率仍未实测。

| 项 | 实测结果 |
|---|---|
| 新增门禁 | `scripts/check_perf.py`（§8 统一门禁命令集）**14/14 PASS**、`scripts/check_soak.py` **12/12 PASS**；共享 `scripts/render_frame_harness.py`（`RenderFrameHarness` / `frame_stats` / `rss_bytes` / `gc_baseline`） |
| 真实渲染循环证据 | `isExposed=True`、首帧 `175.11 ms`（含 delegate 实例化/场景图构建）、`grabWindow()` 返回 `1200×720` 非空图像；2000 图元下窗口化 `rowCount=17`、全量节点 2005；`Component.onCompleted` 计数 17 行 → `created=17`，1000 行 → 累计 `1017`（累计口径，含首轮 17） |
| delegate 实例化成本 | 窗口化 17 行首帧 `1.36 ms` vs 全量 1000 行 `31.23 ms`（**23.0×**）；全量 1000 delegate 稳态帧 `p50=0.108 ms`。附录 I 遗留的「真实渲染帧 delegate 计数」边界由此闭环 |
| 2000 图元缩放/拖拽 | 60 帧交替 `zoom_at` / `pan_by` + 手势前后各一次裁剪：`p50=1.396 ms → 716 fps`、`p95=2.212 ms`、`p99=2.338 ms`、`max=2.358 ms`、**超预算帧 0/60**；≥30 fps 与 p95 ≤16.7 ms 两项量化目标在 software 渲染帧口径下实测达标 |
| 10 Hz 数据刷新 | 100 帧（每帧 `tags.tick(0.1)` + `view.refresh()` + 渲染帧）：`p50=2.209 ms`、`p95=3.310 ms`、`p99=3.519 ms`、**超预算 0/100**，p95 ≤16.7 ms 达标 |
| 分位数单一事实源 | `core.virtualization.FrameStats`（线性插值 percentile）与 harness `frame_stats` 同源：`L2 p95=2.212 ms` ≡ `harness p95=2.212 ms`；修正了 harness 首版 nearest-rank 口径微差，并按 `diagnostics()` 的 `round(4)` 输出将断言容差校准为 `5e-4`（连续 3 次复跑 0 FAIL，消除环境负载下的偶发假失败） |
| **裁剪节流必要性（反向证据）** | 违反 §6.2「拖拽只更新合成层」在**每帧同时**执行视图变换 + `virt.cull()`：12 帧 `p95=178.36 ms`、超预算 3/12；节流后 `p95=2.212 ms`。分离变量实测：单独 zoom 或 cull 均 ~2 ms，重帧源自二者叠加触发 `visible_ids` 模型重建。**结论：裁剪必须节流，不可每拖拽帧执行**；该证据作为设计约束留痕，不作达标判定 |
| 24 h soak 加速等效 | **`SOAK_EQUIV_SECONDS=86400`**、1200 迭代 × 72 s/迭代、10 tick/迭代、合帧压缩比 72:1、原始采样等效 864000 次；墙钟 **76.4 s**、加速 **1131×**。**明确标注为累计操作负载次数等效的加速压力测试，非 24 h 墙钟挂机**，不覆盖时间相关定时器漂移与 OS 级内存碎片演化 |
| soak 内存漂移 | GC 后基线 `175.46 MB`，末段 `176.15 MB` → **漂移 0.393%**、峰值漂移 0.797%（阈值 5%）；首段 `176.64 MB` → 末段 `176.15 MB` 无单调增长；`tracemalloc` 漂移 10.4%、GC 对象漂移 0.623%；**QML 对象数基线/最大/末值 = 115/115/115**，渲染帧 delegate 无泄漏 |
| soak 可证伪 | 人为保留 80 MB 引用 → 漂移 **46.17% ≥5% 被检出**；释放后回落 **0.394%**，判定非偶发；对象池复用率 0.999、5 store 违规 0 |
| 治理门禁 | `qmllint` 33 文件 0 诊断、QML 运行时 ERROR 0、`render_frame_harness` 期间各 store `violations_total=0`；`check_perf` 与 `check_soak` 均纳入 `p3_verify_engineering.py` 回归清单 |
| 边界 / 待续 | **§6.2 的 2000 图元 ≥30 fps、10 Hz 帧时间 p95、24 h soak 漂移、真实渲染帧 delegate 计数已在带渲染帧环境实测**（software 口径），附录 I 相应「需 GUI 渲染帧实测」边界闭环。仍未达标/未测：三主题视觉基线、真实 GPU 生产帧率、24 h 墙钟挂机；§8 P5 全阶段（C++ QSG、管道路由、历史趋势、模板市场）未收官 |

## 附录 K · P3 博途级工程单垂直切片实测（2026-12-31）

> **阶段账实校准**：本批为 §8 **P3「博途级工程」按 §9.3「先用 P3 单垂直切片验证」** 的首个切片，**不是 P3 全阶段收官**：受限宏（`popup`/`macro`）、完整母版继承 UI、变量表/连接编辑器、报警确认历史仍属后续切片。§8 阶段表与 §9 边界条款均未改写。

| 项 | 实测结果 |
|---|---|
| L2 内核 | `core/engineering.py`（纯 Python 零 Qt）：`MasterInheritance`（继承链/环检测/继承元素只读投影/`snapshot`+`sync` 增量同步）、`TypeInstanceDiff`（`preview`/`follow` 委托 `SymbolRegistry.diff_instance`/`sync_instance`，`SymbolSyncCommand` 经 `CommandStack` 可逆）、`AlarmEngine`（离散/模拟量，条件委托 `ExpressionCompiler.evaluate_bool`，质量码 bad/uncertain 抑制）、`ActionPipeline`（navigate/setTag 校验与执行，二次确认与 `writeRole` 不可关闭）、`EngineeringValidator`（聚合 `ProjectDocument.validate()` + 工程检查，输出可定位到元素的 `Problem`）、`Problem` 摘要；`core/nhmpack.py`（zip + manifest + SHA-256，解包做路径穿越/条目数/大小上限/逐条目哈希校验） |
| L4 视图态 | 新增 `@store("hmi:engineering")` 的 `runtime/engineering_store.py`：18 个叶子 + `@computed("problems","query") visible_problems` / `@computed("error_count","problem_count") gate`；`bind`/`refresh`/`set_query`/`preview_type`/`follow_type`/`sync_master`/`evaluate_alarms`/`pack`/`inspect_pack`/`run_actions` 受控写；`attach_panel` 桥接 4 个 QML 意图信号（F-03 绕行）；`_resolve_target` 支持「空 target 视为库类型版本升级」意图 |
| QML | `Nova.HMI.Studio/ProblemPanel.qml`：问题列表（`@computed visible_problems`）、摘要与 gate、母版链、类型差异/报警/变量/连接/画面计数、工程包指纹、筛选与「重新检查 / 同步母版 / 类型差异预览」意图按钮；100% `NovaTheme` 令牌 + `Nova.Controls.NovaInput` + 自研 `Nova.HMI.Symbols`，裸控件 0 / 裸 hex 0；`qmldir` / `resources.qrc`（**36 项**）/ `resources_rc.py` 同步，`pyside6-rcc` 重编逐字节一致 |
| §8 P3 验收①「改库类型版本后实例差异预览与跟随正确」 | 面板 `typePreviewRequested` → `preview_type` 得 `1.1.0` 差异（`changed=['bold','fontSize','text']`）且**不写文档**（版本仍 `1.0.0`）；`follow_type` 经 `SymbolSyncCommand` 更新至 `1.1.0`、栈深 1；`Ctrl+Z` 撤销后版本回 `1.0.0` 且 `to_dict()` 与参考工程逐项一致（快照零漂移） |
| §8 P3 验收②「地址冲突/未绑定/表达式错可定位到元素」 | 注入 `cell_gauge.bindings.value="unknown_var"` → `BINDING_TAG_MISSING` 问题 `screen=cell_1`、`element=cell_gauge`，面板 gate `clean→blocked`；`@computed` 过滤命中 1 项与 QML `visibleCount` 一致；修复后 `problemRefreshRequested` → gate 回 `clean` |
| 母版 / 报警 / 动作 / 工程包 | 母版增 1 元素 → `sync` 报 `added=['master_badge']`、影响 `['cell_1']`，面板同步意图信号刷新诊断；报警 analog+discrete 命中 2 条（优先级 5/2），`quality=bad` 本帧抑制 `high_voltage`；动作管线参考工程 0 问题，`operator` 写 `engineer` 权限被拒；`.nhmpack` 往返 `to_dict()` 一致、SHA `0a2b277c404d`、包 2027 B，ZIP `../evil.txt` 路径穿越被拦截 |
| 离屏门禁 | `scripts/p3_verify_engineering.py` **31/31 PASS**（修复 1 处 QML `QJSValue` 参数类型守卫后复跑全绿）；`tests/test_p3_engineering.py` **22 例**，全量单测 **171/171 OK**；11 套门禁（八套既有 + `p5_verify_virtualization` + `check_perf` + `check_soak`）+ `compileall` 全绿；`qmllint` 33 文件 0 诊断、QML ERROR 0、`EngineeringStore` `violations_total=0`、`@action` 审计链 12 动作、`attach/detach` 无残影 |
| Dogfooding 正向复用 | Studio + Canvas 11 组件静态扫描：`NovaTheme` 令牌 84 处、自研图元 125 处、`Nova.Controls` 10 处、`NovaResizeObserver` 1 处，裸控件 0 / 裸 hex 0；`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api` 21 / `485f322758ad` 零漂移；L2 内核复用 `document.py` 常量（`ACTION_KINDS` / `SECURITY_ROLES`）与 `SymbolRegistry` / `ExpressionCompiler`，不复制领域算法 |
| 账实校准留痕 | ① `engineering.py` 首版自定义 `ACTION_KINDS`/角色等级与 `document.py` 契约不一致 → 改为复用 `ACTION_KINDS`/`SECURITY_ROLES` 单一事实源，`popup`/`macro` 归受限宏后续切片；② `SymbolSyncCommand` 的 `before` 快照经 `to_symbol_instance(registry)` 补齐 `knownProperties`，undo 后 `to_dict()` 多出字段 → 改用 `el.to_symbol_instance()` 保留原始默认态，可逆性单测通过；③ `NhmPack.inspect` 把 `manifest.json` 自身纳入 `entries` 比对（自引用哈希不可能）→ 排除 manifest 后逐条目校验；④ 门禁 QML 信号 `var` 传 `{}` 为 `QJSValue` 而非 Python dict → `_resolve_target` 加 `isinstance(target, dict)` 守卫；⑤ 门禁 static check 首版 `or` 优先级导致恒真 → 改为纯 `and` 链，消除假 PASS；⑥ `check_perf` 的 `FrameStats.diagnostics()` 分位数为 `round(4)`，断言容差 `1e-6` 在系统负载下产生偶发假 FAIL → 按输出精度校准为 `5e-4` 并连续 3 次复跑验证稳定，未放宽性能阈值 |
| 边界 / 待续 | **P3 单垂直切片落地**：母版增量同步、Type/Instance 差异预览与跟随、报警引擎、动作管线、`.nhmpack`、Validator/问题面板均已实测；§8 P3 全阶段未收官（受限宏、完整母版继承 UI、变量表/连接编辑器、报警确认历史待续）。§8 P5 全阶段与 P4 通信/RBAC 未启动；未执行任何 commit / tag / 发布 |

## 附录 L · P3 受限宏后续切片 + P4 并行首切片实测（2026-12-31）

> **阶段账实校准**：本批按用户「P3 后续切片和 P4 并行推进，先做 P3 受限宏那部分」交付。主交付为 §8 **P3「受限宏（`popup`/`macro`）后续切片」**完整闭环；同时**并行启动** §8 **P4「通信与安全」的 L2 内核首切片**（groundwork）。二者**均非各自全阶段收官**：§8 P3 尚余完整母版继承 UI、变量表/连接编辑器、报警确认历史；§8 P4 尚余真实 Modbus TCP / MQTT / OPC UA 适配器、报警确认/历史、`check_cve.py` 依赖审计、QML 通信面板与 RBAC 界面。§8 阶段表与 §9 边界条款均未改写。

| 项 | 实测结果 |
|---|---|
| P3 L2 受限宏内核 | 新增 `core/macro.py`（纯 Python 零 Qt）：**宏脚本即结构化 AST 数组**，语句 op 白名单 `let / if / setTag / navigate / popup / noop`（无循环/跳转/函数定义/任意调用/属性访问）；表达式全委托 `ExpressionCompiler` 的 `ast.parse` + 节点白名单并复核禁止记号，禁 `eval`/`exec`；编译期护栏（语句数 64 / 嵌套深度 4 / 表达式长度 256 / 标识符词法 / 字面量类型 / 字段形状），运行期护栏（步数预算 256 / 局部槽 16 / 派生动作 32），`MacroRun` 只产出派生动作、不产生副作用；`document.py` 增加 `MACRO_OPS` 等契约常量，撤销 `ACTION_MACRO_DEFERRED` 递延警告，改为 `ACTION_MACRO_SHAPE` / `ACTION_MACRO_BUDGET` / `ACTION_MACRO_OP` / `ACTION_POPUP_TARGET` 静态校验 |
| P3 动作管线闭环 | `engineering.py` 的 `EXECUTABLE_KINDS` 扩为 `("navigate","setTag","popup","macro")`，**覆盖 `ACTION_KINDS` 全集**；`popup` 校验目标画面 `kind=="popup"` 并经 `popup_handler` 下发；`macro` 经 `MacroEngine` 编译运行后，派生动作递归回到同一 `ActionPipeline`（`MACRO_ACTION_DEPTH_LIMIT=3`），统一施加 `writeRole` / 二次确认 / 目标存在性守卫，**权限不可绕过**；`validate()` 增加 `ACTION_MACRO_AST` 编译问题（可定位到元素）；`EngineeringValidator.check()` 对两层完全相同的 `Problem` 元组去重。`ROLE_ORDER` 提升到 `document.py` 作为 P3/P4 共用单一事实源 |
| P3 L4 视图态 | `EngineeringStore` 增加 11 个宏叶子 + `@computed("macro_ok","macro_errors") macro_gate`；`set_macro_source` / `compile_macro` / `run_macro` / `run_popup` 受控写；`attach_effects()` 注入 writer/navigator/popup_handler/context_provider，`_default_context()` 提供只读变量上下文（宿主注入优先，否则取文档变量当前值）；新增 `attach_macro_console()` 桥接 3 个 QML 意图信号，**`attach_panel` 的 4 信号基线不变**，`detach_panel()` 共用退场列表 |
| P3 QML | 新增 `Nova.HMI.Studio/MacroConsole.qml`：编译/运行/弹窗意图信号、规模与预算诊断、派生动作列表、gate 与错误提示；100% `NovaTheme` 令牌 + `Nova.Controls.NovaInput` + 自研 `Nova.HMI.Symbols`，裸控件 0 / 裸 hex 0；`qmldir` / `resources.qrc`（**37 项**）/ `resources_rc.py` 同步，`pyside6-rcc` 重编逐字节一致 |
| P3 验收实测 | §6.3 动作全集：`popup_alarm` 弹窗动作下发成功、`cell_1` 非 popup 目标被拒；受限宏 `shutdown` 编译得 6 语句 / 2 表达式 / 深度 2，运行得 5 步 / 1 分支 / 2 派生动作；`operator` 运行含 `setTag` 的宏仍被 `writeRole=engineer` 拒绝、`confirm=True` 未确认被拒、`engineer`+确认后恢复 clean；`__import__('os')` / `open('x')` / `voltage.real` / `min(...)` 在编译期被拒；步数预算 5 步时 `halted=step_budget` 可证伪；注入非法宏后一致性检查得 `ACTION_MACRO_OP` + `ACTION_MACRO_AST` + `ACTION_POPUP_TARGET`，`ACTION_MACRO_AST` 定位 `screen=cell_1`、`element=cell_symbol`，`ACTION_POPUP_TARGET` 去重后仅 1 条；`.nhmpack` 含宏动作往返 `to_dict()` 一致、SHA `c54ff3a1e572`、包 2176 B |
| P4 并行首切片 | 新增 `core/communication.py`（L2 零 Qt）：`ConnectionAdapter` 五态状态机（`offline/connecting/online/degraded/failed`）与断线降级（`offline/connecting/failed→bad`、`degraded→uncertain`、`online` 沿用传入质量码，兑现「断线灰显 + 数据无效」）；`AddressRegistry` 的 `(connection,address)->variable` 映射与 `AddressConflict` 冲突检测（与 `ProjectDocument.validate()` 的 `ADDRESS_CONFLICT` 同口径）；`WriteGuard`/`AuditEntry` 的 RBAC 写授权 + 二次确认 + **审计与业务同事务**（一次 `authorize()` 完成判定与落条，调用方仅在 `entry.ok` 时执行写回调）；`scripts/p4_verify_communication.py` 12/12 PASS、`tests/test_p4_communication.py` 17 例 |
| 离屏门禁 | `scripts/p3_verify_macro.py` **34/34 PASS**；`tests/test_p3_macro.py` **27 例**、`tests/test_p4_communication.py` **17 例**，全量单测 **216/216 OK**；13 套门禁（11 套既有 + `p3_verify_engineering.py` + `p4_verify_communication.py`）+ `compileall` 全绿；`qmllint` 34 文件 0 诊断、QML 运行时 ERROR 0、`EngineeringStore` `violations_total=0`、`@action` 审计链 17 动作、`attach/detach` 无残影 |
| Dogfooding 正向复用 | Studio + Canvas 12 组件静态扫描：`NovaTheme` 令牌 94 处、自研图元 146 处、`Nova.Controls` 11 处、`NovaResizeObserver` 1 处，裸控件 0 / 裸 hex 0；`pyside-nova` 161 / `4e1ffe57aa1352d7`、`hmi-api` 21 / `485f322758ad` 零漂移；L2 内核复用 `document.py` 常量、`ExpressionCompiler`、`SymbolRegistry` 与 `ProjectDocument.validate()`，不复制领域算法 |
| 账实校准留痕 | ① 离屏实跑发现 QML 意图信号触发的 `run_macro()` 缺变量上下文，`voltage` 未定义致 `macro_gate=blocked` → 增 `attach_effects(context_provider=...)` / `_default_context()`，非放宽断言；② 文档层 `ap` 与管线层 `path` 口径不一致（`.actions.clicked[0]` vs `.actions[clicked][0]`），使 `Problem` 元组去重失效（2 条）→ 统一到 `document` 口径并对齐 message 措辞，去重后 1 条；③ qrc 由 36 增至 37 项，`p3_verify_engineering.py` / `p5_verify_virtualization.py` 的项数断言同步校准为 37 并加 `MacroConsole` 登记检查；④ 角色等级原在 `engineering.py` 局部派生，为 P3/P4 共用提升至 `document.ROLE_ORDER` 单一事实源；⑤ 后台首次回归恰逢文件持续编辑，出现一次 `unittest=FAIL` 瞬态，代码稳定后完整重跑 34/34 全绿；⑥ 既有 `test_macro_not_executable` 按新语义改为 `test_macro_executable_and_guard`，未删除断言而改为验证「可执行 + 仍受守卫」 |
| 边界 / 待续 | **P3 受限宏切片落地**（`popup`/`macro` 已闭环，非 P3 全阶段收官）；**P4 仅 L2 内核首切片并行启动**（真实协议适配器、报警确认历史、`check_cve.py`、QML 通信面板与 RBAC 界面待续）。§8 P5 全阶段、C++ QSG、三主题视觉基线、真实 GPU 帧率与真实 24 h 墙钟挂机仍未实测；F-01/F-03/F-04/F-05 上游正式修复仍待上游侧处理；未执行任何 commit / tag / 发布 |
