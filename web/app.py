#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一 · 设备维修助手工作台后端（仅 Python 标准库）。

启动：  python web/app.py
访问：  http://127.0.0.1:8765

统一 REST API：
  页面   GET  / , /workbench
  数据   GET  /api/overview                 概览统计
         GET  /api/equipment                设备台账
         GET  /api/spare-parts              备件库存
         GET  /api/manual                   维修手册
         GET  /api/tools                    工具注册表
         GET  /api/mes-audit                MES 写入记录
  会话   GET  /api/conversations            会话列表
         POST /api/conversations            新建会话
         GET  /api/conversations/{id}       会话详情
         DELETE /api/conversations/{id}     删除会话
         POST /api/chat                     发消息（调用智能体，落盘）
  工单   GET  /api/work-orders              工单列表
         POST /api/work-orders/approve      审批并写入 MES
  实操   GET  /api/device                   设备状态
         POST /api/device/step              执行一步
         POST /api/device/reset             重置
  审计   GET  /api/audit                    统一审计日志
"""
from __future__ import annotations

import csv
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(WEB))

from orchestrator import MaintenanceAgent  # noqa: E402
from tools import ToolRegistry  # noqa: E402
import device_sim  # noqa: E402
import store  # noqa: E402

HOST = "127.0.0.1"
PORT = 8765


def _csv(name: str) -> list[dict[str, str]]:
    with (ROOT / "data" / name).open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: str | bytes,
              content_type: str = "application/json; charset=utf-8") -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False))

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[web] " + (fmt % args) + "\n")

    # ---------------------------------------------------------------- GET
    def do_GET(self) -> None:
        path = unquote(urlparse(self.path).path)

        if path in ("/", "/index.html", "/workbench"):
            self._send(200, (WEB / "index.html").read_text(encoding="utf-8"),
                       "text/html; charset=utf-8")
            return
        if path == "/app.js":
            self._send(200, (WEB / "app.js").read_text(encoding="utf-8"),
                       "application/javascript; charset=utf-8")
            return
        if path == "/style.css":
            self._send(200, (WEB / "style.css").read_text(encoding="utf-8"),
                       "text/css; charset=utf-8")
            return

        if path == "/api/overview":
            eq = _csv("equipment_master.csv")
            parts = _csv("spare_parts.csv")
            orders = store.list_work_orders()
            ds = device_sim.load_state()
            low = [p for p in parts if int(p["qty"]) < int(p["safety_stock"])]
            self._json(200, {
                "equipment_total": len(eq),
                "spare_total": len(parts),
                "spare_low": len(low),
                "workorders_total": len(orders),
                "workorders_draft": sum(1 for w in orders if w["status"] == "DRAFT"),
                "workorders_posted": sum(1 for w in orders if w["status"] == "POSTED"),
                "conversations": len(store.list_conversations()),
                "device_state": ds["device_state"],
                "device_fault": ds["fault_code"],
                "audits": len(store.audits()),
            })
            return

        if path == "/api/equipment":
            self._json(200, {"items": _csv("equipment_master.csv")})
            return
        if path == "/api/spare-parts":
            self._json(200, {"items": _csv("spare_parts.csv")})
            return
        if path == "/api/manual":
            self._json(200, {"items": _csv("maintenance_manual.csv")})
            return
        if path == "/api/tools":
            tools = json.loads((ROOT / "platform" / "tool_registry.json").read_text(encoding="utf-8"))["tools"]
            self._json(200, {"items": tools})
            return
        if path == "/api/mes-audit":
            p = ROOT / "outputs" / "mes_write_audit.json"
            data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
            self._json(200, {"entries": data})
            return
        if path == "/api/audit":
            self._json(200, {"entries": store.audits()})
            return
        if path == "/api/conversations":
            self._json(200, {"items": store.list_conversations()})
            return
        if path.startswith("/api/conversations/"):
            cid = path.rsplit("/", 1)[-1]
            conv = store.get_conversation(cid)
            self._json(200 if conv else 404, {"conversation": conv} if conv else {"error": "未找到会话"})
            return
        if path == "/api/work-orders":
            self._json(200, {"items": store.list_work_orders()})
            return
        if path == "/api/device":
            self._json(200, {"state": device_sim.load_state()})
            return

        self._json(404, {"error": "Not found"})

    # ---------------------------------------------------------------- POST
    def do_POST(self) -> None:
        path = unquote(urlparse(self.path).path)
        data = self._body()

        if path == "/api/conversations":
            conv = store.new_conversation(data.get("title") or "新的报修会话")
            self._json(200, {"conversation": conv})
            return

        if path.startswith("/api/conversations/") and path.endswith("/messages"):
            cid = path.split("/")[3]
            msg = store.append_message(cid, data.get("role", "user"), data.get("content", ""))
            self._json(200 if msg else 404, {"message": msg} if msg else {"error": "未找到会话"})
            return

        if path == "/api/chat":
            text = (data.get("message") or "").strip()
            if not text:
                self._json(400, {"error": "消息不能为空"})
                return
            cid = data.get("conversation_id")
            if not cid or not store.get_conversation(cid):
                conv = store.new_conversation(text[:40])
                cid = conv["id"]
            store.append_message(cid, "user", text)
            agent = MaintenanceAgent()
            result = agent.run(text)
            if result.get("draft"):
                store.save_draft(result["draft"], conversation_id=cid)
            store.append_message(
                cid, "assistant", result["answer"],
                tool_calls=result.get("tool_order", []),
                log=result.get("log", []),
                identified=result.get("identified"),
                draft=result.get("draft"),
                approval=result.get("approval"),
            )
            store.audit("chat.completed",
                        f"会话 {cid} 处理报修：{text[:30]}；设备 "
                        f"{result['identified'].get('equipment_id', 'N/A')}",
                        conversation_id=cid)
            result["conversation_id"] = cid
            self._json(200, result)
            return

        if path == "/api/work-orders/approve":
            did = data.get("draft_id")
            record = store.get_work_order(did) if did else None
            if not record:
                self._json(404, {"error": "未找到工单草稿，请先通过会话生成"})
                return
            registry = ToolRegistry(ROOT)
            approval = registry.approve_work_order(
                record["draft"],
                (data.get("approver") or "").strip() or None,
                (data.get("work_order_id") or "").strip() or None,
            )
            if approval["status"] == "POSTED":
                store.approve_draft(did, data["approver"].strip(), data["work_order_id"].strip())
            self._json(200 if approval["status"] == "POSTED" else 400, {"approval": approval})
            return

        if path == "/api/device/step":
            result = device_sim.execute(
                data.get("action"),
                (data.get("operator") or "").strip() or None,
                (data.get("reviewer") or "").strip() or None,
                data.get("part_id"),
            )
            if result["ok"]:
                store.audit("device.step", f"现场操作：{result['message']}",
                            actor=data.get("operator"))
            self._json(200 if result["ok"] else 400, result)
            return

        if path == "/api/device/reset":
            self._json(200, {"state": device_sim.reset()})
            return

        self._json(404, {"error": "Not found"})

    # -------------------------------------------------------------- DELETE
    def do_DELETE(self) -> None:
        path = unquote(urlparse(self.path).path)
        if path.startswith("/api/conversations/"):
            cid = path.rsplit("/", 1)[-1]
            ok = store.delete_conversation(cid)
            self._json(200 if ok else 404, {"ok": ok})
            return
        self._json(404, {"error": "Not found"})


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("=" * 62)
    print("  场景一 · 设备维修助手工作台")
    print(f"  访问： http://{HOST}:{PORT}")
    print("  Ctrl+C 停止")
    print("=" * 62)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        server.server_close()


if __name__ == "__main__":
    main()
