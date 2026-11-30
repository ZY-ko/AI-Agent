#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一设备仿真实操状态机（仅标准库）。

对 EQ-C4-003 的 HDF 散热失效报警做完整的现场维修闭环：
断电挂牌 → 检查项 1/2/3 → 更换散热部件 → 复位报警 → 双人试机 → 恢复生产。

安全与控制规则（对应方案 3.1 / 3.3 / 3.6）：
1. 未审批工单禁止任何现场操作（审批门禁延伸到实操环节）
2. 未断电挂牌禁止开盖检查
3. 备件库存不足时必须使用替代品，并留痕
4. 试机必须由不同于操作人的复核人签字
5. 步骤不可跳跃，全部写入操作日志
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "outputs" / "device_state.json"
AUDIT_FILE = ROOT / "outputs" / "mes_write_audit.json"
LOCK = threading.RLock()

DEVICE_ID = "EQ-C4-003"
FAULT = "HDF"

STEP_DEFS = [
    {"id": "lockout", "name": "断电挂牌", "detail": "断开电源并挂上警示牌，方可开盖", "require_reviewer": False},
    {"id": "check_fan", "name": "检查冷却风扇与散热风道", "detail": "手册 §HDF 检查项 1", "require_reviewer": False},
    {"id": "measure_temp", "name": "测量进出风口温差", "detail": "手册 §HDF 检查项 2", "require_reviewer": False},
    {"id": "check_oil", "name": "检查液压油温与油位", "detail": "手册 §HDF 检查项 3", "require_reviewer": False},
    {"id": "replace_part", "name": "更换散热部件", "detail": "SP-012 冷却风扇（不足则用 SP-013 替代品）", "require_reviewer": False},
    {"id": "reset_alarm", "name": "复位报警", "detail": "清除 HDF 报警标志", "require_reviewer": False},
    {"id": "test_run", "name": "试机验证（双人复核）", "detail": "复核人必须不同于操作人", "require_reviewer": True},
    {"id": "complete", "name": "恢复生产", "detail": "设备转入正常运行状态", "require_reviewer": False},
]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def initial_state() -> dict[str, Any]:
    return {
        "equipment_id": DEVICE_ID,
        "fault_code": FAULT,
        "device_state": "ALARM",
        "approved": False,
        "approved_work_order": None,
        "steps": [
            {"id": s["id"], "name": s["name"], "status": "pending",
             "operator": None, "reviewer": None, "at": None, "note": ""}
            for s in STEP_DEFS
        ],
        "metrics": {
            "process_temp_k": 308.09,
            "rotational_speed_rpm": 1500.0,
            "torque_nm": 40.24,
            "tool_wear_min": 124.48,
        },
        "parts_consumed": [],
        "log": [],
    }


def load_state() -> dict[str, Any]:
    with LOCK:
        if STATE_FILE.exists():
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return initial_state()


