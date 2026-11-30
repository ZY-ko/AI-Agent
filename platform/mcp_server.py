#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一 7 个维修工具的本地 MCP stdio 服务（仅 Python 标准库）。

把 agent/tools.py 中的工具暴露为 MCP tools/list + tools/call，
可直接挂到支持本地 stdio MCP 的智能体平台/WorkBuddy 自定义连接器。

启动示例：
    python mcp_server.py
协议：JSON-RPC 2.0，一行一条消息（stdin/stdout）。
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))

from tools import ToolRegistry  # noqa: E402

REGISTRY_FILE = ROOT / "platform" / "tool_registry.json"
TOOL_DEFS = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))["tools"]
TOOL_NAMES = {t["name"] for t in TOOL_DEFS}

agent_tools = ToolRegistry(ROOT)


def call_tool(name: str, arguments: dict) -> dict:
    """把 MCP 工具调用映射到 ToolRegistry 方法。"""
    if name not in TOOL_NAMES:
        raise ValueError(f"未知工具: {name}")
    if name == "get_equipment_master":
        return agent_tools.get_equipment_master(
            equipment_id=arguments.get("equipment_id"),
            workshop=arguments.get("workshop"),
            equipment_type=arguments.get("equipment_type"),
        )
    if name == "query_maintenance_manual":
        return agent_tools.query_maintenance_manual(
            model=arguments.get("model"),
            fault_code=arguments.get("fault_code"),
            symptom=arguments.get("symptom"),
        )
    if name == "query_past_work_orders":
        return agent_tools.query_past_work_orders(
            equipment_id=arguments.get("equipment_id"),
            fault_code=arguments.get("fault_code"),
            model=arguments.get("model"),
        )
    if name == "check_spare_parts":
        return agent_tools.check_spare_parts(arguments.get("part_ids", []))
    if name == "tools_asset_summary":
        return agent_tools.tools_asset_summary(
            arguments.get("equipment_id"), arguments.get("model")
        )
    if name == "create_work_order_draft":
        return agent_tools.create_work_order_draft(
            arguments.get("required_fields", {}),
            arguments.get("critical_fields", []),
        )
    if name == "approve_work_order":
        return agent_tools.approve_work_order(
            arguments.get("draft", {}),
            arguments.get("approver"),
            arguments.get("work_order_id"),
        )
    raise ValueError(f"工具尚未实现: {name}")


def handle(message: dict) -> dict | None:
    method = message.get("method")
    msg_id = message.get("id")
    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "scenario1-maintenance-tools", "version": "1.0.0"},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "result": {
                "tools": [
                    {
                        "name": t["name"],
                        "description": t["description"],
                        "inputSchema": t["parameters"],
                    }
                    for t in TOOL_DEFS
                ]
            },
        }
    if method == "tools/call":
        params = message.get("params", {})
        name = params.get("name")
        arguments = params.get("arguments", {}) or {}
        try:
            result = call_tool(name, arguments)
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": bool(result.get("escalate") and result.get("error")),
                },
            }
        except Exception as exc:  # noqa: BLE001
            detail = traceback.format_exc(limit=3)
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"工具调用失败: {exc}\n{detail}"}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0", "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            print(json.dumps({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }, ensure_ascii=False), flush=True)
            continue
        response = handle(message)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
