#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""仿真 MES 服务（标准库 http.server，零依赖）。

一套服务两件事：
  1) REST API：供场景一 7 个工具通过 MES_BACKEND=http 读写真实数据接口
  2) MES 管理界面：浏览器打开根路径，看生产看板 / 工单 / 设备 / 备件，
     并对从维修助手流入的工单做状态流转（派工→维修中→完工）

工单数据流：
  维修助手 approve_work_order → POST /work-orders → 落 mes_orders.json（状态=待派工）
  MES 界面 → POST /api/orders/{id}/transition → 更新状态 → 看板实时刷新

REST 接口（供适配层）：
  GET  /equipment /maintenance-manuals /work-orders /spare-parts /telemetry
  POST /work-orders                     # 助手写入工单
  GET  /health

MES 界面接口：
  GET  /                                # 管理界面
  GET  /api/dashboard                   # 看板统计
  GET  /api/orders                      # 工单列表（MES 侧工单）
  GET  /api/equipment                   # 设备台账
  GET  /api/spare-parts                 # 备件库存
  GET  /api/alerts                      # 当前报警
  POST /api/orders/{id}/transition      # 工单状态流转

可选鉴权：MES_API_KEY 环境变量要求 Bearer / X-API-Key（仅保护 REST 数据接口）。
注意：数据仍来自 data/ 下教学 CSV，是仿真系统，不是真实 MES。
"""
from __future__ import annotations

import csv
import json
import os
import sys
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
OUTPUTS = ROOT / "outputs"
WEB = Path(__file__).resolve().parent / "web"
ORDERS_FILE = OUTPUTS / "mes_orders.json"
GATEWAY_AUDIT = OUTPUTS / "mes_gateway_audit.json"
API_KEY = os.environ.get("MES_API_KEY", "")

TABLE_MAP = {
    "/equipment": "equipment_master.csv",
    "/maintenance-manuals": "maintenance_manual.csv",
    "/work-orders": "work_orders.csv",
    "/spare-parts": "spare_parts.csv",
    "/telemetry": "telemetry_synthetic.csv",
}

# MES 工单状态机：待派工 → 已派工 → 维修中 → 已完工
STATUS_FLOW = ["待派工", "已派工", "维修中", "已完工"]


def load_rows(filename: str) -> list[dict[str, str]]:
    with (DATA / filename).open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def read_orders() -> list[dict[str, Any]]:
    if ORDERS_FILE.exists():
        try:
            return json.loads(ORDERS_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
    return []


def write_orders(orders: list[dict[str, Any]]) -> None:
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    ORDERS_FILE.write_text(
        json.dumps(orders, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def append_gateway_audit(order: dict[str, Any]) -> None:
    entries = json.loads(GATEWAY_AUDIT.read_text(encoding="utf-8")) if GATEWAY_AUDIT.exists() else []
    entries.append(order)
    GATEWAY_AUDIT.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    # ---------------- 基础响应 ----------------
    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, status: int, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self) -> bool:
        if not API_KEY:
            return True
        return (
            self.headers.get("Authorization") == f"Bearer {API_KEY}"
            or self.headers.get("X-API-Key") == API_KEY
        )

    def _reject(self) -> bool:
        if self._auth_ok():
            return False
        self._json(401, {"error": "missing or invalid API key"})
        return True

    def _read_json(self) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length", 0))
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            return None

    # ---------------- GET ----------------
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # MES 管理界面（不鉴权，本地查看）
        if path in ("/", "/index.html"):
            page = WEB / "index.html"
            if page.exists():
                self._html(200, page.read_text(encoding="utf-8"))
            else:
                self._html(200, "<h3>MES 界面文件缺失</h3>")
            return

        if path == "/health":
            self._json(200, {"status": "ok", "service": "simulated-mes",
                             "auth_required": bool(API_KEY),
                             "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            return

        # ---- MES 界面接口（不鉴权，供本机浏览器调用） ----
        if path == "/api/dashboard":
            self._json(200, self._dashboard())
            return
        if path == "/api/orders":
            self._json(200, {"items": read_orders()})
            return
        if path == "/api/equipment":
            self._json(200, {"items": load_rows("equipment_master.csv")})
            return
        if path == "/api/spare-parts":
            self._json(200, {"items": self._spare_parts_with_status()})
            return
        if path == "/api/alerts":
            self._json(200, {"items": self._current_alerts()})
            return

        # ---- REST 数据接口（供适配层，可鉴权） ----
        if self._reject():
            return
        if path in TABLE_MAP:
            rows = load_rows(TABLE_MAP[path])
            self._json(200, {"data": rows, "count": len(rows), "source": "simulated-mes"})
            return
        self._json(404, {"error": f"unknown endpoint {path}"})

    # ---------------- POST ----------------
    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path

        # 工单状态流转（界面调用，不鉴权）
        if path.startswith("/api/orders/") and path.endswith("/transition"):
            order_id = urllib.parse.unquote(path.split("/")[3])
            payload = self._read_json() or {}
            self._transition(order_id, payload.get("to_status"))
            return

        # REST 写入工单（供适配层，可鉴权）
        if self._reject():
            return
        if path != "/work-orders":
            self._json(404, {"error": f"unknown endpoint {path}"})
            return
        payload = self._read_json()
        if payload is None:
            self._json(400, {"error": "invalid JSON"})
            return
        required = ("work_order_id", "equipment_id", "approver")
        missing = [k for k in required if not payload.get(k)]
        if missing:
            self._json(422, {"error": f"missing fields: {missing}"})
            return

        orders = read_orders()
        # 幂等：同一工单编号只接收一次
        if any(o.get("work_order_id") == payload["work_order_id"] for o in orders):
            self._json(200, {"status": "ALREADY_EXISTS",
                             "mes_order_no": payload["work_order_id"],
                             "message": "工单已存在，幂等返回"})
            return

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        order = {
            **payload,
            "mes_status": STATUS_FLOW[0],
            "dispatch_to": None,
            "created_at": now,
            "status_history": [{"status": STATUS_FLOW[0], "at": now, "by": payload["approver"]}],
        }
        orders.insert(0, order)
        write_orders(orders)
        append_gateway_audit(order)
        self._json(201, {
            "status": "ACCEPTED",
            "mes_order_no": "MES-" + datetime.now().strftime("%Y%m%d%H%M%S"),
            "work_order_id": payload["work_order_id"],
            "message": "工单已被仿真 MES 接收，状态=待派工",
        })

    # ---------------- 业务方法 ----------------
    def _transition(self, order_id: str, to_status: str | None) -> None:
        orders = read_orders()
        idx = next((i for i, o in enumerate(orders) if o.get("work_order_id") == order_id), None)
        if idx is None:
            self._json(404, {"error": f"工单 {order_id} 不存在"})
            return
        if to_status not in STATUS_FLOW:
            self._json(422, {"error": f"非法状态 {to_status}，允许: {STATUS_FLOW}"})
            return
        cur = orders[idx].get("mes_status", STATUS_FLOW[0])
        cur_i, to_i = STATUS_FLOW.index(cur), STATUS_FLOW.index(to_status)
        if to_i != cur_i + 1:
            self._json(409, {"error": f"不可从 {cur} 跳到 {to_status}，必须按顺序流转"})
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        orders[idx]["mes_status"] = to_status
        orders[idx].setdefault("status_history", []).append(
            {"status": to_status, "at": now,
             "by": orders[idx].get("dispatch_to") or orders[idx].get("approver")}
        )
        write_orders(orders)
        self._json(200, {"status": "OK", "work_order_id": order_id, "mes_status": to_status})

    @staticmethod
    def _spare_parts_with_status() -> list[dict[str, Any]]:
        items = []
        for r in load_rows("spare_parts.csv"):
            try:
                low = int(r["qty"]) < int(r["safety_stock"])
            except (ValueError, KeyError):
                low = False
            items.append({**r, "qty": int(r.get("qty", 0)),
                          "safety_stock": int(r.get("safety_stock", 0)), "low_stock": low})
        return items

    @staticmethod
    def _current_alerts() -> list[dict[str, Any]]:
        rows = load_rows("telemetry_synthetic.csv")
        failures = [r for r in rows if r.get("machine_failure") == "1"]
        failures.sort(key=lambda r: r.get("event_time", ""), reverse=True)
        result = []
        for r in failures[:20]:
            codes = [c for c in ("TWF", "HDF", "PWF", "OSF", "RNF") if r.get(c) == "1"]
            result.append({
                "UDI": r.get("UDI"), "equipment_id": r.get("mapped_equipment_id"),
                "event_time": r.get("event_time"), "fault_codes": codes,
                "process_temp_k": r.get("process_temp_k"), "torque_nm": r.get("torque_nm"),
            })
        return result

    @staticmethod
    def _dashboard() -> dict[str, Any]:
        equip = load_rows("equipment_master.csv")
        orders = read_orders()
        parts = Handler._spare_parts_with_status()
        by_status = {s: sum(1 for o in orders if o.get("mes_status") == s) for s in STATUS_FLOW}
        return {
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "equipment_total": len(equip),
            "order_total": len(orders),
            "order_by_status": by_status,
            "low_stock_count": sum(1 for p in parts if p["low_stock"]),
            "open_orders": sum(1 for o in orders if o.get("mes_status") != "已完工"),
            "status_flow": STATUS_FLOW,
        }

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[MES] " + (fmt % args) + "\n")


def main() -> None:
    host = "127.0.0.1"
    port = int(os.environ.get("MES_PORT", "8790"))
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"仿真 MES 已启动: http://{host}:{port}  (auth_required={bool(API_KEY)})", flush=True)
    print(f"  MES 管理界面: http://{host}:{port}/", flush=True)
    print(f"  REST 数据接口: /equipment /maintenance-manuals /work-orders /spare-parts /telemetry", flush=True)
    print(f"  POST /work-orders -> {ORDERS_FILE.name}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
