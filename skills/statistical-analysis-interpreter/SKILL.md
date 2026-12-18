---
name: statistical-analysis-interpreter
description: >-
  Deterministic scientific statistical analysis & interpretation engine for
  CSV/TSV/JSON and read-only SQLite inputs. Automates assumption diagnostics
  (Shapiro-Wilk, Levene, Breusch-Pagan), shift-invariant parametric/non-parametric
  and paired tests (incl. paired sign Clopper-Pearson CI on non-tie n_nonzero),
  2x2 Newcombe-Wilson risk difference 95pct CI, Holm/BH adjustment, IQR and
  non-blocking leave-one-unit-out sensitivity, and output_contract reporting.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ standard library with sqlite3; optional NumPy and SciPy"
---

# 科研统计分析与结果解读引擎（v5.0.0）

先将工单拆解为可验证的统计问题，明确**独立观测单位**、主要结局、对照方向、研究设计（随机实验 vs 观察性/汇总快照）及可解释边界，将每条科学结论绑定到可复现的 `analysis_id` 与原始数据分母。

## 一、标准 3 步闭环（`init` → 填写规格 → `build` → `verify`）

保持 `/input` 与程序目录只读，独立设置工作与输出目录（预算 64 req / 900s）：
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"; CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"; OUT="${OUT:-/app/output}"
ENGINE="$SKILL_DIR/scripts/stats_engine.py"; SPEC="$WORK/stats-spec.json"
python3 -B "$ENGINE" init --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
cp "$WORK/stats-spec.starter.json" "$SPEC"
```
阅读 `$CASE`（确认 `case_id`、`output_contract.required_files`/`required_fields` 与 `status` 枚举）、`$WORK/corpus-digest.md`、`$WORK/data-profile.json` 和 `$WORK/inputs-inventory.csv`，确认表名、行数、缺失码、重复观测与单位。

## 二、前提检验决策树与统计规范

1. **双轨前提诊断、平移不变性与离散精确区间**：
   - **两组比较（`two_group_comparison`）**：先检正态性（Shapiro-Wilk）与方差齐性（Levene）→ 近似正态首选 **Welch $t$**，偏态/小样本首选精确 DP **Mann-Whitney $U$**；双轨同报，共享精确 Decimal 枢轴中心化（免疫 $10^{11}$–$4\times 10^{15}$ 常数平移）并附移位不变置换检验与 `sensitivity_iqr: true`。
   - **多组比较（`multi_group_comparison`）**：等方差正态用 `one_way_anova`，异方差用 `welch_anova`，非正态用 `kruskal_wallis`，附两两事后与 Holm 校正。
   - **配对前后测（`paired_t` / `paired_sign`）**：宽表 `x_col`/`y_col`（单位一致），长表 `pair_id`/`condition_col`/`before_level`/`after_level`；精确 Decimal 差分防相消，双报配对 $t$ 与**配对符号检验**（原始 $N$、非平局分母 `n_nonzero` 与精确 **Clopper-Pearson Beta 95% CI**）。
   - **二分类与列联表（`categorical_chi2` / `binary_comparison` / `proportion_test`）**：2×2 低期望或二分类比较自动 Fisher 精确检验，输出 **Newcombe-Wilson 风险差 95% CI** 与 OR（组别反转精确反号、双侧 $p$ 不变）。
   - **相关与回归（`correlation` / `ols_regression`）**：双报 Pearson $r$（Fisher $z$ CI）与 Spearman $\rho$（自助法 CI）；OLS 报系数、SE、HC3、VIF、Breusch-Pagan 与残差正态性。
2. **效应量 + 95% CI + 多重比较 + 非阻断留一敏感性**：
   - 每项推断必报效应量与 95% CI；有领域门槛填 `practical_threshold`；按 `family_id` 自动计算 **Holm (`p_value_holm`)** 与 **BH (`p_value_bh`)**。
   - 对 $n \le 200$ 自动执行**非阻断逐单元/整对留一敏感性审计（`leave_one_out_sensitivity`）**，标记方向反转、过零及阈值跨越（严格非阻断）。

## 三、最小可执行规格（`$SPEC`）

基于 starter 精修（切勿猜字段名）：
```json
{
  "case_id": "<exact case_id from case.json>",
  "study_design": "observational_dataset",
  "dataset_provenance_notes": "Source table scope, observation unit, and measurement window.",
  "cleaning_rules": [{"rule_id": "R1", "target": "data.csv", "policy": "Complete-case per analysis; retain all measured rows with IQR and LOO sensitivity."}],
  "analyses": [
    {"analysis_id": "D1", "analysis_type": "descriptive", "source_rel": "data.csv", "y_col": "value", "group_col": "group", "reported_n": 24, "units": {"value": "MPa"}},
    {"analysis_id": "G1", "analysis_type": "two_group_comparison", "source_rel": "data.csv", "group_col": "group", "group_a": "A", "group_b": "B", "y_col": "value", "primary_test": "welch_t", "family_id": "primary", "sensitivity_iqr": true, "reported_n": 24},
    {"analysis_id": "C1", "analysis_type": "correlation", "source_rel": "data.csv", "x_col": "dose", "y_col": "value", "primary_test": "spearman", "family_id": "primary", "reported_n": 24}
  ],
  "interpretations": [
    {"claim_id": "CL1", "analysis_id": "G1", "conclusion": "{computed_summary}", "assumptions_and_limits": "Observational association; report confounders, IQR and LOO sensitivity."}
  ],
  "exceptions": [], "contract_fields": {}, "file_map": {}
}
```
SQLite 补 `"table_name"`；特殊缺失码填 `"missing_tokens_by_column"`；二分类指定 `"group_a"`/`"group_b"`/`"event_level"`；第二副本逐行对账填 `"compare_snapshot"`。详见 [assets/stats-spec-template.json](assets/stats-spec-template.json) 与 [references/domain-rules.md](references/domain-rules.md)。

## 四、执行构建与独立终验（`build` + `verify`）

```bash
python3 -B "$ENGINE" build --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT" \
  --spec "$SPEC" --index "$WORK/material-index.json"
python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --with-domain --report "$WORK/delivery-review.json"
```

## 五、`output_contract` 合规与交付清点

- **契约精准对齐**：`result.json` 自动锁定 `case_id` 与 `status` 枚举；自定义 `required_fields` 写 `contract_fields`/`result_extra`；自定义 `required_files` 经 `file_map` 映射，确保无检查点残留。
- **软提示与硬故障分离**：因果/来源措辞提醒、局部不可估计次要分析及留一敏感性波动仅入 `warnings[]` 与敏感性报告，不误降 `partial`；仅零可用分析、输入错、缺必交件或显式 `compare_snapshot` 失配时标 `partial`。
- **交付核验**：核对 `validation.json`（`passed=true`）、`result.json`、`sample-accounting.csv`、`statistical-results.csv`、`statistical-assumptions-and-sensitivity.csv` 与 `statistical-report.md`。
