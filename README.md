# 场景一：设备维修助手智能体 · 12 步配置执行记录

> 依据用户截图中的方案（3.1~3.6 节）拆解为 12 个配置步骤并逐步执行。
> 截图 3.5 节本身只列了 6 个开发步骤，本记录将其与 3.1/3.2/3.3/3.4/3.6 合并拆解为 12 步。
>
> 工作台的具体操作（启动、九个模块、审批与实操门禁、排错）见 [工作台使用说明.md](工作台使用说明.md)。
>
> **ReAct 架构重构**（依据 Datawhale《Hello-Agents》第 4 章）：编排层已从写死的 if-else 改为 Thought→Action→Observation 的 ReAct 循环，支持配置真实 LLM 自主决策。详见 [ReAct重构说明.md](ReAct重构说明.md)。
>
> **7 个工具接入真实 MES**：工具层数据访问已解耦为适配层，支持 `local`（CSV）/`http`（真实 REST MES）双后端，切换只改配置。另有独立的 **MES 管理界面**（`http://127.0.0.1:8790/`），维修助手审批的工单会真实流入并可派工/完工。详见 [7个工具接入真实MES指南.md](deploy/mes/README.md)。
>
> 上云到 WorkBuddy 企业智能体（工具走 MCP、对外走 API 集成）见 [WorkBuddy企业智能体上云手册.md](deploy/WorkBuddy企业智能体上云手册.md)。

## 演示请求

`C4车间注塑机报警，请抽出故障排序并给出维修工单。`

## 12 步执行清单

| 步骤 | 方案章节 | 配置内容 | 产出物 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 3.1 | 锁定目标、演示请求、4 条验收标准与三段式输出格式 | `agent/config.json`、`agent/system_prompt.md` | 已完成 |
| 2 | 3.2 | 生成 9 台注塑机设备台账（编号/型号/位置/关键部件/月度版本） | `data/equipment_master.csv` | 已完成 |
| 3 | 3.2 | 每台设备 1 份维修手册，5 类故障码分章节，含检查步骤/处理办法/安全事项 | `data/maintenance_manual.csv` | 已完成 |
| 4 | 3.2 | 生成 83 条历史工单兼作检索测试集，含根因/动作/备件/耗时/结果 | `data/work_orders.csv` | 已完成 |
| 5 | 3.2 | 生成 25 种备件库存（含库位、安全库存、替代品） | `data/spare_parts.csv` | 已完成 |
| 6 | 3.2 | 生成 10000 条 AI4I 风格合成运行参数，带 source 元数据 + 设备映射 + 教学模拟标记 | `data/telemetry_synthetic.csv`、`data/DATA_DICTIONARY.md` | 已完成 |
| 7 | 3.3 | 实现 7 个工具及关键控制（不存在转人工、相似度标注、审批门禁等） | `agent/tools.py` | 已完成 |
| 8 | 3.4 | 配置台账→手册→工单→备件→运行参数的调用顺序，以及四级检索策略 | `agent/config.json`、`agent/orchestrator.py` | 已完成 |
| 9 | 3.1/3.4 | 编写系统提示词：三段式输出、逐条依据标注、信息不足拒绝回答 | `agent/system_prompt.md` | 已完成 |
| 10 | 3.4/3.6 | 工单草稿→人工审批→写入 MES 状态机；审批人 + 工单编号必填；审计日志 | `agent/tools.py`、`outputs/mes_write_audit.json` | 已完成 |
| 11 | 3.5 | 端到端调试：识别 EQ-C4-003 / C4-03 / HDF，排序历史工单、备件替代、生成草稿 | `outputs/demo_response.md`、`outputs/work_order_draft.json`、`outputs/tool_call_log.json` | 已完成 |
| 12 | 3.6 | 19 项验收检查 + 灰度上线检查单 | `tests/run_acceptance.py`、`outputs/acceptance_report.md` | 已完成（19/19 PASS） |

## 运行方式

```bash
# 重新生成教学模拟数据（随机种子固定，结果可复现）
python generate_data.py

# 跑通演示请求 + 全部验收项，输出报告到 outputs/
python tests/run_acceptance.py
```

### 统一工作台（完整的日常使用界面）

```bash
python web/app.py
```

浏览器打开 `http://127.0.0.1:8765`。这是一个**单一页面应用**，左侧导航贯穿全部模块，不再是零散的演示页：

| 模块 | 功能 |
| --- | --- |
| 概览 | 设备/会话/待审批工单/低库存备件的实时统计 + 最近动态 |
| 智能体会话 | 多会话管理（新建/切换/删除），消息与工具调用历史持久保存 |
| 工单中心 | 工单列表、审批门禁（审批人 + 工单编号必填）、MES 写入记录 |
| 设备实操 | 对 EQ-C4-003 执行八步现场维修闭环，状态与指标随操作变化 |
| 设备台账 / 备件库存 / 维修手册 | 直接读取 `data/` 下的真实数据，支持备件低库存高亮、手册搜索 |
| 工具管理 | 7 个工具的描述、参数 schema、风险级别与审批标记 |
| 审计日志 | 跨会话、跨模块的统一操作记录，时间倒序 |

