#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工具执行器：遵循 Hello-Agents 第4章 ToolExecutor 的接口约定。

把场景一的 7 个工具注册到工具箱，供 ReAct Agent 通过 Action 调用。
与教程单字符串输入不同，这里 Action 参数用 JSON 对象承载多参数。
每个工具执行后把结构化结果写入工作记忆 state，供后续推理步骤使用。
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from tools import ToolRegistry


class ToolExecutor:
    """工具注册与执行器。"""

    def __init__(self, registry: ToolRegistry, config: dict[str, Any]) -> None:
        self.registry = registry
        self.config = config
        self.tools: dict[str, dict[str, Any]] = {}
        # 工作记忆：ReAct 各步之间传递的结构化信息
        self.state: dict[str, Any] = {}

    def register_tool(self, name: str, description: str, func: Callable[[dict], dict]) -> None:
        self.tools[name] = {"description": description, "func": func}

    def get_tool(self, name: str) -> Callable[[dict], dict] | None:
        return self.tools.get(name, {}).get("func")

    def get_available_tools(self) -> str:
        return "\n".join(
            f"- {name}: {info['description']}" for name, info in self.tools.items()
        )

    def run_action(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """按工具名执行，返回结构化结果。"""
        func = self.get_tool(name)
        if not func:
            return {"status": "error", "error": f"未找到名为 '{name}' 的工具。"}
        return func(args or {})


def build_executor(registry: ToolRegistry, config: dict[str, Any]) -> ToolExecutor:
    """把场景一 7 个工具注册进执行器，并绑定工作记忆。"""
    ex = ToolExecutor(registry, config)
    state = ex.state

    # ---------------- 1 设备台账（含报警收敛） ----------------
    def get_equipment_master(args: dict[str, Any]) -> dict[str, Any]:
        if args.get("equipment_id"):
            res = registry.get_equipment_master(equipment_id=args["equipment_id"])
        else:
            res = registry.get_equipment_master(
                workshop=args.get("workshop"), equipment_type=args.get("equipment_type")
            )
        if res.get("status") == "ambiguous":
            alarm = registry.find_current_alarm(
                [c["equipment_id"] for c in res["candidates"]]
            )
            if alarm:
                res = registry.get_equipment_master(
                    equipment_id=alarm["mapped_equipment_id"]
                )
        if res.get("status") != "ok":
            state["equipment"] = None
            return {"status": "not_found", "observation": f"台账未定位设备：{res.get('error', '信息不足')}"}

        equip = res["data"]
        state["equipment"] = equip
        alarm = registry.find_current_alarm([equip["equipment_id"]])
        if not alarm:
            failures = [
                r for r in registry.telemetry
                if r["mapped_equipment_id"] == equip["equipment_id"]
                and r["machine_failure"] == "1"
            ]
            alarm = max(failures, key=lambda r: r["event_time"]) if failures else None
        state["alarm"] = alarm
        state["fault_code"] = registry.fault_code_of(alarm) if alarm else None
        return {
            "status": "ok",
            "observation": (
                f"定位设备 {equip['equipment_id']}（{equip['model']}），"
                f"工位 {equip['station']}；当前报警 UDI="
                f"{alarm['UDI'] if alarm else 'N/A'}，故障码 {state['fault_code']}"
            ),
        }

    # ---------------- 2 维修手册 ----------------
    def query_maintenance_manual(args: dict[str, Any]) -> dict[str, Any]:
        equip = state.get("equipment") or {}
        fault_code = args.get("fault_code") or state.get("fault_code")
        state["fault_code"] = fault_code
        res = registry.query_maintenance_manual(
            model=args.get("model") or equip.get("model"), fault_code=fault_code
        )
        state["manual"] = res
        if not res["sections"]:
            state["fault_code"] = None
            return {"status": "not_found", "observation": "未匹配到维修手册章节，故障码或型号不匹配。"}
        sec = res["sections"][0]
        return {
            "status": "ok",
            "observation": (
                f"手册 {sec['manual_id']} §{sec['section']}，交底 {sec['handover_section']}；"
                f"检查步骤 {sec['check_steps']}；处理 {sec['repair_action']}；安全 {sec['safety_notice']}"
            ),
        }

    # ---------------- 3 历史工单 ----------------
    def query_past_work_orders(args: dict[str, Any]) -> dict[str, Any]:
        equip = state.get("equipment") or {}
        res = registry.query_past_work_orders(
            equipment_id=args.get("equipment_id") or equip.get("equipment_id"),
            fault_code=args.get("fault_code") or state.get("fault_code"),
            model=args.get("model") or equip.get("model"),
        )
        state["history"] = res
        if not res["orders"]:
            return {"status": "not_found", "observation": "无匹配历史工单。"}
        top = res["orders"][0]
        ranking = "；".join(
            f"{o['order_id']}({o['similarity']})" for o in res["orders"][:3]
        )
        return {
            "status": "ok",
            "observation": (
                f"历史工单 {len(res['orders'])} 条，相似度排序 {ranking}；"
                f"高频根因 {top['root_cause']}"
            ),
        }

    # ---------------- 4 备件库存 ----------------
    def check_spare_parts(args: dict[str, Any]) -> dict[str, Any]:
        history = state.get("history") or {}
        part_ids = args.get("part_ids") or list(dict.fromkeys(
            o["spare_part_id"] for o in history.get("orders", [])[:3]
        ))
        if not part_ids:
            part_ids = [
                r["spare_part_id"] for r in registry.work_orders
                if r["fault_code"] == state.get("fault_code")
            ][:1]
        res = registry.check_spare_parts(part_ids)
        state["parts"] = res
        summary = "；".join(
            f"{i['part_id']}={i['status']}"
            + (f"→替代{i['substitute']}" if i.get("substitute") else "")
            for i in res["items"]
        )
        return {"status": "ok", "observation": f"备件核对：{summary}"}

    # ---------------- 5 运行参数汇总 ----------------
    def tools_asset_summary(args: dict[str, Any]) -> dict[str, Any]:
        equip = state.get("equipment") or {}
        res = registry.tools_asset_summary(
            args.get("equipment_id") or equip.get("equipment_id"),
            args.get("model") or equip.get("model"),
        )
        state["summary"] = res
        if res.get("status") == "ok":
            if res["latest"].get("fault_code"):
                state["fault_code"] = res["latest"]["fault_code"]
            s = res["summary"]
            return {
                "status": "ok",
                "observation": (
                    f"汇总 {res['record_count']} 条运行参数，过程温度均值 {s['process_temp_k']['avg']}K，"
                    f"扭矩均值 {s['torque_nm']['avg']}Nm；当前故障码 {state['fault_code']}；"
                    f"来源 {res['latest']['source']}（教学模拟）"
                ),
            }
        return {"status": "not_found", "observation": "无运行参数记录。"}

    # ---------------- 6 生成工单草稿 ----------------
    def create_work_order_draft(args: dict[str, Any]) -> dict[str, Any]:
        equip = state.get("equipment") or {}
        manual_sec = (state.get("manual") or {}).get("sections", [])
        primary = manual_sec[0] if manual_sec else {}
        history = state.get("history") or {}
        parts = state.get("parts") or {}
        summary = state.get("summary") or {}
        top_order = history["orders"][0] if history.get("orders") else None

        check_items = [
            re.sub(r"^\d+\)\s*", "", s.strip())
            for s in primary.get("check_steps", "").split("；") if s.strip()
        ]
        refs = [
            f"台账 {equip.get('equipment_id')} ({equip.get('ledger_version')})",
            f"手册 {primary.get('manual_id', 'N/A')} §{primary.get('section', state.get('fault_code'))}",
            f"交底章节 {primary.get('handover_section', 'N/A')}",
        ]
        if top_order:
            refs.append(f"历史工单 {top_order['order_id']} 相似度{top_order['similarity']}")
        if summary.get("status") == "ok":
            refs.append(f"运行参数 UDI {summary['latest']['UDI']}")

        payload = {
            "equipment_id": equip.get("equipment_id"),
            "equipment_name": equip.get("equipment_name"),
            "model": equip.get("model"),
            "workshop": equip.get("workshop"),
            "station": equip.get("station"),
            "fault_code": state.get("fault_code"),
            "root_cause": top_order["root_cause"] if top_order else "待现场确认",
            "check_items": check_items,
            "repair_actions": primary.get("repair_action", "现场确认后执行维修"),
            "safety_notice": primary.get("safety_notice", "按设备安全操作规程执行"),
            "spare_parts": parts.get("items", []),
            "similarity_ranking": history.get("orders", [])[:3],
            "source_refs": refs,
            "data_disclaimer": config["data_disclaimer"],
        }
        res = registry.create_work_order_draft(payload, config["critical_draft_fields"])
        state["draft"] = res.get("draft")
        if res.get("status") == "ok":
            return {
                "status": "ok",
                "observation": (
                    f"生成草稿 {res['draft']['draft_id']}（DRAFT），关键字段齐全，未写入 MES。"
                ),
            }
        return {
            "status": "invalid",
            "observation": f"关键字段缺失 {res.get('missing')}，拒绝生成工单。",
        }

    # ---------------- 7 审批写入 MES ----------------
    def approve_work_order(args: dict[str, Any]) -> dict[str, Any]:
        draft = state.get("draft")
        if not draft:
            return {"status": "rejected", "observation": "无工单草稿可审批。"}
        res = registry.approve_work_order(
            draft, args.get("approver"), args.get("work_order_id")
        )
        state["approval"] = res
        if res.get("status") == "POSTED":
            return {
                "status": "POSTED",
                "observation": f"审批通过，已写入 MES：{res['entry']['work_order_id']}",
            }
        return {"status": "rejected", "observation": f"审批被拒：{res.get('error')}"}

    # ---------------- 注册 ----------------
    ex.register_tool(
        "get_equipment_master",
        "查询设备台账定位具体设备。参数JSON：equipment_id(设备编号) 或 workshop+equipment_type(车间+设备类型)。多台命中时自动结合当前报警收敛。返回设备信息与故障码。",
        get_equipment_master,
    )
    ex.register_tool(
        "query_maintenance_manual",
        "按型号与故障码检索维修手册。参数JSON：model(型号)、fault_code(故障码)，可留空由工作记忆推断。返回检查步骤、处理办法、安全事项、交底章节。",
        query_maintenance_manual,
    )
    ex.register_tool(
        "query_past_work_orders",
        "检索同设备历史工单并按相似度排序。参数JSON：equipment_id、fault_code、model，可留空由工作记忆推断。返回相似度排序与高频根因。",
        query_past_work_orders,
    )
    ex.register_tool(
        "check_spare_parts",
        "核对备件库存，不足时给替代品。参数JSON：part_ids(备件编号列表)，可留空自动取历史工单 top3 备件。返回库存状态与替代品。",
        check_spare_parts,
    )
    ex.register_tool(
        "tools_asset_summary",
        "汇总设备运行参数并与同型号 top-3 对比，确认当前报警与数据来源。参数JSON：equipment_id、model，可留空由工作记忆推断。",
        tools_asset_summary,
    )
    ex.register_tool(
        "create_work_order_draft",
        "用工作记忆中的设备/手册/工单/备件/参数信息生成维修工单草稿（DRAFT，不写MES）。参数JSON：通常为空 {}。关键字段缺失时拒绝。",
        create_work_order_draft,
    )
    ex.register_tool(
        "approve_work_order",
        "人工审批通过后把工单写入 MES。参数JSON：approver(审批人)、work_order_id(工单编号)，两者必须齐全，否则拒绝。",
        approve_work_order,
    )
    return ex
