#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工作台统一持久化层（仅标准库）。

管理三类业务对象，全部落盘到 outputs/，线程安全 + 原子写入：
- conversations.json  会话历史（消息、工具调用、草稿）
- work_orders.json    工单生命周期（DRAFT → APPROVED → POSTED）
- audit.json          统一审计日志（跨会话、跨模块）
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs"
CONV_FILE = OUT / "conversations.json"
WO_FILE = OUT / "work_orders.json"
AUDIT_FILE = OUT / "audit.json"
LOCK = threading.RLock()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8") or "null") or default
    except (json.JSONDecodeError, OSError):
        return default


def _write(path: Path, data: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ 审计
def audit(event: str, detail: str, *, actor: str | None = None,
          conversation_id: str | None = None, work_order_id: str | None = None) -> dict:
    with LOCK:
        logs = _read(AUDIT_FILE, [])
        entry = {
            "seq": len(logs) + 1,
            "at": _now(),
            "event": event,
            "detail": detail,
            "actor": actor,
            "conversation_id": conversation_id,
            "work_order_id": work_order_id,
        }
        logs.append(entry)
        _write(AUDIT_FILE, logs)
        return entry


def audits(limit: int = 200) -> list[dict]:
    with LOCK:
        logs = _read(AUDIT_FILE, [])
        return list(reversed(logs))[:limit]


# ------------------------------------------------------------------ 会话
def new_conversation(title: str) -> dict:
    with LOCK:
        convs = _read(CONV_FILE, [])
        conv = {
            "id": "CONV-" + datetime.now().strftime("%Y%m%d%H%M%S") + f"-{len(convs)+1:03d}",
            "title": title[:40],
            "created_at": _now(),
            "updated_at": _now(),
            "messages": [],
        }
        convs.insert(0, conv)
        _write(CONV_FILE, convs)
        audit("conversation.created", f"新建会话：{conv['title']}", conversation_id=conv["id"])
        return conv


def list_conversations() -> list[dict]:
    with LOCK:
        convs = _read(CONV_FILE, [])
        return [
            {k: v for k, v in c.items() if k != "messages"}
            for c in convs
        ]


def get_conversation(cid: str) -> dict | None:
    with LOCK:
        return next((c for c in _read(CONV_FILE, []) if c["id"] == cid), None)


def append_message(cid: str, role: str, content: str, **extra: Any) -> dict | None:
    with LOCK:
        convs = _read(CONV_FILE, [])
        conv = next((c for c in convs if c["id"] == cid), None)
        if not conv:
            return None
        msg = {"role": role, "content": content, "at": _now(), **extra}
        conv["messages"].append(msg)
        conv["updated_at"] = _now()
        _write(CONV_FILE, convs)
        return msg


def delete_conversation(cid: str) -> bool:
    with LOCK:
        convs = _read(CONV_FILE, [])
        remain = [c for c in convs if c["id"] != cid]
        if len(remain) == len(convs):
            return False
        _write(CONV_FILE, remain)
        audit("conversation.deleted", f"删除会话 {cid}", conversation_id=cid)
        return True


# ------------------------------------------------------------------ 工单
def save_draft(draft: dict, *, conversation_id: str | None = None) -> dict:
    with LOCK:
        orders = _read(WO_FILE, [])
        existing = next((w for w in orders if w["draft_id"] == draft["draft_id"]), None)
        record = existing or {
            "draft_id": draft["draft_id"],
            "created_at": _now(),
            "status": "DRAFT",
            "conversation_id": conversation_id,
        }
        record["draft"] = draft
        record["updated_at"] = _now()
        if not existing:
            orders.insert(0, record)
        _write(WO_FILE, orders)
        audit("workorder.draft_created", f"生成草稿 {draft['draft_id']}",
              conversation_id=conversation_id, work_order_id=draft["draft_id"])
        return record


def approve_draft(draft_id: str, approver: str, work_order_id: str) -> dict | None:
    with LOCK:
        orders = _read(WO_FILE, [])
        record = next((w for w in orders if w["draft_id"] == draft_id), None)
        if not record:
            return None
        record["status"] = "POSTED"
        record["approver"] = approver
        record["work_order_id"] = work_order_id
        record["approved_at"] = _now()
        record["updated_at"] = _now()
        _write(WO_FILE, orders)
        audit("workorder.posted",
              f"工单 {work_order_id} 审批通过并写入 MES，审批人 {approver}",
              actor=approver, conversation_id=record.get("conversation_id"),
              work_order_id=work_order_id)
        return record


def list_work_orders() -> list[dict]:
    with LOCK:
        return _read(WO_FILE, [])


def get_work_order(draft_id: str) -> dict | None:
    with LOCK:
        return next((w for w in _read(WO_FILE, []) if w["draft_id"] == draft_id), None)
