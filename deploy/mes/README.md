# 7 个工具接入真实 MES 指南

本目录解决两件事：
1. **MES 管理界面**：一个独立的管理系统页面，看生产看板、工单、设备、备件。
2. **7 个工具接入**：把工具的数据访问从本地 CSV 切到真实 MES，切换只改配置。

## 〇、MES 管理界面（先看这个）

启动服务后，浏览器打开 **`http://127.0.0.1:8790/`** 就是 MES 界面（与维修助手工作台 `8765` 完全独立）。

```bash
python deploy/mes/mes_server.py
```

界面分五个模块：

| 模块 | 内容 |
| --- | --- |
| 生产看板 | 设备总数、工单总数、未完工数、低库存备件的 KPI；工单四状态分布；最新工单 |
| 工单管理 | 从维修助手流入的工单列表，可搜索/筛选，每张工单可展开详情（检查项/维修动作/备件/依据） |
| 当前报警 | 设备实时报警记录，含故障码、温度、扭矩 |
| 设备台账 | 9 台注塑机的编号、型号、车间、工位、台账版本 |
| 备件库存 | 25 种备件，低于安全库存的自动标红 |

### 工单闭环（关键演示）

维修助手审批的工单会**真实流入**这个 MES 界面：

```
维修助手工作台(8765) 发报修 → 生成草稿 → 审批(填审批人+工单号)
   ↓ HTTP POST /work-orders（需 MES_BACKEND=http）
MES(8790) 工单列表出现该工单，状态=待派工
   ↓ 点击「→ 已派工」「→ 维修中」「→ 已完工」
MES 看板实时更新，工单详情记录完整流转历史
```

状态机 `待派工 → 已派工 → 维修中 → 已完工`，**不可跳步**（试过从"已完工"退回会返回 409 拒绝）。

> 要让工单流进来，需把助手/workbench 切到 http 后端：设 `MES_BACKEND=http`、`MES_BASE_URL=http://127.0.0.1:8790`。默认 local 模式下审批只写本地审计，不进 MES 界面。

验收：`python tests/test_mes_console.py`（19/19），覆盖接口、工单流入、内容完整、状态流转与跳步门禁。

## 一、已经做好的改造

工具层与数据源之间插入了适配层 `agent/mes_adapter.py`：

```
ReAct Agent → tool_executor.py（7 个工具）→ tools.py → MESAdapter → ┬→ local：本地 CSV（默认）
                                                                  └→ http ：真实 MES REST API
```

- 5 个查询工具（台账/手册/工单/备件/参数）的数据全部经 `load_table()` 读取。
- 第 7 个工具 `approve_work_order` 经 `post_work_order()` 写入；**远端失败会真实报错并转人工**，不会假装成功。
- 回答里带 `data_source` 标注，能看出当前是本地模拟还是真实 MES。
- 门禁逻辑（审批人+工单编号、备件替代品、关键字段、双人复核）仍在工具层强制生效，与后端无关。

## 二、7 个工具对应的 MES 接口契约

| # | 工具 | 方法 | 默认端点 | 期望返回 |
| --- | --- | --- | --- | --- |
| 1 | `get_equipment_master` | GET | `/equipment` | 设备台账数组 |
| 2 | `query_maintenance_manual` | GET | `/maintenance-manuals` | 维修手册章节数组 |
| 3 | `query_past_work_orders` | GET | `/work-orders` | 历史工单数组 |
| 4 | `check_spare_parts` | GET | `/spare-parts` | 备件库存数组 |
| 5 | `tools_asset_summary` | GET | `/telemetry` | 运行参数数组 |
| 6 | `create_work_order_draft` | — | — | 本地生成 DRAFT，不访问 MES |
| 7 | `approve_work_order` | POST | `/work-orders` | 写入回执（`{status, mes_order_no, ...}`） |

**返回格式**：GET 支持 `{"data":[...]}`、`{"items":[...]}`、`{"rows":[...]}` 或裸数组。字段名必须与 `data/` 下对应 CSV **完全一致**（可 `python -c "import csv;print(next(csv.reader(open('data/equipment_master.csv',encoding='utf-8-sig'))))"` 查看）。

各表关键字段（缺字段会导致工具取不到值）：

- `equipment_master`：`equipment_id, equipment_name, model, workshop, station, ledger_version, ...`
- `maintenance_manual`：`manual_id, equipment_id, model, section, symptom, fault_code, check_steps, repair_action, safety_notice, handover_section`
- `work_orders`：`order_id, equipment_id, model, order_date, fault_code, root_cause, repair_action, spare_part_id, result`
- `spare_parts`：`part_id, part_name, qty, unit, bin_location, substitute_part_id, safety_stock`
- `telemetry`：`UDI, process_temp_k, rotational_speed_rpm, torque_nm, tool_wear_min, machine_failure, TWF, HDF, PWF, OSF, RNF, event_time, mapped_equipment_id`

