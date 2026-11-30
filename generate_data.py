#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""场景一（设备维修助手智能体）教学模拟数据生成器。

仅使用 Python 标准库。生成的数据全部为教学模拟数据：
- 台账 / 手册 / 历史工单 / 备件库存：按截图 3.2 节字段要求手工构造的模拟数据；
- 运行参数：AI4I 2020 风格的合成序列数据，带 source 元数据与设备标识映射，
  明确标注 is_teaching_synthetic=TRUE，绝不冒充真实 CNC 历史数据。
"""
from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

SEED = 20261130
random.seed(SEED)

WORKSHOP = "C4车间"
FAULT_NAMES = {
    "TWF": "刀具磨损故障",
    "HDF": "散热失效",
    "PWF": "功率失效",
    "OSF": "过应变失效",
    "RNF": "随机故障",
}
MODELS = ["IM-120T", "IM-160T", "IM-200T"]
MODEL_COMPONENTS = {
    "IM-120T": "螺杆|料筒|加热圈|液压泵",
    "IM-160T": "螺杆|料筒|加热圈|顶出机构|模板",
    "IM-200T": "螺杆|料筒|加热圈|液压泵|顶出机构",
}
SYNTHETIC_SOURCE = "AI4I_2020_Predictive_Maintenance_Dataset/synthetic_teaching_copy"


def write_csv(filename: str, header: list[str], rows: list[list]) -> None:
    path = DATA_DIR / filename
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    print(f"[生成] {path.name}: {len(rows)} 行")


# ---------------------------------------------------------------- 设备台账
equipments: list[dict] = []
for idx in range(1, 10):
    eid = f"EQ-C4-{idx:03d}"
    model = MODELS[(idx - 1) % len(MODELS)]
    equipments.append(
        {
            "equipment_id": eid,
            "equipment_name": "注塑机",
            "model": model,
            "workshop": WORKSHOP,
            "station": f"C4-{idx:02d}",
            "key_components": MODEL_COMPONENTS[model],
            "ledger_version": "v2026-11",
            "updated_at": "2026-11-01",
            "ledger_owner": "C4车间设备管理员",
            "source": "教学模拟_台账",
        }
    )

write_csv(
    "equipment_master.csv",
    [
        "equipment_id", "equipment_name", "model", "workshop", "station",
        "key_components", "ledger_version", "updated_at", "ledger_owner", "source",
    ],
    [[e[k] for k in [
        "equipment_id", "equipment_name", "model", "workshop", "station",
        "key_components", "ledger_version", "updated_at", "ledger_owner", "source",
    ]] for e in equipments],
)

# ---------------------------------------------------------------- 维修手册
CHECKS = {
    "TWF": "1)核对刀具磨损计数；2)检查螺杆/料筒间隙；3)取样观察制品毛刺",
    "HDF": "1)检查冷却风扇与散热风道；2)测量进出风口温差；3)检查液压油温与油位",
    "PWF": "1)测量主电机三相电流；2)检查电源与驱动器告警码；3)核对负载设定",
    "OSF": "1)检查锁模力与过应变设定；2)检查模板平行度；3)检查顶出机构限位",
    "RNF": "1)读取控制器故障日志；2)检查传感器接插件；3)复位后空载复现",
}
ACTIONS = {
    "TWF": "更换磨损件并重置刀具寿命计数",
    "HDF": "清灰/更换冷却风扇，复核散热风道，必要时补充液压油",
    "PWF": "恢复供电或更换驱动器，重新标定负载参数",
    "OSF": "调整锁模力与限位开关，校正模板",
    "RNF": "按日志定位并紧固接插件，无法复现则转设备工程师",
}
SAFETY = "断电挂牌后再开盖；高温料筒需冷却至 60℃ 以下；试机须两人复核"

manual_rows = []
for e in equipments:
    for code, name in FAULT_NAMES.items():
        manual_rows.append([
            f"MN-{e['equipment_id']}", e["equipment_id"], e["model"],
            f"{code}-故障处理", f"{code} {name}", code,
            CHECKS[code], ACTIONS[code], SAFETY,
            f"{e['equipment_id']} 维修手册·{code} 章节", "教学模拟_维修手册",
        ])
write_csv(
    "maintenance_manual.csv",
    [
        "manual_id", "equipment_id", "model", "section", "symptom", "fault_code",
        "check_steps", "repair_action", "safety_notice", "handover_section", "source",
    ],
    manual_rows,
)

# ---------------------------------------------------------------- 历史工单
ROOT_CAUSES = {
    "TWF": ["刀具寿命到期", "物料杂质导致异常磨损", "螺杆间隙偏大"],
    "HDF": ["散热风道积灰", "冷却风扇轴承卡滞", "液压油位偏低"],
    "PWF": ["驱动器过流保护", "输入电压波动", "负载设定错误"],
    "OSF": ["锁模力设定过高", "限位开关偏移", "模板变形"],
    "RNF": ["接插件松动", "传感器瞬时干扰", "原因待查"],
}
PART_BY_FAULT = {
    "TWF": "SP-001", "HDF": "SP-012", "PWF": "SP-018", "OSF": "SP-021", "RNF": "SP-024",
}
base_date = datetime(2026, 11, 30)
work_order_rows = []
for i in range(1, 81):
    e = equipments[(i * 3 + 1) % len(equipments)]
    code = list(FAULT_NAMES.keys())[(i * 7) % 5]
    order_date = (base_date - timedelta(days=random.randint(1, 180))).strftime("%Y-%m-%d")
    work_order_rows.append([
        f"WO-{i:04d}", e["equipment_id"], e["model"], order_date, code,
        FAULT_NAMES[code], random.choice(ROOT_CAUSES[code]),
        ACTIONS[code], PART_BY_FAULT[code], random.randint(25, 180),
        random.choice(["已关闭", "已关闭", "已关闭", "转工程师"]),
        "教学模拟_历史工单",
    ])
# 保证演示设备有足量 HDF 工单用于相似度排序
for j, cause in enumerate(["散热风道积灰", "冷却风扇轴承卡滞", "液压油位偏低"]):
    work_order_rows.append([
        f"WO-HDF-{j + 1:02d}", "EQ-C4-003", "IM-200T",
        (base_date - timedelta(days=7 * (j + 1))).strftime("%Y-%m-%d"),
        "HDF", "散热失效", cause, ACTIONS["HDF"], "SP-012",
        45 + j * 15, "已关闭", "教学模拟_历史工单",
    ])
write_csv(
    "work_orders.csv",
    [
        "order_id", "equipment_id", "model", "order_date", "fault_code", "fault_desc",
        "root_cause", "repair_action", "spare_part_id", "duration_min", "result", "source",
    ],
    work_order_rows,
)

# ---------------------------------------------------------------- 备件库存
parts = [
    ("SP-001", "螺杆磨损修复组件"), ("SP-002", "料筒内衬"), ("SP-003", "加热圈(小)"),
    ("SP-004", "加热圈(中)"), ("SP-005", "加热圈(大)"), ("SP-006", "液压泵密封圈"),
    ("SP-007", "顶出油缸"), ("SP-008", "模板调整垫片"), ("SP-009", "主电机轴承"),
    ("SP-010", "驱动器风扇"), ("SP-011", "温控仪表"), ("SP-012", "冷却风扇"),
    ("SP-013", "散热风机组件(替代)"), ("SP-014", "风道滤网"), ("SP-015", "液压油(46#)"),
    ("SP-016", "油位传感器"), ("SP-017", "断路器"), ("SP-018", "驱动器模块"),
    ("SP-019", "电源滤波器"), ("SP-020", "电流互感器"), ("SP-021", "限位开关"),
    ("SP-022", "锁模力传感器"), ("SP-023", "模板校正套件"), ("SP-024", "传感器接插件"),
    ("SP-025", "控制器电池"),
]
substitutes = {"SP-012": "SP-013", "SP-018": "SP-019"}
part_rows = []
for i, (pid, name) in enumerate(parts):
    qty = 2 if pid == "SP-012" else random.randint(3, 40)
    safety_stock = 5 if pid == "SP-012" else 3
    applicable = "IM-200T" if pid in {"SP-012", "SP-013", "SP-021"} else "|".join(MODELS)
    part_rows.append([
        pid, name, applicable, qty, "件", f"备件库-A-{i // 5 + 1:02d}-{i % 5 + 1:02d}",
        substitutes.get(pid, ""), safety_stock, "教学模拟_备件库存",
    ])
write_csv(
    "spare_parts.csv",
    [
        "part_id", "part_name", "applicable_models", "qty", "unit", "bin_location",
        "substitute_part_id", "safety_stock", "source",
    ],
    part_rows,
)

# ---------------------------------------------------------------- 运行参数（AI4I 风格合成）
telemetry_rows = []
start_time = datetime(2026, 11, 1, 0, 0, 0)
for i in range(1, 10001):
    air_temp = round(random.gauss(298.1, 1.8), 1)
    process_temp = round(air_temp + random.gauss(10.0, 1.2), 1)
    rpm = int(random.gauss(1500, 180))
    torque = round(random.gauss(40.0, 8.0), 1)
    tool_wear = i % 250
    failure = 1 if random.random() < 0.034 else 0
    fault_flags = {code: 0 for code in FAULT_NAMES}
    if failure:
        fault_flags[random.choice(list(FAULT_NAMES))] = 1
    telemetry_rows.append([
        i, f"{random.choice(['L', 'M', 'H'])}{14860 + i}", random.choice(["L", "M", "H"]),
        air_temp, process_temp, rpm, torque, tool_wear, failure,
        fault_flags["TWF"], fault_flags["HDF"], fault_flags["PWF"],
        fault_flags["OSF"], fault_flags["RNF"],
        (start_time + timedelta(minutes=i * 4)).strftime("%Y-%m-%d %H:%M:%S"),
        SYNTHETIC_SOURCE, equipments[i % 9]["equipment_id"], "TRUE",
    ])

# 构造唯一的“当前报警”：EQ-C4-003 在数据集末尾触发 HDF
last = telemetry_rows[-1]
last[8] = 1
for col in (9, 10, 11, 12, 13):
    last[col] = 0
last[10] = 1  # HDF
last[14] = "2026-11-30 12:50:00"
last[15] = SYNTHETIC_SOURCE
last[16] = "EQ-C4-003"
last[17] = "TRUE"

write_csv(
    "telemetry_synthetic.csv",
    [
        "UDI", "product_id", "type", "air_temp_k", "process_temp_k",
        "rotational_speed_rpm", "torque_nm", "tool_wear_min", "machine_failure",
        "TWF", "HDF", "PWF", "OSF", "RNF", "event_time",
        "source", "mapped_equipment_id", "is_teaching_synthetic",
    ],
    telemetry_rows,
)

# ---------------------------------------------------------------- 数据字典与来源声明
dictionary = f"""# 场景一数据字典（教学模拟声明）