def _save(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _log(state: dict[str, Any], action: str, result: str,
         operator: str | None, reviewer: str | None = None) -> None:
    state["log"].append({
        "seq": len(state["log"]) + 1,
        "at": _now(),
        "action": action,
        "result": result,
        "operator": operator,
        "reviewer": reviewer,
    })


def _sync_approval(state: dict[str, Any]) -> None:
    """从 MES 审计日志同步审批状态（审批门禁延伸到现场操作）。"""
    entries = []
    if AUDIT_FILE.exists():
        entries = json.loads(AUDIT_FILE.read_text(encoding="utf-8") or "[]")
    match = next(
        (e for e in entries if e.get("equipment_id") == DEVICE_ID and e.get("approver")),
        None,
    )
    if match:
        state["approved"] = True
        state["approved_work_order"] = match.get("work_order_id")
    else:
        # 审计记录被清除/撤销时，审批门禁必须同步收回，不允许沿用缓存的通过状态
        state["approved"] = False
        state["approved_work_order"] = None


def reset() -> dict[str, Any]:
    with LOCK:
        state = initial_state()
        _sync_approval(state)
        _save(state)
        return state


def execute(action: str, operator: str | None,
            reviewer: str | None = None, part_id: str | None = None) -> dict[str, Any]:
    """执行一步实操；返回 {'ok': bool, 'message': str, 'state': ...}。"""
    with LOCK:
        state = load_state()
        _sync_approval(state)

        if not state["approved"]:
            msg = "工单未审批，禁止现场操作。请先在上方审批并写入 MES。"
            _log(state, action, "拒绝：" + msg, operator, reviewer)
            _save(state)
            return {"ok": False, "message": msg, "state": state}

        idx = next((i for i, s in enumerate(state["steps"]) if s["id"] == action), None)
        if idx is None:
            return {"ok": False, "message": f"未知操作：{action}", "state": state}

        done = [s["status"] == "done" for s in state["steps"]]
        if done[idx]:
            return {"ok": False, "message": "该步骤已完成，不可重复执行", "state": state}
        if idx > 0 and not all(done[:idx]):
            return {
                "ok": False,
                "message": f"步骤不可跳跃，请先完成「{state['steps'][idx-1]['name']}」",
                "state": state,
            }
        if not operator:
            return {"ok": False, "message": "操作人不能为空", "state": state}

        definition = STEP_DEFS[idx]
        if definition["require_reviewer"]:
            if not reviewer:
                return {"ok": False, "message": "试机必须填写复核人", "state": state}
            if reviewer.strip() == operator.strip():
                return {
                    "ok": False,
                    "message": "复核人不得与操作人相同（双人复核要求）",
                    "state": state,
                }

        note = ""
        if action == "replace_part":
            import csv
            with (ROOT / "data" / "spare_parts.csv").open(encoding="utf-8-sig") as fh:
                parts = {r["part_id"]: r for r in csv.DictReader(fh)}
            chosen = part_id or "SP-012"
            row = parts.get(chosen)
            if not row:
                return {"ok": False, "message": f"备件 {chosen} 不存在", "state": state}
            if int(row["qty"]) < int(row["safety_stock"]):
                substitute = row["substitute_part_id"]
                if chosen != substitute:
                    return {
                        "ok": False,
                        "message": f"{chosen} 库存 {row['qty']} 低于安全库存 {row['safety_stock']}，"
                                   f"必须使用替代品 {substitute}",
                        "state": state,
                    }
            state["parts_consumed"].append({
                "part_id": chosen, "part_name": row["part_name"],
                "qty": 1, "bin_location": row["bin_location"],
            })
            note = f"领用 {chosen} {row['part_name']} 1 件，库位 {row['bin_location']}"
            state["metrics"]["process_temp_k"] = 303.2
            state["metrics"]["torque_nm"] = 38.6

        if action == "reset_alarm":
            state["fault_code"] = None
            state["metrics"]["process_temp_k"] = 302.1
            note = "HDF 报警标志已清除"

        if action == "test_run":
            state["metrics"]["process_temp_k"] = 301.4
            state["metrics"]["torque_nm"] = 37.8
            note = f"试机通过，操作人 {operator}，复核人 {reviewer}"

        if action == "complete":
            state["device_state"] = "NORMAL"
            note = "设备恢复正常运行"

        step = state["steps"][idx]
        step["status"] = "done"
        step["operator"] = operator
        step["reviewer"] = reviewer
        step["at"] = _now()
        step["note"] = note

        if idx + 1 < len(state["steps"]):
            state["device_state"] = {
                "lockout": "LOCKED_OUT", "check_fan": "INSPECTING",
                "measure_temp": "INSPECTING", "check_oil": "INSPECTING",
                "replace_part": "REPAIRING", "reset_alarm": "STANDBY",
                "test_run": "TESTING",
            }.get(action, state["device_state"])

        _log(state, step["name"], note or "完成", operator, reviewer)
        _save(state)
        return {"ok": True, "message": f"已完成：{step['name']}", "state": state}
