---
name: multistep-scientific-data-analysis
description: >-
  Reproducible analysis of CSV/TSV, JSON and read-only SQLite. Reconcile records, audit joins,
  compute statistics, plot results and bind report values to source metrics.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ standard library with sqlite3; optional SciPy, NumPy and Matplotlib"
---

# 多步骤科研数据分析

核对主表粒度、联接键、辅助表用途和 SQL 对账口径。让报告中的每个结果都可追溯到 `metrics-registry.json`。

## 一、生成与核对分析方案

保持 `/input` 与程序目录只读，独立设置工作目录与输出目录（预算 64 req / 900s）：

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"
CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"
OUT="${OUT:-/app/output}"
ENGINE="$SKILL_DIR/scripts/pipeline_engine.py"
SPEC="$WORK/pipeline-spec.json"
TPL="$WORK/report-template.md"

# 1) 只读快照全列画像、CSV-vs-SQLite 一致性核对，输出 starter 规格与早期 partial 检查点
python3 -B "$ENGINE" init --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
[ -e "$SPEC" ] || cp "$WORK/pipeline-spec.starter.json" "$SPEC"
[ -e "$TPL" ] || cp "$WORK/report-template.starter.md" "$TPL"
```

读 `case.json`、`case-brief.md`、`data-inventory.json` 与 `data-dictionary.starter.csv`。核对目标列、缺失码、组别样本数和必交项。候选方案最多选 16 个描述列并保留目标列。若换结局列，同时修改 `$SPEC` 与 `$TPL`。

## 二、按阶段修改规格

1. `primary_source` 填相对路径，SQLite 补 `table` 或只读查询。`sql_queries[]` 中，逐行对账用 `"compare_rows":{"text":["id"],"numeric":["y"]}`，汇总对账用 `"compare_metrics":{"avg_y":"D.y.mean"}`。
2. 按需标缺失、改列名、去重、联表、派生和标异常。冲突键写明 `keep`，联表声明 `on`、`columns`、`validate`。查 `cleaning-ledger.csv` 和 `row-lineage.csv`，防止多对多放大。
3. `analyses[]` 可选 `describe`、`group_compare`、`correlation`、`corr_matrix`、`ols_regression`、`chi_square`。同一组假设用 `family_id` 进行 Holm 校正。独立表用 `source_file`。核查有效样本数和敏感性结果。
4. 查看 SVG、PNG、PDF 与拼版图，核对轴、单位和数据来源。
5. 报告用 `{{D.response.mean:.2f}}`、`{{G.p_primary:.4g}}` 引用已生成指标。无法估计的值注明原因。

下例中的字段、联接关系和缺失码须按实际数据替换。

```json
{
  "case_id": "<exact case_id from case.json>",
  "status": "answered",
  "primary_source": {"type": "file", "file": "main.csv"},
  "units": {"response": "mg/L", "dose": "mM"},
  "cleaning_steps": [
    {"op": "mark_missing", "tokens_by_column": {"response": ["-999", "NA"]}},
    {"op": "left_join", "file": "meta.csv", "on": ["sample_id"], "columns": ["group"], "validate": "many_to_one", "allow_unmatched": false},
    {"op": "derive_column", "column": "resp_norm", "expr": "response / 100", "unit": "ratio"},
    {"op": "flag_outliers_iqr", "columns": ["response"], "k": 1.5, "note": "Keep for primary; run sensitivity."}
  ],
  "sql_queries": [],
  "analyses": [
    {"id": "D", "type": "describe", "columns": ["dose", "response", "resp_norm"]},
    {"id": "G", "type": "group_compare", "group_col": "group", "value_col": "response", "family_id": "primary"},
    {"id": "C", "type": "correlation", "x_col": "dose", "y_col": "response", "primary_test": "spearman", "family_id": "primary"}
  ],
  "contract_fields": {},
  "file_map": {}
}
```

详尽字段与统计口径见 [assets/pipeline-template.json](assets/pipeline-template.json)、[references/stats-and-cleaning-rules.md](references/stats-and-cleaning-rules.md) 与 [references/domain-rules.md](references/domain-rules.md)。

## 三、运行与复核

```bash
# 2) 运行 5 阶段流水线、生成图表、回填报告并产出复现脚本
python3 -B "$ENGINE" run --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT" \
  --spec "$SPEC" --report-template "$TPL"

# 3) 独立核验输入不可变性、产出完整性与交付哈希
python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --report "$WORK/delivery-review.json"
```

## 四、交付检查

- 对照 `output_contract` 核实编号、状态、顶层字段和文件名。新增字段用 `contract_fields` 或 `result_extra`，文件别名用 `file_map`。
- 检查空表、联接失败、缺失必交项和报告未回填值。次要分析无法估计时解释原因，不补造数值。
- 核对 `stage-checkpoints.json`、`validation.json`、`report-bindings.csv`、`metrics-registry.json` 与 `analysis-report.md`，确认 `unresolved_backfill_keys` 为 0。