> 本目录全部数据均为**教学模拟数据**。运行参数取自 AI4I 2020 风格的合成序列，
> 仅用于演示智能体链路，**不代表任何真实机床/CNC 的历史数据，也不能替代维修知识**。

| 文件 | 记录数 | 关键字段 | 约束 / 处理 |
| --- | --- | --- | --- |
| equipment_master.csv | {len(equipments)} | 设备编号、型号、位置(工位)、关键部件、台账版本 | 台账版本按月更新（v2026-11），由车间设备管理员维护；设备编号不存在时转人工 |
| maintenance_manual.csv | {len(manual_rows)} | 手册编号、型号、故障码、检查步骤、处理办法、安全事项、交底章节 | 每台设备 1 份手册，按故障码分章节；检索结果必须带手册编号与交底章节 |
| work_orders.csv | {len(work_order_rows)} | 设备编号、日期、故障码、根因、维修动作、备件、耗时、结果 | 检索必须以设备编号为过滤条件；结果标注相似度与来源 |
| spare_parts.csv | {len(part_rows)} | 编号、名称、适用机型、数量、单位、库位、替代品、安全库存 | 低于安全库存时给出替代品；SP-012 库存 {2} 件（低于安全库存 {5}） |
| telemetry_synthetic.csv | 10000 | AI4I 14 列 + event_time、source、mapped_equipment_id、is_teaching_synthetic | source={SYNTHETIC_SOURCE}；通过 source 元数据与 mapped_equipment_id 映射到设备；is_teaching_synthetic=TRUE |

## 故障码对照

| 代码 | 中文含义 |
| --- | --- |
"""
for code, name in FAULT_NAMES.items():
    dictionary += f"| {code} | {name} |\n"

dictionary += """
## 当前报警设置（用于演示）

数据末尾记录 UDI=10000：mapped_equipment_id=EQ-C4-003、工位 C4-03、故障码 HDF（散热失效）、
event_time=2026-11-30 12:50:00。其余故障记录时间均早于该时刻，因此智能体应识别到唯一当前报警。
"""
(DATA_DIR / "DATA_DICTIONARY.md").write_text(dictionary, encoding="utf-8")
print("[生成] data/DATA_DICTIONARY.md")
print(f"[完成] 数据生成完毕，随机种子 {SEED}，结果可复现。")
