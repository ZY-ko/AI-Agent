#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MES 数据源适配层。

把"数据从哪来"与"7 个工具怎么用数据"解耦。工具层只依赖本模块暴露的
统一接口 MESAdapter，不再直接读 CSV，也不再直接写本地 JSON。

两种后端，切换只改配置、不动工具代码：
  local : 读 data/ 下的 CSV（默认，零依赖、可复现，保留教学演示能力）
  http  : 通过 REST 调用真实 MES（需配置 base_url / endpoints / 认证）

配置优先级：环境变量 > config.json 的 "mes" 段 > 默认值
环境变量：
  MES_BACKEND=local|http
  MES_BASE_URL=https://mes.example.com/api
  MES_AUTH_TYPE=bearer|apikey|none
  MES_API_KEY=xxx            # bearer/apikey 用
  MES_TIMEOUT=10
  MES_ENDPOINTS='{"equipment_master":"/equipment", ...}'
  MES_VERIFY_TLS=1           # 0 关闭证书校验（仅内网自签测试）

安全说明：真实 MES 的密钥一律走环境变量注入，禁止写入 config.json / 代码 / 仓库。
"""
from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """幂等加载项目根 .env，只补充未设置的环境变量，不依赖第三方库。

    保证即使只 import 本模块（不经 orchestrator / llm_client），
    MES_* 配置也能从 .env 读到。
    """
    env_path = _ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv()

# 逻辑表名 -> CSV 文件名 / 默认 REST 端点
TABLES = {
    "equipment_master": ("equipment_master.csv", "/equipment"),
    "maintenance_manual": ("maintenance_manual.csv", "/maintenance-manuals"),
    "work_orders": ("work_orders.csv", "/work-orders"),
    "spare_parts": ("spare_parts.csv", "/spare-parts"),
    "telemetry_synthetic": ("telemetry_synthetic.csv", "/telemetry"),
}
WRITE_ENDPOINT = "/work-orders"  # 审批通过后写入 MES 的端点


class DataSource(ABC):
    """数据源抽象：所有后端实现这四个方法。"""

    backend: str = "base"

    @abstractmethod
    def load_table(self, name: str) -> list[dict[str, str]]:
        """返回逻辑表的所有行，字段名与本地 CSV 一致。"""

    @abstractmethod
    def post_work_order(self, entry: dict[str, Any]) -> dict[str, Any]:
        """审批通过后把工单写入 MES，返回含 status / 远端回执的结果。"""

    @abstractmethod
    def describe(self) -> dict[str, Any]:
        """返回数据源自述，用于回答的依据标注与审计。"""


class LocalCSVSource(DataSource):
    """本地 CSV 数据源（默认，教学模拟）。"""

    backend = "local"

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)

    def load_table(self, name: str) -> list[dict[str, str]]:
        import csv

        filename = TABLES[name][0]
        with (self.data_dir / filename).open(newline="", encoding="utf-8-sig") as fh:
            return list(csv.DictReader(fh))

    def post_work_order(self, entry: dict[str, Any]) -> dict[str, Any]:
        # 本地后端只记审计，不产生远端回执
        return {
            "status": "POSTED",
            "mode": "local-audit",
            "remote_receipt": None,
            "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def describe(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "is_real_mes": False,
            "note": "教学模拟：数据来自本地 CSV，写入仅落审计日志，未连接真实 MES。",
        }


class HttpMESDataSource(DataSource):
    """真实 MES 数据源：REST + JSON，标准库 urllib 实现。"""

    backend = "http"

    def __init__(
        self,
        base_url: str,
        endpoints: dict[str, str],
        *,
        auth_type: str = "none",
        api_key: str = "",
        timeout: float = 10.0,
        verify_tls: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.endpoints = {**{k: v for k, (_, v) in TABLES.items()}, **endpoints}
        self.auth_type = auth_type
        self.api_key = api_key
        self.timeout = timeout
        self.verify_tls = verify_tls
        self._last_error: str | None = None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.auth_type == "bearer" and self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        elif self.auth_type == "apikey" and self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _ctx(self):
        if self.verify_tls:
            return None
        return ssl._create_unverified_context()

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        url = self.base_url + path
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=self._headers(), method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx()) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "ignore")[:300]
            raise RuntimeError(f"MES {method} {path} 返回 HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"MES {method} {path} 不可达: {exc}") from exc

    @staticmethod
    def _unwrap(result: Any) -> list[dict[str, str]]:
        """兼容 {data:[...]} / {items:[...]} / 裸 list 三种返回。"""
        if isinstance(result, list):
            rows = result
        elif isinstance(result, dict):
            rows = result.get("data", result.get("items", result.get("rows", [])))
        else:
            rows = []
        return [dict(r) for r in rows if isinstance(r, dict)]

    def load_table(self, name: str) -> list[dict[str, str]]:
        result = self._request("GET", self.endpoints[name])
        rows = self._unwrap(result)
        self._last_error = None
        return rows

    def post_work_order(self, entry: dict[str, Any]) -> dict[str, Any]:
        result = self._request("POST", self.endpoints.get("work_order_write", WRITE_ENDPOINT), entry)
        return {
            "status": "POSTED",
            "mode": "mes-api",
            "remote_receipt": result,
            "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def describe(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "is_real_mes": True,
            "base_url": self.base_url,
            "endpoints": self.endpoints,
            "auth_type": self.auth_type,
            "note": "真实 MES：通过 REST API 读取台账/手册/工单/备件/参数并写入工单。",
        }


class MESAdapter:
    """门面：ToolRegistry 唯一依赖的数据入口。

    本地/HTTP 后端对工具层透明；同时记录数据源自述，供依据标注使用。
    """

    def __init__(self, source: DataSource) -> None:
        self.source = source

    @property
    def backend(self) -> str:
        return self.source.backend

    @property
    def is_real_mes(self) -> bool:
        return bool(self.source.describe().get("is_real_mes"))

    def load_table(self, name: str) -> list[dict[str, str]]:
        return self.source.load_table(name)

    def post_work_order(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.source.post_work_order(entry)

    def describe(self) -> dict[str, Any]:
        return self.source.describe()


def build_adapter(root: Path, config: dict[str, Any] | None = None) -> MESAdapter:
    """按 环境变量 > config.json > 默认 的顺序构建数据源。"""
    root = Path(root)
    cfg = (config or {}).get("mes", {}) if config else {}

    def pick(env: str, key: str, default: Any = None) -> Any:
        value = os.environ.get(env)
        return value if value not in (None, "") else cfg.get(key, default)

    backend = str(pick("MES_BACKEND", "backend", "local")).strip().lower()
    if backend not in ("local", "http"):
        raise ValueError(f"未知 MES_BACKEND={backend!r}，仅支持 local / http")

    if backend == "local":
        return MESAdapter(LocalCSVSource(root / "data"))

    base_url = str(pick("MES_BASE_URL", "base_url", "") or "").strip()
    if not base_url:
        raise ValueError("MES_BACKEND=http 时必须配置 MES_BASE_URL（或 config.json mes.base_url）")

    endpoints_raw = pick("MES_ENDPOINTS", "endpoints", {})
    if isinstance(endpoints_raw, str):
        try:
            endpoints = json.loads(endpoints_raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"MES_ENDPOINTS 不是合法 JSON: {exc}") from exc
    elif isinstance(endpoints_raw, dict):
        endpoints = dict(endpoints_raw)
    else:
        endpoints = {}

    return MESAdapter(
        HttpMESDataSource(
            base_url=base_url,
            endpoints=endpoints,
            auth_type=str(pick("MES_AUTH_TYPE", "auth_type", "none")),
            api_key=str(pick("MES_API_KEY", "api_key", "")),
            timeout=float(pick("MES_TIMEOUT", "timeout", 10)),
            verify_tls=str(pick("MES_VERIFY_TLS", "verify_tls", "1")).lower() not in ("0", "false", "no"),
        )
    )
