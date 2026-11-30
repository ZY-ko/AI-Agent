#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把场景一项目打包成可上传到云沙箱的 zip（仅标准库）。"""
from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "deploy" / "scenario1_maintenance_agent.zip"

INCLUDE_DIRS = ["agent", "data", "platform", "tests", "deploy/mes"]
INCLUDE_FILES = ["generate_data.py", "README.md", "ReAct重构说明.md", ".env.example"]
# 排除密钥/备份文件：绝不把真实 .env 或审计备份打进云端部署包
EXCLUDE_PARTS = {"__pycache__", ".git", ".pyc"}
EXCLUDE_NAMES = {".env"}
EXCLUDE_SUFFIXES = {".bak"}

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for d in INCLUDE_DIRS:
        for path in sorted((ROOT / d).rglob("*")):
            if not path.is_file():
                continue
            if any(part in EXCLUDE_PARTS for part in path.parts):
                continue
            if (path.suffix == ".pyc" or path.name in EXCLUDE_NAMES
                    or path.suffix in EXCLUDE_SUFFIXES):
                continue
            zf.write(path, path.relative_to(ROOT).as_posix())
    for name in INCLUDE_FILES:
        path = ROOT / name
        if path.exists():
            zf.write(path, path.relative_to(ROOT).as_posix())

print(f"[打包完成] {OUT}")
with zipfile.ZipFile(OUT) as zf:
    names = zf.namelist()
print(f"[文件数] {len(names)}")
print("\n".join(names[:20]))
if len(names) > 20:
    print(f"... 其余 {len(names) - 20} 个文件")
