#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ReAct 智能体核心：遵循 Hello-Agents 第4章 ReActAgent 的推理-行动-观察循环。

与教程一致的输出协议：
  Thought: 思考过程
  Action: tool_name[{json参数}] 或 Finish[最终答案]

循环：格式化提示词 → LLM 思考 → 解析 Thought/Action → 执行工具得 Observation →
      回灌历史 → 下一轮，直到 Finish 或达到 max_steps 安全阀。
"""
from __future__ import annotations

import json
import re
from typing import Any

from llm_client import HelloAgentsLLM, RuleBasedLLM
from tool_executor import ToolExecutor

REACT_PROMPT_TEMPLATE = """你是 C4 车间设备维修助手，具备调用工具的能力。
请严格按维修 SOP 逐步调用工具，不得跳过或臆造数据。

可用工具如下：
{tools}

请严格按照以下格式回应（每次只输出一个 Thought 和一个 Action）：
Thought: 你的思考过程，分析当前情况并规划下一步。
Action: 必须且只能是以下两种之一：
- `工具名[{{json参数}}]`：调用一个可用工具。
- `Finish[最终答案]`：当你确认已收集齐全部信息、可以作答时。

工作记忆（已获得的结构化信息）：
State: {state}

现在请解决以下问题：
Question: {question}

History: {history}
"""


class ReActAgent:
    def __init__(self, llm: HelloAgentsLLM | RuleBasedLLM,
                 tool_executor: ToolExecutor, max_steps: int = 12) -> None:
        self.llm = llm
        self.tool_executor = tool_executor
        self.max_steps = max_steps
        self.history: list[str] = []
        self.trajectory: list[dict[str, Any]] = []

    def run(self, question: str, *, parsed: dict[str, Any] | None = None,
            auto_approve: bool = False, approver: str | None = None,
            work_order_id: str | None = None) -> dict[str, Any]:
        self.history = []
        self.trajectory = []
        final_answer: str | None = None
        current_step = 0

        while current_step < self.max_steps:
            current_step += 1
            tools_desc = self.tool_executor.get_available_tools()
            state_snapshot = self._compact_state()
            history_str = "\n".join(self.history) if self.history else "（无）"
            prompt = REACT_PROMPT_TEMPLATE.format(
                tools=tools_desc,
                state=json.dumps(state_snapshot, ensure_ascii=False),
                question=question,
                history=history_str,
            )
            messages = [{"role": "user", "content": prompt}]
            context = {
                "question": question,
                "parsed": parsed or {},
                "completed": self._completed_tools(),
                "state": self.tool_executor.state,
                "auto_approve": auto_approve,
                "approver": approver,
                "work_order_id": work_order_id,
            }
            response_text = self.llm.think(messages=messages, context=context)

            if not response_text or response_text.startswith("LLM_ERROR"):
                observation = f"LLM 未返回有效响应：{response_text}"
                self.history.append(f"Observation: {observation}")
                self.trajectory.append({
                    "step": current_step, "thought": None, "action": None,
                    "observation": observation, "error": True,
                })
                break

            thought, action = self._parse_output(response_text)
            step_rec: dict[str, Any] = {"step": current_step, "thought": thought, "action": action}
            self.trajectory.append(step_rec)

            if not action:
                step_rec["observation"] = "未能解析出有效 Action，流程终止。"
                break

            if action.startswith("Finish"):
                final_answer = self._parse_action_input(action)
                step_rec["observation"] = "任务完成，输出最终答案。"
                break

            tool_name, tool_input = self._parse_action(action)
            if not tool_name:
                obs = "无效的 Action 格式，请按 工具名[{json参数}] 重试。"
                step_rec["observation"] = obs
                self.history.append(f"Observation: {obs}")
                continue

            args = self._parse_json_args(tool_input)
            step_rec["tool"] = tool_name
            step_rec["args"] = args
            result = self.tool_executor.run_action(tool_name, args)
            observation = result.get("observation") or json.dumps(result, ensure_ascii=False)
            step_rec["observation"] = observation
            self.history.append(f"Action: {action}")
            self.history.append(f"Observation: {observation}")

        return {
            "final_answer": final_answer,
            "trajectory": self.trajectory,
            "steps": current_step,
            "reached_limit": current_step >= self.max_steps and final_answer is None,
            "llm_mode": getattr(self.llm, "mode", "rule"),
        }

    # ------------------------------------------------------------ 解析器
    @staticmethod
    def _parse_output(text: str) -> tuple[str | None, str | None]:
        thought_match = re.search(r"Thought:\s*(.*?)(?=\nAction:|$)", text, re.DOTALL)
        action_match = re.search(r"Action:\s*(.*?)$", text, re.DOTALL)
        thought = thought_match.group(1).strip() if thought_match else None
        action = action_match.group(1).strip() if action_match else None
        return thought, action

    @staticmethod
    def _parse_action(action_text: str) -> tuple[str | None, str | None]:
        match = re.match(r"(\w+)\[(.*)\]", action_text, re.DOTALL)
        return (match.group(1), match.group(2)) if match else (None, None)

    @staticmethod
    def _parse_action_input(action_text: str) -> str:
        match = re.match(r"\w+\[(.*)\]", action_text, re.DOTALL)
        return match.group(1) if match else ""

    @staticmethod
    def _parse_json_args(raw: str | None) -> dict[str, Any]:
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    # ------------------------------------------------------------ 辅助
    def _completed_tools(self) -> list[str]:
        return [t["tool"] for t in self.trajectory if t.get("tool")]

    def _compact_state(self) -> dict[str, Any]:
        s = self.tool_executor.state
        equip = s.get("equipment") or {}
        return {
            "equipment_id": equip.get("equipment_id"),
            "model": equip.get("model"),
            "fault_code": s.get("fault_code"),
            "manual_sections": len((s.get("manual") or {}).get("sections", [])),
            "work_orders": len((s.get("history") or {}).get("orders", [])),
            "spare_parts": [i.get("part_id") for i in (s.get("parts") or {}).get("items", [])],
            "summary_status": (s.get("summary") or {}).get("status"),
            "draft_id": (s.get("draft") or {}).get("draft_id"),
        }