所有业务数据落盘到 `outputs/conversations.json`、`outputs/work_orders.json`、`outputs/audit.json`、`outputs/device_state.json`，刷新页面或重启服务都不丢失。后端只依赖 Python 标准库，无需安装任何包。

**设备实操八步**：断电挂牌 → 检查冷却风扇 → 测量进出风口温差 → 检查液压油位 → 更换散热部件 → 复位报警 → 双人试机 → 恢复生产。门禁包括：未审批禁止操作（审计清除时同步收回）、SP-012 库存不足强制用替代品 SP-013、试机复核人不得与操作人相同、步骤不可跳跃。

**边界说明**：数据与设备实操均为教学模拟，不连接真实 PLC / 传感器。接真机需要设备侧通信接口（OPC UA / Modbus / 厂商 API）、网络可达性与写权限。

### 看清楚 MCP 是怎么运行的

`platform/mcp_server.py` 是 stdio 服务，**没有图形界面**。直接运行后光标停住不动是正常状态——它在等客户端通过 stdin 发消息。要看消息往来，运行调试客户端：

```bash
python platform/mcp_debug_client.py
```

它会自动启动服务端、逐条发送 `initialize → tools/list → 7 个工具调用 → 审批门禁`，在终端打印每次请求/响应，并生成 `outputs/mcp_console.html`（可用浏览器打开查看完整的消息流实录）。

也可用管道手工发一条消息，直接在终端看返回：

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python platform/mcp_server.py
```

## 关键结果

- 识别结果：`EQ-C4-003`（注塑机 / IM-200T）/ 工位 `C4-03` / 故障码 `HDF`（散热失效）/ 报警记录 `UDI 10000`
- 历史工单相似度排序 top-3：`WO-HDF-01` 0.996、`WO-HDF-02` 0.992、`WO-HDF-03` 0.988
- 备件：`SP-012 冷却风扇` 库存 2 < 安全库存 5，自动给出备选 `SP-013 散热风机组件`
- 未审批时工单状态为 `DRAFT`，MES 审计日志为空；审批人 + 工单编号齐全后才写入 MES
- 验收：19/19 项通过（详见 `outputs/acceptance_report.md`）

## 假设与边界（请确认）

1. 截图中 `create_work_order_draft` 的关键控制文字较模糊，按验收标准理解为「必须包含设备编号等关键字段，缺失则拒绝生成」。
2. 截图 `tools_asset_summary` 的「精度」字样按 AI4I 字段解释为「刀具磨损/温度差等运行指标」，并额外提供同型号 top-3 对比。
3. 运行参数使用 AI4I 2020 风格的本地合成数据（带 `source` 元数据与 `is_teaching_synthetic=TRUE`），未下载真实数据集；接入真实数据后需重跑验收。
4. MES 写入为本地审计日志模拟，未连接真实 MES；审批人与工单编号是演示值，可在 `agent/config.json` 修改。

## 目录结构

```
scenario1_maintenance_agent/
├── generate_data.py               # 步骤 2~6：教学模拟数据生成
├── README.md                      # 本文件
├── agent/
│   ├── config.json                # 步骤 1/8/10：目标、顺序、审批配置
│   ├── system_prompt.md           # 步骤 1/9：系统提示词
│   ├── tools.py                   # 步骤 7/10：7 个工具 + MES 门禁
│   └── orchestrator.py            # 步骤 8/11：编排与回答渲染
├── data/                          # 步骤 2~6：台账/手册/工单/备件/运行参数 + 数据字典
├── platform/
│   ├── mcp_server.py              # 无界面 stdio 服务（客户端通过管道调用）
│   ├── mcp_debug_client.py        # 可视化调试客户端：启动服务 + 记录消息流
│   └── tool_registry.json         # 7 个工具的描述/参数/风险级别
├── deploy/                        # 云端部署包、Manifest、Tavily 接入模板
├── web/
│   ├── app.py                     # 统一工作台后端（标准库 http.server，REST API）
│   ├── index.html                 # SPA 外壳：侧边栏 + 顶栏 + 9 个视图
│   ├── style.css / app.js         # 统一样式与前端路由 / 逻辑
│   ├── store.py                   # 会话/工单/审计持久化层
│   └── device_sim.py              # 设备实操状态机与安全门禁
├── tests/run_acceptance.py        # 步骤 12：验收脚本
└── outputs/                       # 演示回答、验收报告、会话/工单/审计/设备状态、mcp_console.html
```
