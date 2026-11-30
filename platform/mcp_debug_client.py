#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一 MCP stdio 可视化调试客户端（仅 Python 标准库）。

作用：自动启动 mcp_server.py 子进程，逐条发送 JSON-RPC 消息，
把每次 stdin 请求与 stdout 响应打印到终端，并生成 HTML 实录页面。

运行：
    python platform/mcp_debug_client.py
产物：
    outputs/mcp_console.html   （可在浏览器/预览面板打开）
"""
from __future__ import annotations

import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "platform" / "mcp_server.py"
OUT = ROOT / "outputs" / "mcp_console.html"


def stamp() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


class StdioClient:
    """通过子进程管道与 MCP 服务对话。"""

    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self.seq = 0
        self.trace: list[dict] = []

    def call(self, method: str, params: dict | None = None) -> dict | None:
        self.seq += 1
        request = {"jsonrpc": "2.0", "id": self.seq, "method": method}
        if params is not None:
            request["params"] = params

        raw_req = json.dumps(request, ensure_ascii=False)
        self.proc.stdin.write(raw_req + "\n")
        self.proc.stdin.flush()

        response = None
        if method != "notifications/initialized":
            line = self.proc.stdout.readline()
            if line.strip():
                response = json.loads(line)

        self.trace.append({
            "time": stamp(),
            "direction": "客户端 → 服务端 (stdin)",
            "payload": request,
        })
        if response is not None:
            self.trace.append({
                "time": stamp(),
                "direction": "服务端 → 客户端 (stdout)",
                "payload": response,
            })

        print(f"[{self.seq:02d}] {stamp()} 发送 {method}")
        print(f"     请求: {raw_req}")
        if response is not None:
            summary = json.dumps(response, ensure_ascii=False)
            print(f"     响应: {summary[:220]}{'...' if len(summary) > 220 else ''}")
        else:
            print("     响应: （通知消息，无返回）")
        return response

    def close(self) -> str:
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
        return self.proc.stderr.read()


def demo_sequence(client: StdioClient) -> None:
    """按演示请求的真实顺序跑一遍，最后演示审批门禁。"""
    client.call("initialize", {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "mcp-debug-client", "version": "1.0"},
    })
    client.call("notifications/initialized")
    client.call("tools/list")

    client.call("tools/call", {
        "name": "get_equipment_master",
        "arguments": {"workshop": "C4车间", "equipment_type": "注塑机"},
    })
    client.call("tools/call", {
        "name": "query_maintenance_manual",
        "arguments": {"model": "IM-200T", "fault_code": "HDF", "symptom": "散热失效报警"},
    })
    client.call("tools/call", {
        "name": "query_past_work_orders",
        "arguments": {"equipment_id": "EQ-C4-003", "fault_code": "HDF", "model": "IM-200T"},
    })
    client.call("tools/call", {
        "name": "check_spare_parts",
        "arguments": {"part_ids": ["SP-012"]},
    })
    client.call("tools/call", {
        "name": "tools_asset_summary",
        "arguments": {"equipment_id": "EQ-C4-003", "model": "IM-200T"},
    })
    draft_resp = client.call("tools/call", {
        "name": "create_work_order_draft",
        "arguments": {
            "required_fields": {
                "equipment_id": "EQ-C4-003",
                "station": "C4-03工位",
                "model": "IM-200T",
                "fault_code": "HDF",
                "symptom": "散热失效报警",
                "manual_ref": "MN-EQ-C4-003 §HDF",
            },
            "critical_fields": ["equipment_id", "fault_code", "manual_ref"],
        },
    })

    # 故意不传审批人：演示门禁会拒绝写入 MES，不产生真实副作用。
    content = (draft_resp or {}).get("result", {}).get("content", [])
    draft = {}
    if content:
        try:
            draft = json.loads(content[0].get("text", "{}")).get("draft", {})
        except json.JSONDecodeError:
            draft = {}
    client.call("tools/call", {
        "name": "approve_work_order",
        "arguments": {"draft": draft, "approver": None, "work_order_id": None},
    })


def render_html(trace: list[dict], stderr: str) -> None:
    cards = []
    for i, item in enumerate(trace, 1):
        payload = html.escape(json.dumps(item["payload"], ensure_ascii=False, indent=2))
        inbound = "stdout" in item["direction"]
        tone = "#E1F5EE" if inbound else "#E6F1FB"
        border = "#1D9E75" if inbound else "#378ADD"
        arrow = "←" if inbound else "→"
        cards.append(
            f'<div class="card" style="border-left:3px solid {border};">'
            f'<div class="head"><span class="idx">#{i:02d}</span>'
            f'<span class="dir" style="background:{tone};">{arrow} {html.escape(item["direction"])}</span>'
            f'<span class="time">{item["time"]}</span></div>'
            f'<pre>{payload}</pre></div>'
        )

    tool_calls = sum(
        1 for item in trace
        if item["payload"].get("method") == "tools/call"
    )
    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>MCP 消息流实录 · 场景一</title>
<style>
body{{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:#F7F7F5;color:#2C2C2A;margin:0;padding:28px;}}
.wrap{{max-width:960px;margin:0 auto;}}
h1{{font-size:20px;font-weight:500;margin:0 0 8px;}}
.sub{{font-size:13px;color:#5F5E5A;line-height:1.7;margin-bottom:24px;}}
.stat{{background:#fff;border:1px solid rgba(0,0,0,.12);border-radius:12px;padding:14px 18px;margin-bottom:20px;font-size:13px;}}
.stat b{{font-weight:500;}}
.card{{background:#fff;border:1px solid rgba(0,0,0,.12);border-radius:10px;margin-bottom:10px;padding:12px 16px;}}
.head{{display:flex;align-items:center;gap:10px;margin-bottom:8px;}}
.idx{{font-family:Consolas,monospace;color:#888780;font-size:12px;}}
.dir{{font-size:12px;padding:3px 9px;border-radius:6px;color:#2C2C2A;}}
.time{{margin-left:auto;font-size:12px;color:#888780;font-family:Consolas,monospace;}}
pre{{margin:0;font-family:Consolas,"Courier New",monospace;font-size:12px;line-height:1.55;white-space:pre-wrap;word-break:break-all;color:#444441;}}
.foot{{margin-top:20px;font-size:12px;color:#888780;line-height:1.7;}}
code{{background:#F1EFE8;padding:2px 5px;border-radius:4px;}}
</style></head><body><div class="wrap">
<h1>MCP 消息流实录</h1>
<div class="sub">这份页面是调试客户端与 <code>mcp_server.py</code> 之间全部 stdin / stdout 消息的逐条记录。
每一对蓝色→绿色卡片，就是一次完整的请求与响应。服务端本身没有窗口，所有输出都通过管道传给客户端。</div>
<div class="stat">生成时间 <b>{stamp()}</b> ｜ 消息条数 <b>{len(trace)}</b> ｜ 工具调用 <b>{tool_calls}</b> 次 ｜ 审批演示 <b>缺少审批人，已拒绝写入 MES</b></div>
{''.join(cards)}
<div class="foot">服务端 stderr：{html.escape(stderr.strip() or '（无异常输出）')}</div>
</div></body></html>"""
    OUT.write_text(page, encoding="utf-8")


def main() -> None:
    print("=" * 64)
    print("MCP 调试客户端启动：正在启动 mcp_server.py 子进程 ...")
    print("=" * 64)
    client = StdioClient()
    try:
        demo_sequence(client)
    finally:
        stderr = client.close()
    render_html(client.trace, stderr)
    print("=" * 64)
    print(f"[完成] 共记录 {len(client.trace)} 条消息")
    print(f"[页面] {OUT}")
    print("=" * 64)


if __name__ == "__main__":
    main()
