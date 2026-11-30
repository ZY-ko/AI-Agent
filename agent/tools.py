#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一 Agent 工具层（截图 3.3 节的 7 个工具）。

数据访问统一走 mes_adapter.MESAdapter：
  - local 后端：读本地 CSV（教学模拟，默认，零依赖可复现）
  - http  后端：通过 REST 调用真实 MES，切换只改配置、不动本文件
每次调用都写入 ToolRegistry.log，供 3.4 节“调用顺序”与“四级检索”验收使用。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from mes_adapter import MESAdapter, build_adapter

RETRIEVAL_LEVELS = ["前缀匹配", "严格匹配", "语义相似", "人工查询"]


class ToolRegistry:
    def __init__(self, root: Path, adapter: MESAdapter | None = None):
        self.root = Path(root)
        self.data_dir = self.root / "data"
        self.output_dir = self.root / "outputs"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.log: list[dict[str, Any]] = []
        self.mes_path = self.output_dir / "mes_write_audit.json"
        self.mes_log: list[dict[str, Any]] = []
        if self.mes_path.exists():
            self.mes_log = json.loads(self.mes_path.read_text(encoding="utf-8"))

        # 数据入口：外部可注入适配器；未注入则按配置/环境变量构建
        self.adapter = adapter or build_adapter(self.root)
        self.equipment = self.adapter.load_table("equipment_master")
        self.manual = self.adapter.load_table("maintenance_manual")
        self.work_orders = self.adapter.load_table("work_orders")
        self.spare_parts = self.adapter.load_table("spare_parts")
        self.telemetry = self.adapter.load_table("telemetry_synthetic")

    # ------------------------------------------------------------ 基础工具
    @property
    def data_source(self) -> dict[str, Any]:
        """数据源自述，供回答依据标注与审计使用。"""
        return self.adapter.describe()

    def _record(
        self,
        tool: str,
        args: dict[str, Any],
        retrieval_level: str,
        summary: str,
        *,
        category: str = "tool",
    ) -> None:
        self.log.append(
            {
                "seq": len(self.log) + 1,
                "category": category,
                "tool": tool,
                "args": args,
                "retrieval_level": retrieval_level,
                "summary": summary,
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

    def tool_call_order(self) -> list[str]:
        return [e["tool"] for e in self.log if e["category"] == "tool"]

    @staticmethod
    def _fault_code_of(row: dict[str, str]) -> str | None:
        for code in ("TWF", "HDF", "PWF", "OSF", "RNF"):
            if row.get(code) == "1":
                return code
        return None

    # --------------------------------------------------- 1 设备台账查询
    def get_equipment_master(
        self,
        equipment_id: str | None = None,
        workshop: str | None = None,
        equipment_type: str | None = None,
    ) -> dict[str, Any]:
        args = {
            "equipment_id": equipment_id, "workshop": workshop, "equipment_type": equipment_type
        }
        if equipment_id:
            hits = [r for r in self.equipment if r["equipment_id"] == equipment_id]
            level = "严格匹配"
        else:
            hits = [
                r for r in self.equipment
                if (not workshop or r["workshop"] == workshop)
                and (not equipment_type or equipment_type in r["equipment_name"])
            ]
            level = "前缀匹配" if hits else "人工查询"
            if len(hits) != 1:
                self._record("get_equipment_master", args, level,
                             f"命中 {len(hits)} 台候选设备，需结合报警进一步定位或转人工")
                return {
                    "status": "ambiguous" if hits else "not_found",
                    "candidates": hits,
                    "retrieval_level": level,
                    "escalate": True,
                }
        if not hits:
            self._record("get_equipment_master", args, "人工查询", "设备不存在，转人工")
            return {
                "status": "not_found", "candidates": [], "retrieval_level": "人工查询",
                "error": "设备不存在，转人工", "escalate": True,
            }
        self._record("get_equipment_master", args, level,
                     f"命中设备 {hits[0]['equipment_id']} ({hits[0]['model']})")
        return {"status": "ok", "data": hits[0], "retrieval_level": level, "escalate": False}

    # --------------------------------------------------- 2 维修手册检索
    def query_maintenance_manual(
        self,
        model: str | None = None,
        fault_code: str | None = None,
        symptom: str | None = None,
    ) -> dict[str, Any]:
        args = {"model": model, "fault_code": fault_code, "symptom": symptom}
        hits = [
            r for r in self.manual
            if (not model or r["model"] == model)
            and (not fault_code or r["fault_code"] == fault_code)
        ]
        if hits:
            level = "严格匹配"
        elif symptom:
            words = [w for w in symptom.split() if w]
            hits = [
                r for r in self.manual
                if any(w in r["symptom"] or w in r["fault_code"] for w in words)
            ]
            level = "语义相似" if hits else "人工查询"
        else:
            level = "人工查询"
        self._record("query_maintenance_manual", args, level,
                     f"返回 {len(hits)} 条手册章节（{level}）")
        return {
            "status": "ok" if hits else "not_found",
            "sections": hits,
            "retrieval_level": level,
            "escalate": not hits,
        }

    # --------------------------------------------------- 3 历史工单检索
    def query_past_work_orders(
        self,
        equipment_id: str | None,
        fault_code: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        args = {"equipment_id": equipment_id, "fault_code": fault_code, "model": model}
        if not equipment_id:
            self._record("query_past_work_orders", args, "人工查询",
                         "缺少设备编号，拒绝检索并转人工")
            return {
                "status": "invalid", "orders": [], "retrieval_level": "人工查询",
                "error": "历史工单检索必须提供设备编号", "escalate": True,
            }
        hits = [r for r in self.work_orders if r["equipment_id"] == equipment_id]
        level = "严格匹配"
        if fault_code:
            narrowed = [r for r in hits if r["fault_code"] == fault_code]
            if narrowed:
                hits = narrowed
            else:
                hits = [
                    r for r in self.work_orders
                    if r["model"] == model and r["fault_code"] == fault_code
                ]
                level = "前缀匹配"
        today = datetime(2026, 11, 30)
        ranked = []
        for r in hits:
            score = 0.35  # 同设备
            if fault_code and r["fault_code"] == fault_code:
                score += 0.35
            if model and r["model"] == model:
                score += 0.20
            days = max(0, (today - datetime.strptime(r["order_date"], "%Y-%m-%d")).days)
            score += 0.10 * max(0.0, 1 - days / 180)
            ranked.append({
                "order_id": r["order_id"],
                "equipment_id": r["equipment_id"],
                "fault_code": r["fault_code"],
                "root_cause": r["root_cause"],
                "repair_action": r["repair_action"],
                "spare_part_id": r["spare_part_id"],
                "order_date": r["order_date"],
                "result": r["result"],
                "similarity": round(min(1.0, score), 3),
                "source": r["source"],
            })
        ranked.sort(key=lambda x: (-x["similarity"], x["order_id"]))
        self._record("query_past_work_orders", args, level,
                     f"返回 {len(ranked)} 条工单，最高相似度 {ranked[0]['similarity'] if ranked else 0}")
        return {
            "status": "ok" if ranked else "not_found", "orders": ranked,
            "retrieval_level": level, "escalate": not ranked,
        }

    # --------------------------------------------------- 4 备件库存检查
    def check_spare_parts(self, part_ids: list[str]) -> dict[str, Any]:
        args = {"part_ids": part_ids}
        results = []
        for pid in part_ids:
            row = next((r for r in self.spare_parts if r["part_id"] == pid), None)
            if not row:
                results.append({"part_id": pid, "status": "not_found", "escalate": True})
                continue
            insufficient = int(row["qty"]) < int(row["safety_stock"])
            results.append({
                "part_id": pid,
                "part_name": row["part_name"],
                "qty": int(row["qty"]),
                "unit": row["unit"],
                "safety_stock": int(row["safety_stock"]),
                "bin_location": row["bin_location"],
                "status": "insufficient" if insufficient else "available",
                "substitute": row["substitute_part_id"] or None,
                "source": row["source"],
            })
        self._record("check_spare_parts", args, "严格匹配",
                     "库存检查：" + ",".join(f"{r['part_id']}={r['status']}" for r in results))
        return {"status": "ok", "items": results, "retrieval_level": "严格匹配",
                "escalate": any(r.get("escalate") for r in results)}

    # --------------------------------------------------- 5 运行参数汇总
    def tools_asset_summary(self, equipment_id: str, model: str | None = None) -> dict[str, Any]:
        args = {"equipment_id": equipment_id, "model": model}
        rows = [r for r in self.telemetry if r["mapped_equipment_id"] == equipment_id]
        if not rows:
            self._record("tools_asset_summary", args, "人工查询", "无运行参数记录，转人工")
            return {"status": "not_found", "retrieval_level": "人工查询", "escalate": True}

        def numbers(key: str) -> list[float]:
            return [float(r[key]) for r in rows]

        latest = max(rows, key=lambda r: r["event_time"])
        summary = {
            n: {
                "avg": round(sum(numbers(n)) / len(rows), 2),
                "min": round(min(numbers(n)), 2),
                "max": round(max(numbers(n)), 2),
            }
            for n in ("process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min")
        }
        same_model_ids = sorted(
            {r["equipment_id"] for r in self.equipment if not model or r["model"] == model}
        )
        peer_avgs = []
        for eid in same_model_ids:
            vals = [
                float(r["process_temp_k"]) for r in self.telemetry
                if r["mapped_equipment_id"] == eid
            ]
            if vals:
                peer_avgs.append({
                    "equipment_id": eid,
                    "avg_process_temp_k": round(sum(vals) / len(vals), 2),
                })
        peer_avgs.sort(key=lambda x: -x["avg_process_temp_k"])
        self._record("tools_asset_summary", args, "严格匹配",
                     f"汇总 {len(rows)} 条记录；当前故障码 {self._fault_code_of(latest) or '无'}")
        return {
            "status": "ok",
            "equipment_id": equipment_id,
            "record_count": len(rows),
            "summary": summary,
            "latest": {
                "UDI": latest["UDI"],
                "event_time": latest["event_time"],
                "fault_code": self._fault_code_of(latest),
                "source": latest["source"],
                "is_teaching_synthetic": latest["is_teaching_synthetic"],
            },
            "top3_same_model": peer_avgs[:3],
            "retrieval_level": "严格匹配",
            "escalate": False,
        }

    # --------------------------------------------------- 6 创建工单草稿
    def create_work_order_draft(
        self,
        required_fields: dict[str, Any],
        critical_fields: list[str],
    ) -> dict[str, Any]:
        missing = [k for k in critical_fields if not required_fields.get(k)]
        args = {"fields": sorted(required_fields), "critical_fields": critical_fields}
        if missing:
            self._record("create_work_order_draft", args, "人工查询",
                         f"关键字段缺失 {missing}，拒绝生成工单")
            return {
                "status": "invalid", "missing": missing, "retrieval_level": "人工查询",
                "error": "关键字段不全，不生成工单草稿", "escalate": True,
            }
        draft = {
            "draft_id": "DRAFT-" + datetime.now().strftime("%Y%m%d%H%M%S"),
            "status": "DRAFT",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            **required_fields,
        }
        self._record("create_work_order_draft", args, "人工审批",
                     f"生成草稿 {draft['draft_id']}，状态 DRAFT，未写入 MES")
        return {"status": "ok", "draft": draft, "retrieval_level": "人工审批", "escalate": False}

    # --------------------------------------------------- 7 审批并写入 MES
    def approve_work_order(
        self, draft: dict[str, Any], approver: str | None, work_order_id: str | None
    ) -> dict[str, Any]:
        args = {"draft_id": draft.get("draft_id"), "approver": approver,
                "work_order_id": work_order_id}
        if not approver or not work_order_id:
            self._record("approve_work_order", args, "人工审批",
                         "缺少审批人/工单编号，拒绝写入 MES")
            return {
                "status": "rejected", "retrieval_level": "人工审批",
                "error": "审批人与工单编号必须同时提供", "escalate": True,
            }
        # 写入 MES 的工单内容快照：带上 draft 的完整维修信息，
        # 使 MES 侧能直接派工与执行，而不仅是一条审计记录。
        entry = {
            "work_order_id": work_order_id,
            "draft_id": draft.get("draft_id"),
            "equipment_id": draft.get("equipment_id"),
            "equipment_name": draft.get("equipment_name"),
            "model": draft.get("model"),
            "workshop": draft.get("workshop"),
            "station": draft.get("station"),
            "fault_code": draft.get("fault_code"),
            "root_cause": draft.get("root_cause"),
            "check_items": draft.get("check_items", []),
            "repair_actions": draft.get("repair_actions"),
            "safety_notice": draft.get("safety_notice"),
            "spare_parts": draft.get("spare_parts", []),
            "source_refs": draft.get("source_refs", []),
            "approver": approver,
            "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "backend": self.adapter.backend,
            "is_real_mes": self.adapter.is_real_mes,
        }
        # 通过适配层写入：local 走审计，http 走真实 MES REST API
        try:
            receipt = self.adapter.post_work_order(entry)
        except Exception as exc:  # 网络/远端错误必须真实暴露，不能假装写入成功
            self._record("approve_work_order", args, "人工审批",
                         f"写入 MES 失败，转人工: {exc}")
            return {
                "status": "write_failed", "retrieval_level": "人工审批",
                "error": f"写入 MES 失败：{exc}", "escalate": True,
            }
        entry["mode"] = receipt.get("mode")
        entry["remote_receipt"] = receipt.get("remote_receipt")
        entry["note"] = (
            "人工审批通过后经 REST API 写入真实 MES"
            if self.adapter.is_real_mes else "人工审批通过后写入 MES（本地审计）"
        )
        self.mes_log.append(entry)
        self.mes_path.write_text(
            json.dumps(self.mes_log, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self._record("approve_work_order", args, "人工审批",
                     f"审批通过，写入 MES({self.adapter.backend}): {work_order_id}")
        return {"status": "POSTED", "entry": entry, "retrieval_level": "人工审批",
                "escalate": False}

    # --------------------------------------------------- 内部解析（非工具）
    def find_current_alarm(self, equipment_ids: list[str]) -> dict[str, str] | None:
        candidates = [
            r for r in self.telemetry
            if r["mapped_equipment_id"] in equipment_ids and r["machine_failure"] == "1"
        ]
        if not candidates:
            return None
        latest = max(candidates, key=lambda r: r["event_time"])
        self._record(
            "intent_resolution", {"equipment_ids": equipment_ids},
            "前缀匹配", f"当前报警锁定 UDI={latest['UDI']} / {latest['mapped_equipment_id']}",
            category="internal",
        )
        return latest

    @staticmethod
    def fault_code_of(row: dict[str, str]) -> str | None:
        return ToolRegistry._fault_code_of(row)

    def write_log(self) -> Path:
        path = self.output_dir / "tool_call_log.json"
        path.write_text(
            json.dumps(self.log, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return path
