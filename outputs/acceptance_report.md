# 场景一：设备维修助手智能体 · 验收报告

- 演示请求：C4车间注塑机报警，请抽出故障排序并给出维修工单。
- 验收结果：24/24 项通过

| 序号 | 验收项 | 结果 | 说明 |
| --- | --- | --- | --- |
| 1 | ReAct 推理轨迹已生成 | PASS | 轨迹步数 7 |
| 2 | 每步含 Thought/Action/Observation | PASS | 逐步核验思考-行动-观察三要素 |
| 3 | 按工具名[参数] 格式调用（ReAct Action 协议） | PASS | Actions: ['get_equipment_master[{"workshop": "C4车间", "equipment_type": "注塑机"}]', 'query_maintenance_manual[{"model": "IM-200T", "fault_code": "HDF"}]', 'query_past_work_orders[{"equipment_id": "EQ-C4-003", "fault_code": "HDF", "model": "IM-200T"}]', 'check_spare_parts[{}]', 'tools_asset_summary[{}]', 'create_work_order_draft[{}]'] |
| 4 | 以 Finish 结束循环 | PASS | 末步 Action: Finish[三段式维修答复已生成] |
| 5 | LLM 模式标识可读 | PASS | 当前模式 rule（live=真实LLM，rule=规则大脑降级） |
| 6 | 设备/工位/故障码识别 | PASS | 识别结果 {'status': 'ok', 'equipment_id': 'EQ-C4-003', 'model': 'IM-200T', 'station': 'C4-03', 'fault_code': 'HDF', 'alarm_UDI': '10000'} |
| 7 | 工具调用顺序（3.4） | PASS | 实际顺序 ['get_equipment_master', 'get_equipment_master', 'query_maintenance_manual', 'query_past_work_orders', 'check_spare_parts', 'tools_asset_summary', 'create_work_order_draft'] |
| 8 | 四级检索策略（3.4） | PASS | 实际检索层级 ['严格匹配', '前缀匹配']；人工审批为控制步骤，不计入检索层级 |
| 9 | 回答含依据标记：台账 | PASS | 回答文本核验 |
| 10 | 回答含依据标记：手册 | PASS | 回答文本核验 |
| 11 | 回答含依据标记：历史工单 | PASS | 回答文本核验 |
| 12 | 回答含依据标记：运行参数 | PASS | 回答文本核验 |
| 13 | 回答含依据标记：备件库 | PASS | 回答文本核验 |
| 14 | 回答含依据标记：教学模拟 | PASS | 回答文本核验 |
| 15 | 输出格式（设备状态/检查项目/执行流程） | PASS | 三个二级标题齐全 |
| 16 | 关键字段准确率 100% | PASS | 缺失字段 [] |
| 17 | 未审批不写入 MES | PASS | 审计日志为空且草稿状态 DRAFT |
| 18 | 审批后写入 MES（审批人+工单编号） | PASS | MES 审计记录 [{'work_order_id': 'MES-WO-20261130-001', 'draft_id': 'DRAFT-20261130152319', 'equipment_id': 'EQ-C4-003', 'fault_code': 'HDF', 'approver': '张工（C4车间设备主管）', 'written_at': '2026-11-30 15:23:19', 'note': '人工审批通过后写入 MES（本地模拟）'}] |
| 19 | 审批工具最后调用 | PASS | 实际顺序 ['get_equipment_master', 'get_equipment_master', 'query_maintenance_manual', 'query_past_work_orders', 'check_spare_parts', 'tools_asset_summary', 'create_work_order_draft', 'approve_work_order'] |
| 20 | 无信息时拒绝回答且不生成工单 | PASS | 未定位设备，转人工，无新工单、无新 MES 写入 |
| 21 | 缺审批人拒绝写入 | PASS | 审批人与工单编号任一缺失即拒绝 |
| 22 | 设备编号一致性 | PASS | 草稿设备存在台账 |
| 23 | 备件编号一致性 | PASS | 草稿备件均存在库存表 |
| 24 | 运行参数来源元数据 | PASS | 10000 条均标注教学模拟来源并映射到台账设备 |

## 灰度上线检查单

- [x] 台账、备件、运行参数三表设备/备件编号一致
- [x] 运行参数带 source 元数据与教学模拟声明，不与真实 CNC 历史混淆
- [x] 设备不存在 / 故障码缺失 / 关键字段不全时拒绝生成工单
- [x] 未审批不写入 MES；审批人 + 工单编号齐全才写入，且留下审计日志
- [ ] 灰度期间人工抽查 every 工单草稿（建议 100% 复核一周后逐步降至抽样）
- [ ] 接入真实 MES / 手册 / 台账 API 后重跑本验收脚本
