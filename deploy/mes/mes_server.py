#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地仿真 MES 服务（标准库 http.server，零依赖）。

作用：在没有真实 MES 的情况下，提供一个符合 REST 约定的 HTTP 靶子，
让 7 个工具通过 MES_BACKEND=http 真正走一遍网络调用，验证适配层通路。

接口（GET 返回 {data:[...]}，POST 写入工单）：
  GET  /equipment
  GET  /maintenance-manuals
  GET  /work-orders
  GET  /spare-parts
  GET  /telemetry
  POST /work-orders            # 审批通过后写入，落 mes_gateway_audit.json
  GET  /health

可选鉴权：设置 MES_API_KEY 环境变量后，要求 Authorization: Bearer <key> 或 X-API-Key。
这正好用来验证适配层的认证头实现。

注意：这只是仿真网关，数据仍来自 data/ 下的教学 CSV，不是真实 MES 系统。
接真实 MES 时无需启动本服务，把 MES_BASE_URL 指向真实地址即可。
"""
from __future__ import annotations

import csv
import json
import os
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
AUDIT = ROOT / "outputs" / "mes_gateway_audit.json"
API_KEY = os.environ.get("MES_API_KEY", "")

TABLE_MAP = {
    "/equipment": "equipment_master.csv",
    "/maintenance-manuals": "maintenance_manual.csv",
    "/work-orders": "work_orders.csv",
    "/spare-parts": "spare_parts.csv",
    "/telemetry": "telemetry_synthetic.csv",
}


def load_rows(filename: str) -> list[dict[str, str]]:
    with (DATA / filename).open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


class Handler(BaseHTTPRequestHandler):
    def _auth_ok(self) -> bool:
        if not API_KEY:
            return True
        return (
            self.headers.get("Authorization") == f"Bearer {API_KEY}"
            or self.headers.get("X-API-Key") == API_KEY
        )

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _reject(self) -> bool:
        if self._auth_ok():
            return False
        self._send(401, {"error": "missing or invalid API key"})
        return True

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send(200, {"status": "ok", "service": "simulated-mes",
                             "auth_required": bool(API_KEY),
                             "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            return
        if self._reject():
            return
        if path in TABLE_MAP:
            rows = load_rows(TABLE_MAP[path])
            self._send(200, {"data": rows, "count": len(rows),
                             "source": "simulated-mes"})
            return
        self._send(404, {"error": f"unknown endpoint {path}"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if self._reject():
            return
        if path != "/work-orders":
            self._send(404, {"error": f"unknown endpoint {path}"})
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid JSON"})
            return
        required = ("work_order_id", "equipment_id", "approver")
        missing = [k for k in required if not payload.get(k)]
        if missing:
            self._send(422, {"error": f"missing fields: {missing}"})
            return
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        entries = json.loads(AUDIT.read_text(encoding="utf-8")) if AUDIT.exists() else []
        entries.append({
            **payload,
            "received_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        AUDIT.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
        self._send(201, {
            "status": "ACCEPTED",
            "mes_order_no": "MES-" + datetime.now().strftime("%Y%m%d%H%M%S"),
            "work_order_id": payload["work_order_id"],
            "message": "工单已被仿真 MES 接收",
        })

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[MES] " + (fmt % args) + "\n")


def main() -> None:
    host = "127.0.0.1"
    port = int(os.environ.get("MES_PORT", "8790"))
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"仿真 MES 已启动: http://{host}:{port}  (auth_required={bool(API_KEY)})", flush=True)
    for name, file in TABLE_MAP.items():
        print(f"  GET  {name} -> {file}", flush=True)
    print(f"  POST /work-orders -> {AUDIT.name}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
