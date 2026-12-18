# 多步骤科研数据分析

版本 5.0.0 · MIT

把科研表格的只读摄入、行级 SQLite 对账、声明式清洗/联表/派生、双轨参数与非参数统计、出版级出图与单源 `{{metric_key}}` 报告回填串成完整可复查的 5 阶段流水线。

## 本地试用

在技能根目录运行。末项填写一个新的或空的外部目录。Windows 可将 `python3` 换成 `python`。

```bash
python3 -B examples/run_demo.py ../demo-04
```

合成示例包含 15 行剂量-响应测量记录。脚本完成 IQR 异常值标记、描述统计、Spearman 相关与组间比较，并回填报告且独立复跑比对产物一致。

运行环境为 Python 3.9+ standard library with sqlite3（可选 SciPy、NumPy 与 Matplotlib）。

## 使用自己的材料

按照 [SKILL.md](SKILL.md) 初始化、编辑规格与报告模板并执行 5 阶段流水线。可对照[规格示例](assets/pipeline-template.json)和[口径说明](references/stats-and-cleaning-rules.md)填写。

- [复核指南](REVIEWER_GUIDE.md)介绍从哪一份结果开始看。
- [测试说明](benchmarks/BENCHMARK.md)列出回归与专项检查命令。
- [任务与交付](SUBMISSION.md)说明适用范围与使用价值。

## v5.0.0 升级亮点

- **步骤级剔除台账（首因 vs 重叠诱因 + 确定性重放）**：清洗/联表/筛选全程导出 `exclusion-ledger.csv`（区分 `first_exclusion_step` 与 `all_triggered_exclusion_steps`）与 `stage-attrition.csv`（记录 `raw_n -> stage_k -> included_n` 及集合 SHA-256），自动校验 `deterministic_replay_match == true`。
- **顺序无关完整 `(group, metric)` 回填与逐字段真分母溯源**：支持多列 `group_by`、声明式 `report_bindings` 与键序无关行内语法 `{{D[site=North,arm=Ctrl].response.mean:.2f}}`，逐字段导出 `source_table`、`filter_stage`、精确 `n`、`eligible_rows`、`missing_in_field` 与 `unit` 至 `metric-provenance.json` 与 `claim-provenance.csv`（附精确字符偏移）。
- **非零舍入守卫（`_format_num_safe`）**：报表、回填正文与图表全程防小非零值（如 `0.0004`）误显为 `0.00`。
- **重名/碰撞组标签自动消歧**：对清洗/截断碰撞的组名（如 `"A-1"` vs `"A 1"`、同前缀长标签）在指标键、报告汇总表与 SVG/PNG 图表中确定性消歧并写入 `group_label_map`。
- 完整保留 v4.1.1 非阻断软告警、`compare_rows`/`compare_metrics` SQLite 对账、`row-lineage.csv`、`report-bindings.csv`、`file_map`、`contract_fields`/`result_extra` 与可搬迁复跑闭环。
