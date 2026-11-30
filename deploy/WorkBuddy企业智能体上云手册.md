# WorkBuddy 企业智能体上云手册（场景一 · 设备维修助手）

目标：把本地的 7 个维修工具搬到云端 Agent，发布后用 API Key 调用。
本文只写 WorkBuddy 官方文档中真实存在的入口，不做推测性承诺。

---

## 零、先分清两个"API"

用户常说的"导入 API 上云"，在 WorkBuddy 企业智能体里其实是两件不同的事：

| 你想做的事 | 平台上对应的功能 | 我们用什么 |
| --- | --- | --- |
| 让云端 Agent 能用 7 个维修工具 | 配置 MCP（后台填写，自动同步到 Manifest） | `platform/mcp_server.py` + 部署包 |
| 让外部系统能调用这个 Agent | 接入 → API 集成（企业 API Key，ACP/SSE 协议） | 平台发布后自动提供 |

**WorkBuddy 企业智能体没有"上传 OpenAPI/Swagger 文件导入工具"的入口。**
如果你要的是"贴一个 API 地址就自动生成工具"，这个平台目前不支持，别在这个方向上找了。

---

## 一、前置条件（缺一不可）

1. **企业坐席账号**：WorkBuddy 里登录被分配了企业坐席的个人账号，右上角能看到「企业智能体」入口。
2. **公网 zip 地址**：已就绪，地址为
   `https://github.com/ZY-ko/AI-Agent/archive/refs/heads/main.zip`
   - 仓库 `ZY-ko/AI-Agent` 为 Public，可直接下载，无需 token。
   - 已验证 HTTP 200、Content-Type 为 application/zip。
   - 解压后顶层目录是 `AI-Agent-main`（GitHub 自动命名），**不是** `scenario1`，所以下面所有路径都用动态定位，不写死目录名。
3. 仓库已包含运行时所需的 `generate_data.py`、`agent/`、`data/`、`platform/`、`tests/`。改过代码后需重新推送到 GitHub，zip 地址才会更新。

---

## 二、后台配置步骤（照着点）

### 步骤 1：进入后台

WorkBuddy 右上角 → **企业智能体** → 进入**企业后台 - 企业智能体**。

### 步骤 2：新建 Agent

进入 **Agent** 板块 → 新建，填写：

- **名称**：场景一-设备维修助手
- **模型**：选 Auto，或从「模型管理 - 模型列表」里选内置模型
- **System Prompt**：直接粘贴 `agent/system_prompt.md` 的全文（三段式输出、工具顺序、拒绝回答规则都在里面）

### 步骤 3：配置 MCP（这是"导入工具"的实际动作）

在同一个新建页的**配置技能/专家/MCP**区域：

- 选择 **MCP**，填写 MCP Server 配置：

```json
{
  "name": "scenario1-maintenance-tools",
  "type": "stdio",
  "command": "python",
  "args": ["/workspace/AI-Agent-main/platform/mcp_server.py"]
}
```

- 关键点：
  - GitHub zip 解压后顶层是 `AI-Agent-main`，所以 MCP 路径通常是 `/workspace/AI-Agent-main/platform/mcp_server.py`。如果平台按 `workspaces[].name` 解压，则可能是 `/workspace/scenario1/AI-Agent-main/platform/mcp_server.py`——以 Test Run 的报错提示为准。
  - 更稳妥的做法：若后台允许任意启动命令，可用 `sh -c "python $(find /workspace -name mcp_server.py | head -1)"` 动态定位，避免目录名写错。
  - 无论如何都**不要**写成你本机的 `D:/MyVision/...`。
  - 后台填写的配置会**自动同步到 Manifest**，不需要手改 JSON 的 mcp 字段。
  - 如果后台 MCP 配置页的字段结构与上面不同，以页面提示为准——官方文档只说明有 `mcp: MCPConfig[]`，未公开每个子字段的完整定义。

### 步骤 4：配置工作空间（让沙箱拿到代码和数据）

两种方式二选一：

**方式 A（推荐）**：在后台 Manifest 编辑区粘贴 `deploy/manifest.example.json`，把 `downloadUrl` 换成步骤 1 拿到的真实地址。

**方式 B**：用 Git 仓库替代 zip——把 `workspaces[].downloadUrl` 换成 `repository`，并填 `ref` 指定分支或提交。

Manifest 里已写好的关键项（地址已填真实值）：

```json
"workspaces": [{
  "name": "scenario1",
  "downloadUrl": "https://github.com/ZY-ko/AI-Agent/archive/refs/heads/main.zip",
  "initShellCommand": "cd $(dirname $(find /workspace -name generate_data.py | head -1)) && python generate_data.py"
}]
```

`initShellCommand` 的作用是沙箱启动后生成 5 张 CSV。这里用 `find` 动态定位 `generate_data.py` 所在目录，是为了兼容 GitHub zip 解压出的 `AI-Agent-main` 目录名——不写死路径就不会因为目录名不同而启动失败。

