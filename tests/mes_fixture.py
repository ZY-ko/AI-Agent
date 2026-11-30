#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试夹具：自动确保仿真 MES 服务可用。

行为：
  - 若 127.0.0.1:8790 上已经在运行仿真 MES，直接复用，且不接管其生命周期（不关闭）；
  - 否则启动一个临时 mes_server.py 子进程，等它就绪后把控制权交还，
    退出 with 块时自动终止该子进程。

这样验收脚本无需手动先开服务，直接运行即可，跑完不留常驻进程。
"""
from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[1]
PORT = 8790
BASE = f"http://127.0.0.1:{PORT}"


def _mes_ready(timeout: float) -> bool:
    """在 timeout 秒内轮询 /health，确认是仿真 MES 而非其他占用端口的服务。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=1) as r:
                body = r.read().decode("utf-8", "ignore")
                if r.status == 200 and "simulated-mes" in body:
                    return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


@contextlib.contextmanager
def ensure_mes() -> Iterator[str]:
    """确保仿真 MES 可用，yield 服务根地址。

    复用的已有服务不会被关闭；临时启动的服务在退出时自动终止。
    """
    if _mes_ready(1.0):
        yield BASE
        return

    env = dict(os.environ)
    env["MES_PORT"] = str(PORT)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "deploy" / "mes" / "mes_server.py")],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        if not _mes_ready(20.0):
            raise RuntimeError(f"仿真 MES 启动超时（{BASE}），请检查端口 {PORT} 是否被占用")
        yield BASE
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
