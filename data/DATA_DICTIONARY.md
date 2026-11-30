# 场景一数据字典（教学模拟声明）

> 本目录全部数据均为**教学模拟数据**。运行参数取自 AI4I 2020 风格的合成序列，
> 仅用于演示智能体链路，**不代表任何真实机床/CNC 的历史数据，也不能替代维修知识**。

| 文件 | 记录数 | 关键字段 | 约束 / 处理 |
| --- | --- | --- | --- |
| equipment_master.csv | 9 | 设备编号、型号、位置(工位)、关键部件、台账版本 | 台账版本按月更新（v2026-11），由车间设备管理员维护；设备编号不存在时转人工 |
| maintenance_manual.csv | 45 | 手册编号、型号、故障码、检查步骤、处理办法、安全事项、交底章节 | 每台设备 1 份手册，按故障码分章节；检索结果必须带手册编号与交底章节 |
| work_orders.csv | 83 | 设备编号、日期、故障码、根因、维修动作、备件、耗时、结果 | 检索必须以设备编号为过滤条件；结果标注相似度与来源 |
| spare_parts.csv | 25 | 编号、名称、适用机型、数量、单位、库位、替代品、安全库存 | 低于安全库存时给出替代品；SP-012 库存 2 件（低于安全库存 5） |
| telemetry_synthetic.csv | 10000 | AI4I 14 列 + event_time、source、mapped_equipment_id、is_teaching_synthetic | source=AI4I_2020_Predictive_Maintenance_Dataset/synthetic_teaching_copy；通过 source 元数据与 mapped_equipment_id 映射到设备；is_teaching_synthetic=TRUE |

## 故障码对照

| 代码 | 中文含义 |
| --- | --- |
| TWF | 刀具磨损故障 |
| HDF | 散热失效 |
| PWF | 功率失效 |
| OSF | 过应变失效 |
| RNF | 随机故障 |

## 当前报警设置（用于演示）

数据末尾记录 UDI=10000：mapped_equipment_id=EQ-C4-003、工位 C4-03、故障码 HDF（散热失效）、
event_time=2026-11-30 12:50:00。其余故障记录时间均早于该时刻，因此智能体应识别到唯一当前报警。
