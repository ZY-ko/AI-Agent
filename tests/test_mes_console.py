#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MES 管理界面验收：接口冒烟 + 工单从助手流入 MES + 状态流转门禁。

脚本自包含：仿真 MES 未运行时会自动启动临时服务、跑完自动关闭；
若 8790 已有仿真 MES 则直接复用，不干扰、不关闭。
本脚本会临时切换 http 后端、生成一张测试工单，结束后恢复所有审计文件。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(ROOT / "tests"))
BASE = "http://127.0.0.1:8790"
WO_ID = "MES-CONSOLE-TEST"

from mes_fixture import ensure_mes  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def get_json(p: str):
    with urllib.request.urlopen(BASE + p, timeout=8) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def post_json(p: str, body: dict):
    req = urllib.request.Request(
        BASE + p, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


# 备份会被改写的文件
backup = {}
for f in ("outputs/mes_write_audit.json", "outputs/mes_orders.json",
          "outputs/mes_gateway_audit.json"):
    path = ROOT / f
    backup[f] = path.read_text(encoding="utf-8") if path.exists() else None

with ensure_mes():
    try:
        # ---------- 1 接口冒烟 ----------
        for p in ("/health", "/api/dashboard", "/api/orders", "/api/equipment",
                  "/api/spare-parts", "/api/alerts"):
            try:
                s, d = get_json(p)
                check(f"接口 {p}", s == 200)
            except Exception as exc:  # noqa: BLE001
                check(f"接口 {p}", False, f"MES 访问失败: {exc}")

        with urllib.request.urlopen(BASE + "/", timeout=8) as r:
            html = r.read().decode("utf-8")
        check("MES 界面页面", "生产看板" in html and "工单管理" in html)

        # ---------- 2 助手 -> MES ----------
        os.environ["MES_BACKEND"] = "http"
        os.environ["MES_BASE_URL"] = BASE
        from orchestrator import CONFIG, MaintenanceAgent

        agent = MaintenanceAgent()
        out = agent.run(CONFIG["demo_request"])
        check("助手走 http 识别设备",
              out["identified"].get("equipment_id") == "EQ-C4-003"
              and out["identified"].get("fault_code") == "HDF")
        check("回答标注真实数据源", out.get("data_source", {}).get("is_real_mes") is True)

        res = agent.registry.approve_work_order(out["draft"], "张工", WO_ID)
        check("审批写入 MES", res["status"] == "POSTED" and res["entry"].get("mode") == "mes-api")
        content_keys = [k for k in ("equipment_name", "station", "root_cause",
                                    "check_items", "repair_actions", "spare_parts")
                        if res["entry"].get(k)]
        check("工单带完整维修内容", len(content_keys) >= 5, f"{len(content_keys)} 个字段")

        _, orders = get_json("/api/orders")
        hit = next((o for o in orders["items"] if o.get("work_order_id") == WO_ID), None)
        check("工单出现在 MES 列表", hit is not None, hit.get("mes_status") if hit else "")
        check("初始状态=待派工", bool(hit) and hit["mes_status"] == "待派工")

        _, dash = get_json("/api/dashboard")
        check("看板统计更新", dash["order_total"] >= 1 and "待派工" in dash["order_by_status"])

        # ---------- 3 状态流转 + 门禁 ----------
        for target in ("已派工", "维修中", "已完工"):
            s, d = post_json(f"/api/orders/{WO_ID}/transition", {"to_status": target})
            check(f"流转 -> {target}", s == 200 and d.get("mes_status") == target)

        _, orders = get_json("/api/orders")
        final = next(o for o in orders["items"] if o.get("work_order_id") == WO_ID)
        check("流转记录完整", len(final.get("status_history", [])) == 4)

        s, d = post_json(f"/api/orders/{WO_ID}/transition", {"to_status": "维修中"})
        check("跳步/已完工流转被拒", s == 409 and "error" in d, d.get("error", "")[:40])
    finally:
        for key, content in backup.items():
            path = ROOT / key
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(content, encoding="utf-8")
        os.environ.pop("MES_BACKEND", None)
        os.environ.pop("MES_BASE_URL", None)

passed = sum(1 for _, ok, _ in results if ok)
print(f"\nMES 界面验收结果：{passed}/{len(results)} 项通过")
sys.exit(0 if passed == len(results) else 1)