### 步骤 5：审批门禁怎么保证

工具层已经做了硬门禁——`approve_work_order` 缺少审批人或工单编号时直接返回 `rejected`，不写 MES。System Prompt 里也写死了"只有明确审批且两项齐全才调用"。

后台如果有"工具需人工确认"类的开关，把 `approve_work_order` 设为需确认；如果页面没有这个开关，当前的工具层门禁 + 提示词约束仍然生效，但**这不是平台级审批，不能等同于生产环境的强隔离**。

### 步骤 6：发布并 Test Run

1. 右上角点**发布**。
2. 左侧对话框切换到 **Test Run** 模式。
3. 输入演示请求：

```
C4车间注塑机报警，请抽出故障排序并给出维修工单。
```

4. 观察回答是否出现：`EQ-C4-003`、`HDF`、历史工单相似度排序、`SP-012 → SP-013` 替代。
5. 试着说"确认审批，审批人张工，工单编号 WO-TEST-001"，看 Agent 是否才调用 `approve_work_order`。

### 步骤 7：开放给外部系统调用（API 集成）

Agent 发布后：

1. **Agent** 板块 → 找到该 Agent → **接入**。
2. 两种接入方式：
   - **复制链接**：分享给团队成员，每人打开获得独立 Session。
   - **开发集成 - API 集成**：通过企业 API Key 调用，把 Agent 能力集成到企业自有系统。会话列表中"调用方"会显示 `API Key`。
3. 平台支持通过 **ACP 协议 / SSE 协议**发送指令并接收流式输出与工具调用结果。

**说明**：官方文档只写到"通过企业 API Key 调用，可将 Agent 能力集成到企业自有系统"，**没有公开具体的 endpoint URL、请求头和报文格式**。这些需要在后台「API 集成」页面开通后查看，或以开放平台文档为准。我不会替你编一个看起来能用的地址。

### 步骤 8：（可选）Tavily 联网搜索

如果要让云端 Agent 也能联网查资料：

1. 企业后台 → **企业智能体 - 凭据管理** → 添加凭据，变量名 `TAVILY_API_KEY`。
2. 在 MCP 里加 Tavily 服务，用 `${TAVILY_API_KEY}` 引用，不要写明文。
3. 你之前贴的那把 key 已明文暴露在聊天里，重新生成一把再填。本地模板在 `deploy/tavily.mcp.example.json`。

---

## 三、验证清单

| 检查项 | 预期 |
| --- | --- |
| 沙箱启动 | Runtime 状态为"运行中"，不是"失败" |
| 数据初始化 | 沙箱解压目录下的 `data/` 有 5 张 CSV（用 find 定位 `equipment_master.csv` 确认） |
| MCP 工具发现 | Agent 能看到 7 个工具（`tools/list` 返回 7 项） |
| 设备识别 | 演示请求识别出 `EQ-C4-003` / `C4-03` / `HDF` |
| 备件门禁 | 回答里出现 SP-012 库存不足并给出 SP-013 |
| 输出格式 | 三个二级标题：设备状态 / 检查项目 / 执行流程 |
| 拒绝回答 | 问"X9车间注塑机"时转人工，不生成工单 |
| 审批门禁 | 缺审批人或工单编号时不写入 MES |
| API 集成 | 用 API Key 调用后，Session 列表出现调用方为 API Key 的记录 |

---

## 四、常见卡点

| 卡点 | 处理 |
| --- | --- |
| 沙箱"失败" | 到 Runtime 页面查看沙箱模板与错误原因；多半是 downloadUrl 不可达或 initShellCommand 路径不对 |
| 工具没出现 | 检查 MCP 配置是否同步到 Manifest；确认 `mcp_server.py` 路径与实际解压目录一致（通常是 `/workspace/AI-Agent-main/platform/...`） |
| 说"找不到数据文件" | `initShellCommand` 没跑成功；确认 zip 里有 `generate_data.py`（推送补齐后才有）且命令用了动态定位 |
| 会话没有历史 | 云端会话由平台的 Session 管理，不读本地 `outputs/conversations.json`，这是正常的 |
| MES 审计为空 | 未审批时不写入是设计如此；审批后写入沙箱内的 `outputs/mes_write_audit.json`，不在你本机 |
| 10 分钟没访问 | Session 自动休眠，再访问会自动唤醒 |
| API 调用不知道填什么 | 到后台「接入 → API 集成」页查看平台给出的实际参数，本文不编造 |

---

## 五、边界说明

- 云端运行的是**同一套规则驱动的编排**，不是大模型自主决定工具调用顺序；顺序由 System Prompt 约束。
- 数据仍是教学模拟数据，运行参数必须声明来源。
- MES 写入是沙箱内的本地审计文件，未接真实 MES。
- 本地 `web/` 工作台不参与云端运行，也不会打进部署包——云端交互在平台 Session 里完成。
