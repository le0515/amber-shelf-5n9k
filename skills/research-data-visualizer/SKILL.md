---
name: research-data-visualizer
description: >-
  Plot scientific data from CSV/TSV, JSON and read-only SQLite. Export editable SVG, PDF and PNG
  with group sizes, uncertainty, captions, accessibility checks and reproducible plotting code.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ stdlib core (incl. sqlite3) with Matplotlib (optional Pillow / SciPy)"
---

# 科研数据可视化与图注

只读 `/input`。单案例预算为 64 次请求、900 秒，每条命令的摘要限 40 行。详见[绘图规则](./references/domain-rules.md)。

## 一、核对输入

读 `/input/task.md` 和 `case.json`，确认 `case_id`、必交文件、字段及状态枚举。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"
CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"
OUT="${OUT:-/app/output}"

python3 -B "$SKILL_DIR/scripts/viz_engine.py" init \
  --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
[ -e "$WORK/viz-spec.json" ] || cp "$WORK/viz-spec.starter.json" "$WORK/viz-spec.json"
```

核对 `$WORK/corpus-digest.md` 与 `data-profile.json` 的表名、行数、缺失、重复、范围和分组。SQLite 多表输入须写 `table_name`。

## 二、编写最小可执行规格（`$WORK/viz-spec.json`）

基于 starter 精修（参考 [assets/viz-spec-template.json](./assets/viz-spec-template.json)），字段骨架如下：

```json
{
  "case_id": "<exact case_id from case.json>",
  "status": "answered",
  "scope_boundary": "Visualizations plotted directly from local /input/ snapshots; no fabricated records.",
  "executive_summary": "Concise overview of plotted variables, effective n, and visual encodings.",
  "cleaning_rules": [{"rule_id": "CL1", "target": "data.csv", "action": "retain_exact_rows_no_imputation"}],
  "charts": [
    {
      "chart_id": "fig01", "basename": "fig01_scatter_ols",
      "source_rel": "data.csv", "table_name": "", "chart_type": "scatter",
      "x_col": "dose", "y_col": "signal", "group_col": "group",
      "title": "Signal vs. Dose by Group", "x_label": "Dose (mg/L)", "y_label": "Signal (V)",
      "units_note": "mg/L and V", "reported_n": 24, "show_trendline": true,
      "error_bar_definition": "none", "truncated_baseline": false, "colorblind_safe_palette": true,
      "selection_rationale": "Scatter with OLS + 95% CI band shows subgroup slope and dispersion.",
      "rejected_alternatives": "Pie/bar chart rejected for continuous bivariate measurements.",
      "figure_caption": "Measured signal (V) versus dose (mg/L) across groups (n=24, Okabe-Ito palette)."
    }
  ],
  "exceptions": [],
  "uncertainties": ["Plotted directly from supplied local snapshot."],
  "contract_fields": {},
  "file_map": {}
}
```

### 绘图与复核
1. 按问题选图。`scatter` 可加 OLS 和 95% CI。`bar_with_error` 从 0 起并注明误差定义。`box`、`violin` 可显示原始点和 Kruskal-Wallis/Holm 对照。`line` 支持日期轴、缺失断线和重复测量汇总。另有 `histogram` 与 2–18 列 `heatmap_corr`。
2. 按列声明 `missing_tokens_by_column`，如 `{"signal":[-999]}`。保留数值和类别 0。双因子空组合记为 `empty_cell`，超过 36 个组合时从 `figure_data_summary.csv` 核对空位。用 `group_order` 明确顺序。
3. 颜色配合标记、线型或纹理。检查 `figure_composite.png` 和 `$WORK/accessibility_audit.png` 的裁切、遮挡、灰度与色觉可辨性。
4. 在 `figure-captions.md` 核对单位、有效 n 和分组拟合。对照 `viz-summary-stats.csv`，检查 300 DPI PNG、可编辑 SVG、矢量 PDF 和 `plot_repro.py`。
5. 损坏输入记入 `exceptions[]`。仅使用实际观测和已完成的核验。

## 三、渲染出图与独立终验（`build` + `verify`）

```bash
python3 -B "$SKILL_DIR/scripts/viz_engine.py" build \
  --spec "$WORK/viz-spec.json" --case "$CASE" --input "$INPUT" \
  --index "$WORK/material-index.json" --work "$WORK" --output "$OUT"

python3 -B "$OUT/verify_data_viz.py" --output-dir "$OUT" --input-dir "$INPUT" --report "$WORK/viz-verify.json"
```

## 四、交付检查
- 核对 `result.json` 的编号和状态，附加字段写 `contract_fields` 或 `result_extra`。
- 检查 `figures/` 等必交路径。自定义别名用 `file_map`，例如 `{"fig_main.png":"fig01_scatter_ols.png"}`。
- 查 `validation.json` 的 `passed`。逐项处理 `[FIX]`，修正规格后重跑。保留不影响有效交付的警告。
