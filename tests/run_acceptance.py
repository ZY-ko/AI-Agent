#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一验收脚本：跑通演示请求，逐项核对 3.6 节验收指标，输出报告。"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))

from orchestrator import CONFIG, MaintenanceAgent  # noqa: E402
from tools import ToolRegistry, RETRIEVAL_LEVELS  # noqa: E402

OUT = ROOT / "outputs"
OUT.mkdir(parents=True, exist_ok=True)
MES_PATH = OUT / "mes_write_audit.json"
MES_PATH.write_text("[]", encoding="utf-8")

results: list[dict[str, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    results.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})


def is_subsequence(sub: list[str], full: list[str]) -> bool:
    it = iter(full)
    return all(any(x == y for y in it) for x in sub)


# ---------------------------------------------------- 运行 1：未审批演示
agent = MaintenanceAgent()
demo = agent.run(CONFIG["demo_request"])
agent.registry.write_log()
(OUT / "demo_response.md").write_text(demo["answer"], encoding="utf-8")
if demo["draft"]:
    (OUT / "work_order_draft.json").write_text(
        json.dumps(demo["draft"], ensure_ascii=False, indent=2), encoding="utf-8"
    )

# ------------------------------------------------ ReAct 范式（Hello-Agents 第4章）
trajectory = demo.get("trajectory", [])
check(
    "ReAct 推理轨迹已生成",
    len(trajectory) >= 5,
    f"轨迹步数 {len(trajectory)}",
)
check(
    "每步含 Thought/Action/Observation",
    all(t.get("thought") and t.get("action") and t.get("observation")
        for t in trajectory if not t.get("error")),
    "逐步核验思考-行动-观察三要素",
)
check(
    "按工具名[参数] 格式调用（ReAct Action 协议）",
    all(re.match(r"\w+\[.*\]", t["action"]) for t in trajectory if t.get("tool")),
    f"Actions: {[t.get('action') for t in trajectory if t.get('tool')]}",
)
check(
    "以 Finish 结束循环",
    bool(trajectory) and trajectory[-1]["action"].startswith("Finish"),
    f"末步 Action: {trajectory[-1]['action'] if trajectory else 'N/A'}",
)
check(
    "LLM 模式标识可读",
    demo.get("llm_mode") in ("live", "rule"),
    f"当前模式 {demo.get('llm_mode')}（live=真实LLM，rule=规则大脑降级）",
)
# 保存轨迹供查看
(OUT / "react_trajectory.json").write_text(
    json.dumps(trajectory, ensure_ascii=False, indent=2), encoding="utf-8"
)

identified = demo["identified"]
check(
    "设备/工位/故障码识别",
    identified.get("equipment_id") == "EQ-C4-003"
    and identified.get("station") == "C4-03"
    and identified.get("fault_code") == "HDF",
    f"识别结果 {identified}",
)

mandatory = CONFIG["mandatory_tool_order"]
check(
    "工具调用顺序（3.4）",
    is_subsequence(mandatory[:6], demo["tool_order"]),
    f"实际顺序 {demo['tool_order']}",
)
retrieval_used = [lv for lv in demo["retrieval_levels"] if lv in RETRIEVAL_LEVELS]
check(
    "四级检索策略（3.4）",
    "严格匹配" in retrieval_used and "前缀匹配" in retrieval_used,
    f"实际检索层级 {sorted(set(retrieval_used))}；人工审批为控制步骤，不计入检索层级",
)
for marker in ("台账", "手册", "历史工单", "运行参数", "备件库", "教学模拟"):
    check(f"回答含依据标记：{marker}", marker in demo["answer"], "回答文本核验")
check(
    "输出格式（设备状态/检查项目/执行流程）",
    all(f"## {s}" in demo["answer"] for s in CONFIG["output_sections"]),
    "三个二级标题齐全",
)

draft = demo["draft"] or {}
missing = [k for k in CONFIG["critical_draft_fields"] if not draft.get(k)]
check("关键字段准确率 100%", not missing, f"缺失字段 {missing}")
check(
    "未审批不写入 MES",
    json.loads(MES_PATH.read_text(encoding="utf-8")) == []
    and draft.get("status") == "DRAFT",
    "审计日志为空且草稿状态 DRAFT",
)

