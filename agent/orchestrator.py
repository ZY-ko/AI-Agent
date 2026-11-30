#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一 Agent 编排层：按 3.4 节顺序调用工具并按 3.1 节格式作答。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tools import ToolRegistry

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "agent" / "config.json").read_text(encoding="utf-8"))


class MaintenanceAgent:
    def __init__(self) -> None:
        self.registry = ToolRegistry(ROOT)
        self.config = CONFIG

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
        reg = self.registry
        parsed = self._parse_request(user_request)

        if parsed["unknown_workshop"]:
            reason = f"车间 {parsed['unknown_workshop']} 不在已知台账范围"
            answer = (
                "## 设备状态\n"
                f"{reason}，已转人工查询。\n\n"
                "## 检查项目\n无可用维修手册信息，不生成检查项目。\n\n"
                "## 执行流程\n信息不足，拒绝生成维修工单草稿，也不会写入 MES。\n"
            )
            reg._record("intent_resolution", {"workshop": parsed["unknown_workshop"]},
                        "人工查询", reason, category="internal")
            return {
                "identified": {"status": "escalated", "reason": reason},
                "answer": answer, "draft": None, "approval": None,
                "tool_order": reg.tool_call_order(), "parsed": parsed,
            }

        # 1) 设备台账（唯一性不足时结合当前报警收敛）
        if parsed["equipment_id"]:
            eq_result = reg.get_equipment_master(equipment_id=parsed["equipment_id"])
        else:
            eq_result = reg.get_equipment_master(
                workshop=parsed["workshop"], equipment_type=parsed["equipment_type"]
            )
        if eq_result["status"] == "ambiguous":
            alarm = reg.find_current_alarm(
                [c["equipment_id"] for c in eq_result["candidates"]]
            )
            if alarm:
                eq_result = reg.get_equipment_master(
                    equipment_id=alarm["mapped_equipment_id"]
                )

        if eq_result["status"] != "ok":
            answer = (
                "## 设备状态\n"
                f"未能定位设备（{eq_result.get('error', '设备不存在或信息不足')}），"
                "已转人工查询。\n\n"
                "## 检查项目\n无可用维修手册信息，不生成检查项目。\n\n"
                "## 执行流程\n信息不足，拒绝生成维修工单草稿，也不会写入 MES。\n"
            )
            return {
                "identified": {"status": "escalated", "reason": eq_result.get("error")},
                "answer": answer, "draft": None, "approval": None,
                "tool_order": reg.tool_call_order(), "parsed": parsed,
            }

        equipment = eq_result["data"]
        eid = equipment["equipment_id"]

        # 当前报警（意图解析的内部步骤，不计入工具顺序）
        alarm = reg.find_current_alarm([eid])
        if not alarm:
            device_failures = [
                r for r in reg.telemetry
                if r["mapped_equipment_id"] == eid and r["machine_failure"] == "1"
            ]
            alarm = max(device_failures, key=lambda r: r["event_time"]) if device_failures else None

        # 2) 维修手册
        fault_code = parsed["fault_code"] or (
            reg.fault_code_of(alarm) if alarm else None
        )
        if not fault_code:
            answer = (
                "## 设备状态\n"
                f"已定位设备 {eid}，但未能识别故障码，已转人工查询。\n\n"
                "## 检查项目\n无可用维修手册信息。\n\n"
                "## 执行流程\n拒绝生成维修工单草稿，也不会写入 MES。\n"
            )
            return {
                "identified": {"status": "escalated", "reason": "故障码缺失"},
                "answer": answer, "draft": None, "approval": None,
                "tool_order": reg.tool_call_order(), "parsed": parsed,
            }

        manual = reg.query_maintenance_manual(model=equipment["model"], fault_code=fault_code)

        # 3) 历史工单（相似度排序）
        history = reg.query_past_work_orders(eid, fault_code, equipment["model"])

        # 4) 备件库存
        part_ids = list(dict.fromkeys(
            o["spare_part_id"] for o in history["orders"][:3]
        ))
        if not part_ids:
            part_ids = [
                r["spare_part_id"] for r in reg.work_orders
                if r["fault_code"] == fault_code
            ][:1]
        parts = reg.check_spare_parts(part_ids)

        # 5) 运行参数汇总 + 同型号 top-3
        summary = reg.tools_asset_summary(eid, equipment["model"])
        if summary["status"] == "ok" and summary["latest"]["fault_code"]:
            fault_code = summary["latest"]["fault_code"]

        primary = manual["sections"][0] if manual["sections"] else {}
        check_items = [
            re.sub(r"^\d+\)\s*", "", s.strip())
            for s in primary.get("check_steps", "").split("；") if s.strip()
        ]
        safety = primary.get("safety_notice", "按设备安全操作规程执行")
        repair_action = primary.get("repair_action", "现场确认后执行维修")
        top_order = history["orders"][0] if history["orders"] else None
        root_cause = top_order["root_cause"] if top_order else "待现场确认"

        refs = [
            f"台账 {eid} ({equipment['ledger_version']})",
            f"手册 {primary.get('manual_id', 'N/A')} §{primary.get('section', fault_code)}",
            f"交底章节 {primary.get('handover_section', 'N/A')}",
        ]
        if top_order:
            refs.append(
                f"历史工单 {top_order['order_id']} 相似度{top_order['similarity']}"
            )
        if summary["status"] == "ok":
            refs.append(f"运行参数 UDI {summary['latest']['UDI']}")

        draft_payload = {
            "equipment_id": eid,
            "equipment_name": equipment["equipment_name"],
            "model": equipment["model"],
            "workshop": equipment["workshop"],
            "station": equipment["station"],
            "fault_code": fault_code,
            "root_cause": root_cause,
            "check_items": check_items,
            "repair_actions": repair_action,
            "safety_notice": safety,
            "spare_parts": parts["items"],
            "similarity_ranking": history["orders"][:3],
            "source_refs": refs,
            "data_disclaimer": self.config["data_disclaimer"],
        }
        draft_result = reg.create_work_order_draft(
            draft_payload, self.config["critical_draft_fields"]
        )
        draft = draft_result.get("draft")

        # 6) 审批门禁
        approval: dict[str, Any] = {"status": "NOT_SUBMITTED", "escalate": True}
        if auto_approve and draft:
            approval = reg.approve_work_order(
                draft,
                approver or self.config["approval"]["approver"],
                work_order_id or self.config["approval"]["work_order_id"],
            )

        answer = self._render_answer(
            equipment, fault_code, manual, history, parts, summary,
            draft, approval, root_cause, repair_action, safety,
        )
        return {
            "identified": {
                "status": "ok", "equipment_id": eid, "model": equipment["model"],
                "station": equipment["station"], "fault_code": fault_code,
                "alarm_UDI": alarm["UDI"] if alarm else None,
            },
            "answer": answer,
            "draft": draft,
            "approval": approval,
            "tool_order": reg.tool_call_order(),
            "retrieval_levels": [e["retrieval_level"] for e in reg.log if e["category"] == "tool"],
            "parsed": parsed,
        }

    # ---------------------------------------------------------- 回答渲染
    @staticmethod
    def _render_answer(equipment, fault_code, manual, history, parts, summary,
                       draft, approval, root_cause, repair_action, safety) -> str:
        lines: list[str] = []
        lines.append("## 设备状态")
        lines.append(
            f"- 识别设备：{equipment['workshop']} / {equipment['equipment_id']}"
            f"（{equipment['equipment_name']}，型号 {equipment['model']}），"
            f"工位 {equipment['station']} [台账 {equipment['equipment_id']}]"
        )
        lines.append(
            f"- 当前报警：{fault_code}；来源 [运行参数 UDI "
            f"{summary['latest']['UDI'] if summary['status'] == 'ok' else 'N/A'}]，"
            f"时间 {summary['latest']['event_time'] if summary['status'] == 'ok' else 'N/A'}"
        )
        if summary["status"] == "ok":
            s = summary["summary"]
            lines.append(
                f"- 运行参数摘要：过程温度均值 {s['process_temp_k']['avg']} K，"
                f"转速均值 {s['rotational_speed_rpm']['avg']} rpm，"
                f"扭矩均值 {s['torque_nm']['avg']} Nm，"
                f"刀具磨损均值 {s['tool_wear_min']['avg']} min"
            )
            peers = "；".join(
                f"{p['equipment_id']} {p['avg_process_temp_k']} K"
                for p in summary["top3_same_model"]
            )
            lines.append(f"- 同型号 top-3（按过程温度均值）：{peers}")
        lines.append(
            f"- 数据声明：{summary['latest']['source'] if summary['status'] == 'ok' else 'N/A'}；"
            "该运行参数为教学模拟合成数据，非真实 CNC 历史记录，不能替代维修知识。"
        )
        lines.append("")

        lines.append("## 检查项目")
        sec = manual["sections"][0] if manual["sections"] else {}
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
        lines.append(f"- 高频根因：{root_cause} [历史工单 {history['orders'][0]['order_id'] if history['orders'] else 'N/A'}]")
        lines.append(f"- 安全事项：{safety}")
        lines.append("")

        lines.append("## 执行流程")
        lines.append("1. 历史工单相似度排序（top-3）：")
        for o in history["orders"][:3]:
            lines.append(
                f"   - {o['order_id']}｜相似度 {o['similarity']}｜{o['fault_code']}"
                f"｜根因 {o['root_cause']}｜来源 {o['source']}"
            )
        if not history["orders"]:
            lines.append("   - 无匹配工单，已转人工查询")
        lines.append("2. 备件核对：")
        for item in parts["items"]:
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
                f"4. 已生成工单草稿 {draft['draft_id']}（状态 {draft['status']}），"
                "关键字段齐全。"
            )
            if approval["status"] == "POSTED":
                lines.append(
                    f"5. 人工审批通过（审批人 {approval['entry']['approver']}），"
                    f"已写入 MES：{approval['entry']['work_order_id']}。"
                )
            else:
                lines.append(
                    "5. 未收到人工审批（审批人 + 工单编号），**不写入 MES**；"
                    "待审批后方可执行写入。"
                )
        else:
            lines.append("4. 关键字段不全，未生成工单草稿，不写入 MES。")
        return "\n".join(lines)
