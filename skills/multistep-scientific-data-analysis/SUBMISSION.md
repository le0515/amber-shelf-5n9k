# 多步骤科研数据分析（v5.0.0）

## 好任务

围绕多表/SQLite 科研分析工单，清晰界定主表粒度、联表基数、独立子表分析、单源数值回填与 `output_contract` 交付要求，做到从原始数据到最终报告全程可溯源、可复跑。

## 好作品

通过 5 阶段确定性编排引擎打通全链路：
1. **只读摄入与对账**：登记输入 SHA-256、只读 URI 访问 SQLite，支持 `compare_rows` 逐行核对与 `compare_metrics` 指标核对；
2. **非静默清洗、步骤级剔除台账与派生**：同步输出 `cleaning-ledger.csv`、`row-lineage.csv`、`exclusion-ledger.csv`（区分 `first_exclusion_step` 与 `all_triggered_exclusion_steps` 重叠诱因）、`stage-attrition.csv` 与 `join-audit.json`，并自动校验确定性重放一致性；
3. **双轨统计、重名组消歧与多重校正**：参数与非参数并行输出，碰撞/截断组名在指标键、报表与图表中确定性消歧，按 `family_id` 统一 Holm 校正；
4. **出版级矢量与 300-DPI 成图（含非零舍入守卫）**：同步输出可编辑 SVG、300-DPI PNG/PDF 及拼版概览图，小非零值绝不误显为 `0.00`；
5. **顺序无关 `(group, metric)` 单源回填与逐字段分母溯源**：支持声明式 `report_bindings` 与键序无关行内绑定，逐字段将 `source_table`、`filter_stage`、`n`、`eligible_rows`、`missing_in_field`、`unit` 与字符偏移写入 `metric-provenance.json` 与 `claim-provenance.csv`，对齐任意 `output_contract`。

## 好效果

修复了 v3.4 中软性告警（次要退化分析、列名相似解析、额外单位字段等）误将完整 5 阶段交付降级为 `partial` 的问题，同时保留对空表、清洗故障、零可用分析、未解析占位符和缺失必交件的严格拦截。

[合成示例](examples/minimal-demo/README.md)可在本地复现完整的 5 阶段执行、报告回填与可搬迁复跑验收。

## 边界与验收

只读 SQL 严格拦截写语句；联表右表重复键或过滤列缺失时非阻断隔离受影响分析并写明原因；`verify_delivery.py` 与 `reproduce_pipeline.py` 双重核验交付一致性。
