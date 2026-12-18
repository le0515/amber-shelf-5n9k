---
name: statistical-analysis-interpreter
description: >-
  Analyze CSV/TSV, JSON and read-only SQLite data. Report diagnostics, paired and independent
  tests, effect sizes, uncertainty, Holm/BH corrections and sensitivity to outliers.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ standard library with sqlite3; optional NumPy and SciPy"
---

# 科研统计分析与解读

先定独立观测单位、设计、主要结局和比较方向。每条结论绑定 `analysis_id`、样本分母及适用范围。

## 一、核对设计与数据

保持 `/input` 与程序目录只读，独立设置工作目录与输出目录（预算 64 req / 900s）：

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"
CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"
OUT="${OUT:-/app/output}"
ENGINE="$SKILL_DIR/scripts/stats_engine.py"
SPEC="$WORK/stats-spec.json"

# 1) 只读体检 CSV/TSV/JSON/SQLite、核对多源副本一致性并写入早期 partial 检查点
python3 -B "$ENGINE" init --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
[ -e "$SPEC" ] || cp "$WORK/stats-spec.starter.json" "$SPEC"
```

对照 `case.json` 的交付要求，查 `$WORK/corpus-digest.md`、`data-profile.json` 和 `inputs-inventory.csv` 中的表名、样本数、缺失码、重复观测与单位。

## 二、前提检验决策树与统计规范

先按研究设计和估计目标指定主检验，结合 Shapiro-Wilk、Levene 及图形检查解释前提。

- 独立两组用 `two_group_comparison`。比较均值可用 Welch t，比较秩用 Mann-Whitney U。同时报告两类结果，设 `sensitivity_iqr: true` 查看异常值影响。
- 多组用 `multi_group_comparison`。按方差与估计目标选 `one_way_anova`、`welch_anova` 或 `kruskal_wallis`，报告事后比较和 Holm 校正。
- 配对数据用 `paired_t`。宽表填同单位的 `x_col`、`y_col`，长表填 `pair_id`、`condition_col`、`before_level`、`after_level`。配对 t 用于主检验，双侧 Wilcoxon 供敏感性对照，去除零差值后不超过 64 对时用精确分布。
- `correlation` 报 Pearson 和 Spearman。`ols_regression` 核对 HC3、VIF、Breusch-Pagan 与交叉验证。`categorical_chi2` 的稀疏 2×2 表核对 Fisher 结果。
- 报告效应量、可估计的 95% CI 和 `practical_threshold`。用 `family_id` 划分假设族，核对主检验 `p_value_holm` 和 `p_value_bh`。

## 三、编写最小可执行规格（`$SPEC`）

按实际数据替换示例中的样本量、组别和列名。

```json
{
  "case_id": "<exact case_id from case.json>",
  "study_design": "observational_dataset",
  "dataset_provenance_notes": "Source table scope, observation unit, and measurement window.",
  "cleaning_rules": [{"rule_id": "R1", "target": "data.csv", "policy": "Complete-case per analysis; retain all measured rows with IQR sensitivity.", "rationale": "Avoid silent imputation."}],
  "analyses": [
    {"analysis_id": "D1", "analysis_type": "descriptive", "source_rel": "data.csv", "y_col": "value", "group_col": "group", "reported_n": 24, "units": {"value": "MPa"}},
    {"analysis_id": "G1", "analysis_type": "two_group_comparison", "source_rel": "data.csv", "group_col": "group", "group_a": "A", "group_b": "B", "y_col": "value", "primary_test": "welch_t", "family_id": "primary", "sensitivity_iqr": true, "reported_n": 24},
    {"analysis_id": "C1", "analysis_type": "correlation", "source_rel": "data.csv", "x_col": "dose", "y_col": "value", "primary_test": "spearman", "family_id": "primary", "reported_n": 24}
  ],
  "interpretations": [
    {"claim_id": "CL1", "analysis_id": "G1", "conclusion": "{computed_summary}", "assumptions_and_limits": "Observational association; report confounders and IQR sensitivity."},
    {"claim_id": "CL2", "analysis_id": "C1", "conclusion": "{computed_summary}", "assumptions_and_limits": "Rank association in observed sample; no causal extrapolation."}
  ],
  "exceptions": [],
  "contract_fields": {},
  "file_map": {}
}
```

SQLite 补 `table_name`，特殊缺失码用 `missing_tokens_by_column`，副本核对用 `compare_snapshot`。见[模板](assets/stats-spec-template.json)和[规则](references/domain-rules.md)。

## 四、执行构建与独立终验（`build` + `verify`）

```bash
# 2) 运行统计推断、前提诊断、多重校正、诊断图与报告生成
python3 -B "$ENGINE" build --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT" \
  --spec "$SPEC" --index "$WORK/material-index.json"

# 3) 独立核验输入不可变性、交付哈希与领域统计自洽性
python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --with-domain --report "$WORK/delivery-review.json"
```

## 五、交付检查

- 对齐 `case_id`、状态和必交项。新增字段写 `contract_fields` 或 `result_extra`，文件别名用 `file_map`，例如 `{"report.md":"statistical-report.md"}`。
- 解释次要分析无法估计的原因。主分析失败、必交项缺失或副本失配须明确报告。观察性结果注明混杂因素，避免因果外推。
- 核对 `validation.json`、`result.json`、`sample-accounting.csv`、`statistical-results.csv`、`statistical-assumptions-and-sensitivity.csv` 与 `statistical-report.md` 的状态、样本量和数值。