> 如果你的 MES 字段名不同，两种方式处理：① 让 MES 侧提供按上表字段命名的视图/接口；② 在适配层 `HttpMESDataSource._unwrap()` 里加字段映射（改一处即可）。

## 三、配置方式（二选一）

### 方式 A：环境变量 / `.env`（推荐，密钥不落库）

把根目录 `.env.example` 复制为 `.env`，填入：

```env
MES_BACKEND=http
MES_BASE_URL=https://mes.example.com/api
MES_AUTH_TYPE=bearer
MES_API_KEY=你的MES密钥
```

### 方式 B：`agent/config.json` 的 `mes` 段（适合非敏感配置）

```json
"mes": {
  "backend": "http",
  "base_url": "https://mes.example.com/api",
  "auth_type": "apikey",
  "endpoints": {
    "equipment_master": "/api/v1/equipment",
    "work_orders": "/api/v1/workorders"
  }
}
```

优先级：**环境变量 > config.json > 默认值**。`api_key` 建议只放环境变量，不要写进 config.json。

支持的认证：
- `MES_AUTH_TYPE=none`：不加认证头（内网+网关鉴权场景）
- `bearer`：请求头 `Authorization: Bearer <MES_API_KEY>`
- `apikey`：请求头 `X-API-Key: <MES_API_KEY>`

路径不一致时用 `MES_ENDPOINTS`（JSON）覆盖默认端点，例如：

```env
MES_ENDPOINTS={"equipment_master":"/api/v1/equipment","maintenance_manual":"/api/v1/manuals","work_orders":"/api/v1/wo","spare_parts":"/api/v1/spares","telemetry_synthetic":"/api/v1/telemetry","work_order_write":"/api/v1/wo"}
```

## 四、联调验证（无需真实 MES，先跑通通路）

本目录的 `mes_server.py` 是一个仿真 MES，提供上述全部 REST 接口，用来验证"7 个工具真的走网络"。

**直接跑验收即可**（脚本会自动拉起临时 MES 服务、跑完自动关闭，无需手动开服务）：

```bash
python tests/test_mes_adapter.py   # 适配层验收，当前 10/10 通过
python tests/test_mes_console.py   # MES 界面验收，当前 19/19 通过
```

> 原理：`tests/mes_fixture.py` 会先探测 `127.0.0.1:8790`，若已有仿真 MES 则复用（且不关闭）；否则启动一个临时 `mes_server.py` 子进程，等 `/health` 就绪后开始测试，结束时自动终止。因此**不会再出现 `WinError 10061 连接被拒绝`**。若你确实想自己开服务长期看界面，也可手动启动：

```bash
python deploy/mes/mes_server.py
# 默认 127.0.0.1:8790；如需鉴权： set MES_API_KEY=test123 && python deploy/mes/mes_server.py
```

适配层验收覆盖 local 默认、http 读到 9 台设备、字段一致、端到端识别设备、数据源标注、7 工具走通、POST 写入拿到远端回执。

**第 3 步**：跑完整 ReAct 演示（HTTP 模式）

```bash
set MES_BACKEND=http
set MES_BASE_URL=http://127.0.0.1:8790
python -c "import sys;sys.path.insert(0,'agent');from orchestrator import CONFIG,MaintenanceAgent;a=MaintenanceAgent();r=a.run(CONFIG['demo_request']);print(r['identified'],r['data_source']['backend'])"
```

> Linux/macOS 用 `export` 替代 `set`。

## 五、切到你的真实 MES

1. 拿到 MES 的 REST 地址、认证方式、各资源端点与字段定义。
2. 按上面第三节填 `.env`（或 config.json）。用 `MES_ENDPOINTS` 对齐真实路径。
3. 先用 `curl` 确认单个端点可访问，例如 `curl -H "Authorization: Bearer xxx" https://mes.example.com/api/equipment`。
4. 跑 `python tests/test_mes_adapter.py`（把 `MES_BASE_URL` 换成真实地址），确认 10/10。
5. 再跑 `python tests/run_acceptance.py`（24/24）——注意验收脚本本地模式不依赖 MES。
6. 最后在 web 工作台发演示请求，检查回答里 `data_source.is_real_mes=true`、审批后 `outputs/mes_gateway_audit.json` 有远端回执。

## 六、必须说清的边界

- **仿真 MES 不是真实系统**：`mes_server.py` 读的还是 `data/` 下的教学 CSV，只用来验证 HTTP 通路。
- **字段名契约是硬约束**：工具层按固定字段名取值；真实 MES 字段不同就做视图或加映射。
- **密钥安全**：`MES_API_KEY` 走环境变量/`.env`，`.gitignore` 已排除 `.env`，禁止写进代码或仓库。
- **写入是真实副作用**：`MES_BACKEND=http` 时审批会真的 POST 到你的 MES。上线前务必确认目标地址、鉴权和幂等（重复审批同一工单编号的后果由 MES 侧决定）。
- **风险门禁不因后端改变**：无论 local/http，审批人+工单编号、关键字段、备件替代品、双人复核都强制生效。
