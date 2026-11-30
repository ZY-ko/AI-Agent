#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 客户端：遵循 Hello-Agents 第4章 HelloAgentsLLM 的接口约定。

双模式：
  1) 配了 LLM_API_KEY + LLM_MODEL_ID + LLM_BASE_URL → 走真实 OpenAI 兼容接口，
     由模型自主产生 Thought / Action（真正的 AI Native Agent）。
  2) 未配置 → 降级为 RuleBasedLLM，仍按 ReAct 的 Thought/Action 格式输出，
     由确定性的状态机充当"大脑"，保证零依赖、可复现的演示。

两种模式对外接口一致：think(messages, context=None) -> str
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """极简 .env 解析，只补充未设置的环境变量，不依赖 python-dotenv。"""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv()


class HelloAgentsLLM:
    """OpenAI 兼容接口的 LLM 客户端，用标准库实现，避免引入 openai 依赖。"""

    def __init__(self, model: str | None = None, apiKey: str | None = None,
                 baseUrl: str | None = None, timeout: int | None = None) -> None:
        self.model = model or os.getenv("LLM_MODEL_ID")
        self.apiKey = apiKey or os.getenv("LLM_API_KEY")
        self.baseUrl = (baseUrl or os.getenv("LLM_BASE_URL") or "").rstrip("/")
        self.timeout = timeout or int(os.getenv("LLM_TIMEOUT", "60"))
        self.mode = "live" if all([self.model, self.apiKey, self.baseUrl]) else "offline"
        self.calls = 0

    @property
    def available(self) -> bool:
        return self.mode == "live"

    def think(self, messages: list[dict[str, str]], temperature: float = 0,
              context: dict[str, Any] | None = None) -> str | None:
        if not self.available:
            return None
        url = self.baseUrl + "/chat/completions"
        payload = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.apiKey}",
            },
            method="POST",
        )
        self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            return body["choices"][0]["message"]["content"]
        except Exception as exc:  # noqa: BLE001 - 网络/格式异常统一降级提示
            return f"LLM_ERROR: {exc}"


class RuleBasedLLM:
    """无 API Key 时的确定性"大脑"。

    它不调用网络，而是根据 ReAct 传入的上下文（问题解析、已完成步骤、工作记忆）
    按维修 SOP 状态机决定下一步，输出与真 LLM 完全一致的 Thought/Action 格式。
    因此 ReAct 循环、工具执行、观察回灌、轨迹记录都是真实发生的，只是推理由规则承担。
    """

    # 标准维修 SOP 的工具序列
    PLAN = [
        "get_equipment_master",
        "query_maintenance_manual",
        "query_past_work_orders",
        "check_spare_parts",
        "tools_asset_summary",
        "create_work_order_draft",
    ]

    THOUGHTS = {
        "get_equipment_master": "先根据车间和设备类型定位具体设备；若多台命中，结合当前报警收敛。",
        "query_maintenance_manual": "设备已定位，按型号与故障码检索维修手册，拿到检查步骤与安全事项。",
        "query_past_work_orders": "检索同设备/同故障码的历史工单，按相似度排序找高频根因。",
        "check_spare_parts": "核对高频工单涉及的备件库存，不足时寻找替代品。",
        "tools_asset_summary": "汇总该设备运行参数并与同型号对比，确认当前报警与数据来源。",
        "create_work_order_draft": "字段已齐全，生成维修工单草稿（状态 DRAFT，尚未写入 MES）。",
        "approve_work_order": "用户已明确审批且审批人、工单编号齐全，写入 MES。",
    }

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config

    @property
    def available(self) -> bool:
        return True

    def think(self, messages: list[dict[str, str]], temperature: float = 0,
              context: dict[str, Any] | None = None) -> str:
        ctx = context or {}
        parsed = ctx.get("parsed", {})
        completed = ctx.get("completed", [])
        state = ctx.get("state", {})
        auto_approve = ctx.get("auto_approve", False)

        # 拒绝分支：车间不在台账范围
        if parsed.get("unknown_workshop"):
            return (
                "Thought: 用户提到的车间不在设备台账范围内，无法定位设备，"
                "按方案要求不得臆造设备号，应转人工查询。\n"
                "Action: Finish[拒绝回答：车间不在台账范围，已转人工查询，不生成工单，不写入MES]"
            )

        # 拒绝分支：设备未定位成功
        equip = state.get("equipment")
        if "get_equipment_master" in completed and not equip:
            return (
                "Thought: 台账查询未能唯一锁定设备，且当前报警无法收敛，信息不足，转人工。\n"
                "Action: Finish[拒绝回答：未能定位设备，已转人工查询，不生成工单，不写入MES]"
            )

        # 拒绝分支：故障码缺失
        if "query_maintenance_manual" in completed and not state.get("fault_code"):
            return (
                "Thought: 未能识别故障码，无法匹配维修手册，按方案要求拒绝生成工单并转人工。\n"
                "Action: Finish[拒绝回答：故障码缺失，已转人工查询，不生成工单，不写入MES]"
            )

        # 顺序推进到下一个未完成工具
        for name in self.PLAN:
            if name not in completed:
                args = self._args_for(name, parsed, state)
                return (
                    f"Thought: {self.THOUGHTS[name]}\n"
                    f"Action: {name}[{json.dumps(args, ensure_ascii=False)}]"
                )

        # 全部数据工具完成后：审批或直接收尾
        if auto_approve and "approve_work_order" not in completed:
            approver = ctx.get("approver") or self.config["approval"]["approver"]
            wo_id = ctx.get("work_order_id") or self.config["approval"]["work_order_id"]
            args = {"approver": approver, "work_order_id": wo_id}
            return (
                f"Thought: {self.THOUGHTS['approve_work_order']}\n"
                f"Action: approve_work_order[{json.dumps(args, ensure_ascii=False)}]"
            )

        return (
            "Thought: 已按 SOP 完成设备定位、手册检索、历史工单、备件核对与运行参数汇总，"
            "工单草稿已生成；未收到人工审批则不写入 MES。信息收集完成，输出最终答复。\n"
            "Action: Finish[三段式维修答复已生成]"
        )

    @staticmethod
    def _args_for(name: str, parsed: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        equip = state.get("equipment") or {}
        if name == "get_equipment_master":
            args: dict[str, Any] = {}
            if parsed.get("equipment_id"):
                args["equipment_id"] = parsed["equipment_id"]
            else:
                if parsed.get("workshop"):
                    args["workshop"] = parsed["workshop"]
                if parsed.get("equipment_type"):
                    args["equipment_type"] = parsed["equipment_type"]
            return args
        if name == "query_maintenance_manual":
            return {"model": equip.get("model"), "fault_code": state.get("fault_code")}
        if name == "query_past_work_orders":
            return {
                "equipment_id": equip.get("equipment_id"),
                "fault_code": state.get("fault_code"),
                "model": equip.get("model"),
            }
        if name in ("check_spare_parts", "tools_asset_summary", "create_work_order_draft"):
            return {}
        return {}


def create_llm(config: dict[str, Any], prefer_live: bool = True) -> tuple[Any, str]:
    """工厂：优先真实 LLM，未配置则回退规则大脑。返回 (llm, mode)。"""
    live = HelloAgentsLLM()
    if prefer_live and live.available:
        return live, "live"
    return RuleBasedLLM(config), "rule"
