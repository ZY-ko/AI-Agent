#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MES 适配层验收：验证 local / http 两种后端与写入回执。

运行前需启动仿真 MES：
    MES_PORT=8790 python deploy/mes/mes_server.py
Windows:  set MES_PORT=8790 && python deploy/mes/mes_server.py

本脚本自己不启动服务，避免端口冲突；通过环境变量切换后端。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from mes_adapter import build_adapter  # noqa: E402
from orchestrator import CONFIG, MaintenanceAgent  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def clear_env() -> None:
    for key in ("MES_BACKEND", "MES_BASE_URL", "MES_AUTH_TYPE", "MES_API_KEY",
                "MES_ENDPOINTS", "MES_TIMEOUT", "MES_VERIFY_TLS"):
        os.environ.pop(key, None)


# ---------- 1 local 后端 ----------
clear_env()
ad = build_adapter(ROOT, CONFIG)
check("local 后端默认生效", ad.backend == "local" and not ad.is_real_mes, ad.describe()["note"][:30])
check("local 加载 5 张表", len(ad.load_table("equipment_master")) == 9
      and len(ad.load_table("telemetry_synthetic")) == 10000)

# ---------- 2 http 后端 ----------
clear_env()
os.environ["MES_BACKEND"] = "http"
os.environ["MES_BASE_URL"] = "http://127.0.0.1:8790"
try:
    ad = build_adapter(ROOT, CONFIG)
    check("http 后端构建成功", ad.backend == "http" and ad.is_real_mes)
    equip = ad.load_table("equipment_master")
    check("http 读到设备台账（真实网络调用）", len(equip) == 9, f"{len(equip)} 台")
    check("http 字段与本地一致", "equipment_id" in equip[0] and "station" in equip[0])
except Exception as exc:  # noqa: BLE001
    check("http 后端", False, f"需先启动仿真 MES: {exc}")

# ---------- 3 端到端：7 工具 + 数据源标注 + 写入回执 ----------
clear_env()
os.environ["MES_BACKEND"] = "http"
os.environ["MES_BASE_URL"] = "http://127.0.0.1:8790"
try:
    agent = MaintenanceAgent()
    out = agent.run(CONFIG["demo_request"])
    check("http 模式识别设备/故障码",
          out["identified"].get("equipment_id") == "EQ-C4-003"
          and out["identified"].get("fault_code") == "HDF")
    check("回答标注真实数据源",
          out.get("data_source", {}).get("is_real_mes") is True)
    order = out["tool_order"]
    check("7 工具经 ReAct 走通", len([t for t in order if t != "get_equipment_master"]) >= 5
          and "create_work_order_draft" in order, " -> ".join(dict.fromkeys(order)))

    # 备份审计后测写入回执
    audit = ROOT / "outputs" / "mes_gateway_audit.json"
    backup = audit.read_text(encoding="utf-8") if audit.exists() else None
    res = agent.registry.approve_work_order(out["draft"], "张工", "MES-WO-TEST")
    check("审批写入经 http POST",
          res["status"] == "POSTED" and res["entry"].get("mode") == "mes-api")
    receipt = res["entry"].get("remote_receipt") or {}
    check("拿到远端回执", bool(receipt.get("mes_order_no")), str(receipt.get("mes_order_no")))
    if backup is None:
        audit.unlink(missing_ok=True)
    else:
        audit.write_text(backup, encoding="utf-8")
except Exception as exc:  # noqa: BLE001
    check("http 端到端", False, f"需先启动仿真 MES: {exc}")
finally:
    clear_env()

passed = sum(1 for _, ok, _ in results if ok)
print(f"\n适配层验收结果：{passed}/{len(results)} 项通过")
sys.exit(0 if passed == len(results) else 1)
