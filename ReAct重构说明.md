# 设备维修助手 · ReAct 架构重构说明

> 依据 Datawhale《Hello-Agents》教程第 4 章「智能体经典范式构建」重构。
> 参考：<https://hello-agents.datawhale.cc/#/> ｜ <https://github.com/datawhalechina/hello-agents>

---

## 一、这次重构解决了什么

**重构前**：编排层是写死的 `if-else` 规则脚本，工具调用顺序由代码固定——这是"流程驱动的软件工程"，不是教程所说的 **AI Native Agent**。

**重构后**：引入教程的 **ReAct（Reasoning + Acting）范式**。智能体在 `Thought → Action → Observation` 循环中，**由大模型基于当前情况自主决定下一步调用哪个工具**，直到 `Finish` 结束。代码不再写死调用顺序。

对应教程的核心概念：

| 教程概念 | 本项目的实现 |
| --- | --- |
| `HelloAgentsLLM` | `agent/llm_client.py`：OpenAI 兼容客户端，标准库实现 |
| `ToolExecutor` | `agent/tool_executor.py`：注册 7 个维修工具，支持 `工具名[参数]` 调用 |
| `ReActAgent` | `agent/react_agent.py`：推理-行动-观察循环 + 解析器 + 步数安全阀 |
| `REACT_PROMPT_TEMPLATE` | 维修场景定制的 Thought/Action 提示词模板 |
| 工作记忆 | `ToolExecutor.state`：各步之间传递结构化信息 |

---

## 二、双模式设计

项目在两种模式下跑**同一套 ReAct 循环**，区别只在"谁来产生 Thought/Action"：

| 模式 | 触发条件 | 大脑 | 工具顺序 |
| --- | --- | --- | --- |
| **live（真实 LLM）** | 配置了 `LLM_API_KEY` + `LLM_MODEL_ID` + `LLM_BASE_URL` | 大模型自主推理 | 模型决定，代码不写死 |
| **rule（规则大脑）** | 未配置（默认） | 确定性状态机 | 按维修 SOP 逐步推进 |

- 两种模式都真实执行 `格式化提示词 → 思考 → 解析 → 调工具 → 观察回灌 → 下一轮`。
- 规则模式的存在是为了**零依赖、可复现**地演示；接上真实 LLM 后，推理能力来自模型。
- 无论哪种模式，**安全门禁都在工具层强制生效**，不依赖模型自觉：审批人 + 工单编号齐全才写 MES、备件不足强制替代品、关键字段缺失拒绝生成工单。

切换到真实 LLM：

```bash
cp .env.example .env
# 编辑 .env，填入 LLM_BASE_URL / LLM_MODEL_ID / LLM_API_KEY
```

支持任何 OpenAI 兼容服务（OpenAI / DeepSeek / 通义 / 智谱 / 本地 Ollama）。改完重启进程。`.env` 已在 `.gitignore` 中排除，不会被推送到 GitHub。

---

## 三、怎么看 ReAct 轨迹

运行验收后，`outputs/react_trajectory.json` 记录每一步：

```json
{
  "step": 1,
  "thought": "先根据车间和设备类型定位具体设备…",
  "action": "get_equipment_master[{\"workshop\": \"C4车间\", \"equipment_type\": \"注塑机\"}]",
  "tool": "get_equipment_master",
  "args": {"workshop": "C4车间", "equipment_type": "注塑机"},
  "observation": "定位设备 EQ-C4-003（IM-200T），工位 C4-03；当前报警 UDI=10000，故障码 HDF"
}
```

演示请求的完整轨迹（规则模式）：

1. `get_equipment_master` — 定位设备、结合报警收敛
2. `query_maintenance_manual` — 检索手册，拿检查步骤与安全事项
3. `query_past_work_orders` — 历史工单相似度排序
4. `check_spare_parts` — 备件核对（SP-012 不足 → SP-013 替代）
5. `tools_asset_summary` — 运行参数汇总 + 同型号 top-3
6. `create_work_order_draft` — 生成 DRAFT 草稿
7. `Finish` — 输出三段式答复

命令行查看：

```bash
python tests/run_acceptance.py     # 生成 outputs/react_trajectory.json
```

---

## 四、验收结果

`python tests/run_acceptance.py`：**24/24 项通过**（原 19 项 + 新增 5 项 ReAct 专项检查）。

新增的 5 项：ReAct 推理轨迹已生成、每步含 Thought/Action/Observation、按 `工具名[参数]` 协议调用、以 Finish 结束、LLM 模式标识可读。

原有 19 项（设备识别、工具顺序、四级检索、依据标注、三段式输出、审批门禁、数据一致性）全部保持通过，向后兼容 web 工作台与 MCP 服务。

---

## 五、文件变化

| 文件 | 说明 |
| --- | --- |
| `agent/llm_client.py` | 新增：LLM 客户端（live + rule 双模式） |
| `agent/tool_executor.py` | 新增：工具执行器 + 工作记忆 |
| `agent/react_agent.py` | 新增：ReAct 循环核心 |
| `agent/orchestrator.py` | 改造：从 if-else 改为走 ReAct 循环，对外接口不变 |
| `tests/run_acceptance.py` | 增加 5 项 ReAct 检查 |
| `.env.example` / `.gitignore` | 新增：LLM 配置模板与密钥保护 |
| `outputs/react_trajectory.json` | 新增：推理轨迹输出 |

---

## 六、边界（诚实说明）

- 工具层仍是本地教学模拟数据与 MCP 工具，未接真实 MES / 设备。
- 规则模式下"推理"是 SOP 状态机，不是模型思考；它只保证流程正确、可复现。真正的自主推理需要配置 live 模式。
- 工具调用顺序在 live 模式下由模型决定，但**维修 SOP 的顺序约束写在提示词里**，模型可能偏离；关键安全约束（审批、备件、字段）已下沉到工具层强制执行，不依赖模型遵守提示词。
