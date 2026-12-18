---
name: multistep-scientific-data-analysis
description: >-
  Reproducible 5-stage scientific data analysis orchestrator for CSV/TSV/JSON
  and read-only SQLite inputs. Chains immutable ingestion & row-level SQLite
  reconciliation, step-level exclusion ledgers (first-exclusion vs overlapping
  causes + deterministic replay), dual-track statistics with duplicate-group
  disambiguation & Holm correction, non-zero rounding guard across reports and
  publication SVG/PNG/PDF charts, order-independent (group, metric) backfill
  with per-field denominator provenance, and output_contract verification.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ standard library with sqlite3; optional SciPy, NumPy and Matplotlib"
---

# 多步骤科研数据分析 5 阶段编排引擎（v5.0.0）

先读工单、数据字典和交付契约，明确主表粒度、联接键、独立子表与只读 SQL 对账口径。按 **摄入对账 → 清洗与剔除台账 → 双轨统计与组名消歧 → 出版出图 → 顺序无关回填与终验** 五阶段编排，确保报告中每个数字均有逐字段分母溯源且零手抄漂移。

## 一、标准 3 步闭环（`init` → 填写规格与模板 → `run` → `verify`）

保持 `/input` 与程序目录只读，独立设置工作与输出目录（预算 64 req / 900s）：
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"; CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"; OUT="${OUT:-/app/output}"
ENGINE="$SKILL_DIR/scripts/pipeline_engine.py"
SPEC="$WORK/pipeline-spec.json"; TPL="$WORK/report-template.md"
python3 -B "$ENGINE" init --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
cp "$WORK/pipeline-spec.starter.json" "$SPEC"
cp "$WORK/report-template.starter.md" "$TPL"
```
阅读 `$CASE`（核对 `case_id`、`output_contract.required_files`/`required_fields` 与 `status` 枚举）、`$WORK/case-brief.md`、`$WORK/data-inventory.json` 与 `$WORK/data-dictionary.starter.csv`，核实主表、辅助表、联接键与缺失码。

## 二、5 阶段编排规范与最小可执行规格（`$SPEC`）

1. **阶段 1（只读摄入与 SQLite 对账）**：`primary_source` 写相对文件名（SQLite 补 `table_name` 或只读 `SELECT`/`WITH`，严禁写 SQL）。行级对账配 `compare_rows`，指标对账配 `compare_metrics`。
2. **阶段 2（非静默清洗、步骤级剔除台账与确定性重放）**：`cleaning_steps[]` 按序执行 `mark_missing` → `rename_columns` → `drop_exact_duplicates`/`drop_key_duplicates`（冲突键须明示 `keep`）→ `left_join`（显式 `on`/`columns`/`validate`，可选 `drop_unmatched`）→ `derive_column`（AST 白名单）→ `flag_outliers_iqr`。导出 `cleaning-ledger.csv`、`row-lineage.csv`、**`exclusion-ledger.csv`**（分离 `first_exclusion_step` 与 `all_triggered_exclusion_steps` 重叠诱因）及 **`stage-attrition.csv`**，自动校验 `deterministic_replay_match == true`。
3. **阶段 3（双轨统计、重名组消歧与多重校正）**：支持 `describe`（含多列 `group_by`）、`group_compare`（2 组 Welch $t$ + 精确 DP Mann-Whitney $U$；≥ 3 组 Welch/One-way ANOVA + Kruskal-Wallis + Holm 事后）、`correlation`/`corr_matrix`、`ols_regression`（SE/CI/VIF/5 折 CV）、`chi_square`（2×2 自动 Fisher）。碰撞/截断重名组（如 `"A-1"` vs `"A 1"`）自动消歧至 `group_label_map`、指标键、报表与图表；按 `family_id` 统一 Holm 校正；辅助表写 `source_file`。
4. **阶段 4（出版级成图与非零舍入守卫）**：输出可编辑 SVG + 300-DPI PNG/PDF 与拼版图；报表与图表全程启用**非零舍入守卫**（小非零值如 `0.0004` 绝不误显为 `0.00`）。
5. **阶段 5（顺序无关 `(group, metric)` 回填与逐字段分母溯源）**：支持声明式 `report_bindings`、键序无关 `{{D[site=North,arm=Ctrl].response.mean:.2f}}` 与平铺 `{{G.p_primary:.4g}}`；逐字段将 `source_table`、`filter_stage`、`n`、`eligible_rows`、`missing_in_field` 与 `unit` 写入 **`metric-provenance.json`** 与 **`claim-provenance.csv`**（含字符偏移），保留 `report-bindings.csv`。

最小规格骨架（切勿猜字段名）：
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
    {"id": "D", "type": "describe", "columns": ["dose", "response", "resp_norm"], "group_by": ["group"]},
    {"id": "G", "type": "group_compare", "group_col": "group", "value_col": "response", "family_id": "primary"},
    {"id": "C", "type": "correlation", "x_col": "dose", "y_col": "response", "primary_test": "spearman", "family_id": "primary"}
  ],
  "report_bindings": {}, "contract_fields": {}, "file_map": {}
}
```
详尽字段见 [assets/pipeline-template.json](assets/pipeline-template.json)、[references/stats-and-cleaning-rules.md](references/stats-and-cleaning-rules.md) 与 [references/domain-rules.md](references/domain-rules.md)。

## 三、一键执行流水线与独立终验（`run` + `verify`）

```bash
python3 -B "$ENGINE" run --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT" \
  --spec "$SPEC" --report-template "$TPL"
python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --report "$WORK/delivery-review.json"
```

## 四、`output_contract` 合规与交付清点

- **零缝隙契约适配**：`result.json` 自动锁定 `case_id`、`status` 枚举与常见别名；自定义 `required_fields` 写 `contract_fields`/`result_extra`；自定义 `required_files` 适配常见别名并支持 `file_map` 映射，零未解析 `{{...}}`。
- **软告警与硬故障分离**：主清洗、统计、图表与报告均成功且满足契约时，次要退化分析、重名组消歧提示、相似列名解析与多余单位定义仅入 `warnings[]`，不误降 `partial`；仅空表、清洗故障、零成功分析、重放失配、未解析回填键或缺失必交件时标 `partial`。
- **交付抽检**：核对 `stage-checkpoints.json`、`validation.json`（`passed=true`/`valid=true`、`deterministic_replay_match=true`）、`exclusion-ledger.csv`、`stage-attrition.csv`、`claim-provenance.csv`、`report-bindings.csv`、`metric-provenance.json` 与 `analysis-report.md`。
