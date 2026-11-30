#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一 Agent 编排层（ReAct 版）。

遵循 Hello-Agents 第4章 ReActAgent 范式：由 LLM（或规则大脑）在
Thought→Action→Observation 循环中自主决定调用哪些工具，而不是硬编码 if-else。
对外保持与原版一致的 run() 接口与三段式回答，兼容 web / 验收 / MCP。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from llm_client import create_llm
from mes_adapter import MESAdapter
from react_agent import ReActAgent
from tool_executor import build_executor
from tools import ToolRegistry

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "agent" / "config.json").read_text(encoding="utf-8"))


class MaintenanceAgent:
    def __init__(self, prefer_live_llm: bool = True, adapter: MESAdapter | None = None) -> None:
        self.registry = ToolRegistry(ROOT, adapter=adapter)
        self.config = CONFIG
        self.executor = build_executor(self.registry, CONFIG)
        self.llm, self.llm_mode = create_llm(CONFIG, prefer_live=prefer_live_llm)
        self.react = ReActAgent(self.llm, self.executor)

    # ---------------------------------------------------------- 意图解析
    def _parse_request(self, text: str) -> dict[str, Any]:
        workshop = next(
            (w for w in self.config["workshop_keywords"] if w in text), None
        )
        mentioned = re.search(r"([A-Za-z]\d+)\s*车间", text)
        unknown_workshop = (
            mentioned.group(0).replace(" ", "") if mentioned and not workshop else None
        )
        eq_type = next(
            (t for t in self.config["equipment_type_keywords"] if t in text), None
        )
        m = re.search(r"EQ-[A-Z0-9-]+", text.upper())
        equipment_id = m.group(0) if m else None
        fault_code = next(
            (
                code for code, aliases in self.config["fault_code_aliases"].items()
                if any(a in text.upper() for a in aliases)
            ),
            None,
        )
        return {
            "workshop": workshop, "unknown_workshop": unknown_workshop,
            "equipment_type": eq_type,
            "equipment_id": equipment_id, "fault_code": fault_code,
        }

    # ---------------------------------------------------------- 主流程
    def run(self, user_request: str, *, auto_approve: bool = False,
            approver: str | None = None, work_order_id: str | None = None) -> dict[str, Any]:
        parsed = self._parse_request(user_request)
        result = self.react.run(
            user_request, parsed=parsed, auto_approve=auto_approve,
            approver=approver, work_order_id=work_order_id,
        )
        state = self.executor.state
        equip = state.get("equipment")
        final_answer = result["final_answer"] or ""

        # ---------- 拒绝 / 转人工路径 ----------
        if not equip:
            reason = parsed.get("unknown_workshop") or (
                "车间不在台账范围" if parsed.get("unknown_workshop")
                else (final_answer or "未能定位设备")
            )
            answer = (
                "## 设备状态\n"
                f"{reason}，已转人工查询。\n\n"
                "## 检查项目\n无可用维修手册信息，不生成检查项目。\n\n"
                "## 执行流程\n信息不足，拒绝生成维修工单草稿，也不会写入 MES。\n"
            )
            return {
                "identified": {"status": "escalated", "reason": reason},
                "answer": answer, "draft": None, "approval": None,
                "tool_order": self.registry.tool_call_order(), "parsed": parsed,
                "trajectory": result["trajectory"], "llm_mode": result["llm_mode"],
                "data_source": self.registry.data_source,
            }

        # 故障码缺失（手册未命中也会由工具执行器清空 fault_code）
        if not state.get("fault_code"):
            answer = (
                "## 设备状态\n"
                f"已定位设备 {equip['equipment_id']}，但未能识别故障码，已转人工查询。\n\n"
                "## 检查项目\n无可用维修手册信息。\n\n"
                "## 执行流程\n拒绝生成维修工单草稿，也不会写入 MES。\n"
            )
            return {
                "identified": {"status": "escalated", "reason": "故障码缺失"},
                "answer": answer, "draft": None, "approval": None,
                "tool_order": self.registry.tool_call_order(), "parsed": parsed,
                "trajectory": result["trajectory"], "llm_mode": result["llm_mode"],
                "data_source": self.registry.data_source,
            }

        answer = self._render_answer(state)
        identified = {
            "status": "ok",
            "equipment_id": equip["equipment_id"],
            "model": equip["model"],
            "station": equip["station"],
            "fault_code": state["fault_code"],
            "alarm_UDI": (state.get("alarm") or {}).get("UDI"),
        }
        return {
            "identified": identified,
            "answer": answer,
            "draft": state.get("draft"),
            "approval": state.get("approval") or {"status": "NOT_SUBMITTED", "escalate": True},
            "tool_order": self.registry.tool_call_order(),
            "retrieval_levels": [e["retrieval_level"] for e in self.registry.log
                                 if e["category"] == "tool"],
            "parsed": parsed,
            "trajectory": result["trajectory"],
            "llm_mode": result["llm_mode"],
            "reasoning_steps": result["steps"],
            "data_source": self.registry.data_source,
        }

    # ---------------------------------------------------------- 回答渲染
    @staticmethod
    def _render_answer(state: dict[str, Any]) -> str:
        equip = state["equipment"]
        fault_code = state["fault_code"]
        manual = state.get("manual") or {}
        history = state.get("history") or {}
        parts = state.get("parts") or {}
        summary = state.get("summary") or {}
        draft = state.get("draft")
        approval = state.get("approval") or {}

        top_order = history["orders"][0] if history.get("orders") else None
        root_cause = top_order["root_cause"] if top_order else "待现场确认"
        sec = manual["sections"][0] if manual.get("sections") else {}
        safety = sec.get("safety_notice", "按设备安全操作规程执行")
        repair_action = sec.get("repair_action", "现场确认后执行维修")

        lines: list[str] = []
        lines.append("## 设备状态")
        lines.append(
            f"- 识别设备：{equip['workshop']} / {equip['equipment_id']}"
            f"（{equip['equipment_name']}，型号 {equip['model']}），"
            f"工位 {equip['station']} [台账 {equip['equipment_id']}]"
        )
        lines.append(
            f"- 当前报警：{fault_code}；来源 [运行参数 UDI "
            f"{summary['latest']['UDI'] if summary.get('status') == 'ok' else 'N/A'}]，"
            f"时间 {summary['latest']['event_time'] if summary.get('status') == 'ok' else 'N/A'}"
        )
        if summary.get("status") == "ok":
            s = summary["summary"]
            lines.append(
                f"- 运行参数摘要：过程温度均值 {s['process_temp_k']['avg']} K，"
                f"转速均值 {s['rotational_speed_rpm']['avg']} rpm，"
                f"扭矩均值 {s['torque_nm']['avg']} Nm，"
                f"刀具磨损均值 {s['tool_wear_min']['avg']} min"
            )
            peers = "；".join(
                f"{p['equipment_id']} {p['avg_process_temp_k']} K"
                for p in summary.get("top3_same_model", [])
            )
            lines.append(f"- 同型号 top-3（按过程温度均值）：{peers}")
        lines.append(
            f"- 数据声明：{summary['latest']['source'] if summary.get('status') == 'ok' else 'N/A'}；"
            "该运行参数为教学模拟合成数据，非真实 CNC 历史记录，不能替代维修知识。"
        )
        lines.append("")

        lines.append("## 检查项目")
        lines.append(
            f"- 检查依据：[手册 {sec.get('manual_id', 'N/A')} "
            f"§{sec.get('section', fault_code)}]，"
            f"交底章节：{sec.get('handover_section', 'N/A')}"
        )
        for i, item in enumerate(
            [re.sub(r"^\d+\)\s*", "", s.strip())
             for s in sec.get("check_steps", "").split("；") if s.strip()], 1
        ):
            lines.append(f"{i}. {item}")
        lines.append(
            f"- 高频根因：{root_cause} "
            f"[历史工单 {history['orders'][0]['order_id'] if history.get('orders') else 'N/A'}]"
        )
        lines.append(f"- 安全事项：{safety}")
        lines.append("")

        lines.append("## 执行流程")
        lines.append("1. 历史工单相似度排序（top-3）：")
        for o in history.get("orders", [])[:3]:
            lines.append(
                f"   - {o['order_id']}｜相似度 {o['similarity']}｜{o['fault_code']}"
                f"｜根因 {o['root_cause']}｜来源 {o['source']}"
            )
        if not history.get("orders"):
            lines.append("   - 无匹配工单，已转人工查询")
        lines.append("2. 备件核对：")
        for item in parts.get("items", []):
            if item.get("status") == "insufficient":
                lines.append(
                    f"   - {item['part_id']} {item['part_name']} 库存 {item['qty']}{item['unit']}"
                    f" < 安全库存 {item['safety_stock']}；建议备选 {item.get('substitute') or '人工确认'}"
                    f" [库位 {item['bin_location']}]"
                )
            else:
                lines.append(
                    f"   - {item.get('part_id')} {item.get('part_name', '未找到')}"
                    f" 状态 {item.get('status')}｜库位 {item.get('bin_location', 'N/A')}"
                )
        lines.append(f"3. 维修动作：{repair_action}")
        if draft:
            lines.append(
                f"4. 已生成工单草稿 {draft['draft_id']}（状态 {draft['status']}），关键字段齐全。"
            )
            if approval.get("status") == "POSTED":
                lines.append(
                    f"5. 人工审批通过（审批人 {approval['entry']['approver']}），"
                    f"已写入 MES：{approval['entry']['work_order_id']}。"
                )
            else:
                lines.append(
                    "5. 未收到人工审批（审批人 + 工单编号），**不写入 MES**；待审批后方可执行写入。"
                )
        else:
            lines.append("4. 关键字段不全，未生成工单草稿，不写入 MES。")
        return "\n".join(lines)