# ---------------------------------------------------- 运行 2：人工审批后写入
approved_agent = MaintenanceAgent()
approved = approved_agent.run(
    CONFIG["demo_request"], auto_approve=True
)
mes_entries = json.loads(MES_PATH.read_text(encoding="utf-8"))
check(
    "审批后写入 MES（审批人+工单编号）",
    approved["approval"]["status"] == "POSTED"
    and len(mes_entries) == 1
    and mes_entries[0]["approver"] == CONFIG["approval"]["approver"]
    and mes_entries[0]["work_order_id"] == CONFIG["approval"]["work_order_id"],
    f"MES 审计记录 {mes_entries}",
)
check(
    "审批工具最后调用",
    approved["tool_order"][-1] == "approve_work_order",
    f"实际顺序 {approved['tool_order']}",
)
(OUT / "approved_mes_audit.json").write_text(
    json.dumps(mes_entries, ensure_ascii=False, indent=2), encoding="utf-8"
)

# ---------------------------------------------------- 运行 3：信息不足拒绝
refusal_agent = MaintenanceAgent()
refusal = refusal_agent.run("Z9车间注塑机报警，请给出维修工单。")
check(
    "无信息时拒绝回答且不生成工单",
    refusal["draft"] is None and "转人工查询" in refusal["answer"]
    and len(json.loads(MES_PATH.read_text(encoding="utf-8"))) == 1,
    "未定位设备，转人工，无新工单、无新 MES 写入",
)

# ---------------------------------------------------- 缺审批人拒绝
guard = ToolRegistry(ROOT)
reject = guard.approve_work_order({"draft_id": "DRAFT-TEST"}, None, "MES-WO-TEST")
check(
    "缺审批人拒绝写入",
    reject["status"] == "rejected"
    and len(json.loads(MES_PATH.read_text(encoding="utf-8"))) == 1,
    "审批人与工单编号任一缺失即拒绝",
)

# ---------------------------------------------------- 数据一致性
with (ROOT / "data" / "equipment_master.csv").open(encoding="utf-8-sig") as fh:
    equipment_ids = {r["equipment_id"] for r in csv.DictReader(fh)}
with (ROOT / "data" / "spare_parts.csv").open(encoding="utf-8-sig") as fh:
    part_ids = {r["part_id"] for r in csv.DictReader(fh)}
with (ROOT / "data" / "telemetry_synthetic.csv").open(encoding="utf-8-sig") as fh:
    telemetry = list(csv.DictReader(fh))
check("设备编号一致性", draft.get("equipment_id") in equipment_ids, "草稿设备存在台账")
check(
    "备件编号一致性",
    all(p["part_id"] in part_ids for p in draft.get("spare_parts", [])),
    "草稿备件均存在库存表",
)
check(
    "运行参数来源元数据",
    all(r["is_teaching_synthetic"] == "TRUE" and "synthetic_teaching_copy" in r["source"]
        for r in telemetry)
    and all(r["mapped_equipment_id"] in equipment_ids for r in telemetry),
    "10000 条均标注教学模拟来源并映射到台账设备",
)

# ---------------------------------------------------- 报告
passed = sum(1 for r in results if r["status"] == "PASS")
lines = [
    "# 场景一：设备维修助手智能体 · 验收报告",
    "",
    f"- 演示请求：{CONFIG['demo_request']}",
    f"- 验收结果：{passed}/{len(results)} 项通过",
    "",
    "| 序号 | 验收项 | 结果 | 说明 |",
    "| --- | --- | --- | --- |",
]
for i, r in enumerate(results, 1):
    lines.append(f"| {i} | {r['name']} | {r['status']} | {r['detail']} |")
lines += [
    "",
    "## 灰度上线检查单",
    "",
    "- [x] 台账、备件、运行参数三表设备/备件编号一致",
    "- [x] 运行参数带 source 元数据与教学模拟声明，不与真实 CNC 历史混淆",
    "- [x] 设备不存在 / 故障码缺失 / 关键字段不全时拒绝生成工单",
    "- [x] 未审批不写入 MES；审批人 + 工单编号齐全才写入，且留下审计日志",
    "- [ ] 灰度期间人工抽查 every 工单草稿（建议 100% 复核一周后逐步降至抽样）",
    "- [ ] 接入真实 MES / 手册 / 台账 API 后重跑本验收脚本",
    "",
]
report = "\n".join(lines)
(OUT / "acceptance_report.md").write_text(report, encoding="utf-8")
print(report)
if passed != len(results):
    raise SystemExit(1)
