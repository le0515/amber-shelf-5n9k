---
name: research-data-visualizer
description: >-
  Publication-grade research data visualization & provenance audit engine for CSV/TSV/JSON
  tables and read-only SQLite databases (Python 3.9+ with Matplotlib; optional Pillow/SciPy).
  Features measured glyph-extent title/subtitle/legend/tick layout with post-render zero-clipping
  ink & collision audit, explicit SD/SE/Student-t CI95 error bars (bar/point_summary/line) with
  graceful n=1 and zero-dispersion safety plus exact endpoint ledger, 2-18 col WCAG correlation
  heatmaps with pairwise valid-n ledger (insufficient_n vs constant_variable), real-zero vs
  empty-cell tracking, SQLite numeric group_order equivalence, editable SVG + PDF + 300-DPI PNG
  + composite + CVD audit, plot_repro.py, and contract-compliant result.json.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ stdlib core (incl. sqlite3) with Matplotlib (optional Pillow / SciPy)"
---

# 科研数据可视化与出版级图注引擎（Research Data Visualizer v5.0.0）

> **预算与节奏**：坚持 **2 步轻量闭环（`init` 画像 → 精修 `viz-spec.json` → `build` + `verify`）**，保持 `/input` 只读，stdout 每条命令 ≤ 40 行。详尽参数见 [references/domain-rules.md](./references/domain-rules.md)。

## 一、只读画像与表结构核对（`init`）
先并行读取 `/input/task.md` 与 `/input/case.json`（核实 `case_id`、`output_contract.required_files`/`required_fields` 与允许 `status` 枚举），再运行：
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"; CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"; OUT="${OUT:-/app/output}"

python3 -B "$SKILL_DIR/scripts/viz_engine.py" init \
  --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
cp "$WORK/viz-spec.starter.json" "$WORK/viz-spec.json"
```
精读 `$WORK/corpus-digest.md`（32 KB）与 `$WORK/data-profile.json`，核对 CSV/TSV/JSON 与 SQLite 表名（多表必写 `table_name`）、精确行数、缺失/重复行与分组水平。

## 二、编写声明式可视化规格（`$WORK/viz-spec.json`）
基于 starter 精修（参考 [assets/viz-spec-template.json](./assets/viz-spec-template.json)），最小骨架如下：
```json
{
  "case_id": "<exact case_id from case.json>",
  "status": "answered",
  "scope_boundary": "Visualizations plotted directly from local /input/ snapshots; no fabricated records.",
  "executive_summary": "Concise overview of plotted variables, effective n, error modes, and visual encodings.",
  "cleaning_rules": [{"rule_id": "CL1", "target": "data.csv", "action": "retain_exact_rows_no_imputation"}],
  "charts": [{
    "chart_id": "fig01", "basename": "fig01_group_summary",
    "source_rel": "data.csv", "table_name": "", "chart_type": "bar_with_error",
    "x_col": "group", "y_col": "signal", "group_col": "",
    "title": "Measured Signal by Experimental Group", "subtitle": "Mean with Student-t 95% CI",
    "x_label": "Group", "y_label": "Signal (V)", "units_note": "V",
    "reported_n": 24, "error_bar_definition": "ci95",
    "truncated_baseline": false, "colorblind_safe_palette": true,
    "selection_rationale": "Zero-baseline bar chart with Student-t 95% CI and exact error ledger.",
    "rejected_alternatives": "Pie chart rejected for quantitative group comparison.",
    "figure_caption": "Measured signal (V) across groups with Student-t 95% CI (n=24, Okabe-Ito)."
  }],
  "exceptions": [], "uncertainties": ["Plotted directly from supplied local snapshot."],
  "contract_fields": {}, "file_map": {}
}
```

### 六条出版级可视化与审计红线
1. **字形实测防裁切与零碰撞审计**：基于 Matplotlib 渲染器 / Pillow 字体度量（缺省时 CJK 感知启发式回退）实测主副标题、坐标轴标题、刻度与图例边界，自动换行并动态扩展边距；出图后执行边界非背景墨迹与碰撞审计（`layout_audit` 写入 `validation.json` 与 `data-provenance-audit.json`，保证 0 越界墨迹像素与 0 标签碰撞）。
2. **显式 SD / SE / t-CI95 误差线与 `n=1`/零离散安全**：`bar_with_error`、`point_summary`、`line` 均支持 `error_bar_definition`（及别名 `error_bar`）取 `sd`/`se`/`ci95`（精确双侧 Student-t 临界值）/`iqr`/`none`；单观测 `n=1` 优雅绘值且不画伪误差线并记显式说明，零离散组无 NaN 安全标记，全部端点（`mean`/`err_low`/`err_high`/`n`/`error_mode`/`note`）写入 `error_bar_ledger` 与 `figure_data_summary.csv`。
3. **多变量相关热图配对 `n` 台账**：`heatmap_corr`（2–18 列 WCAG 自动反色）输出精确 `pairwise_n_ledger`，清晰区分缺测配对（`n<3`, `reason="insufficient_n"`）与常量方差列（`r=null`, `reason="constant_variable"`），格内并列标注 `r` 与有效配对数 `n=`。
4. **实测零与空组合严格分离**：双因子柱图/点汇总图保留实测 `0` 计入有效 `n`，空组合写入 `detail_kind=empty_cell`（≤36 组合逐槽标 `NA`，>36 组合图注指向 `figure_data_summary.csv`）；支持 SQLite 数值型 `group_order`（`"1"`↔`"1.0"`）与 OLS/Kruskal-Wallis-Holm 统计注释。
5. **双通道无障碍与可复现资产**：Okabe-Ito 配色 + 差异标记/线型/填充纹，导出 300-DPI `.png` + 可编辑 `.svg`（`fonttype='none'`）+ 矢量 `.pdf`（`fonttype=42`）、`figure_composite.png`、四联 CVD 审计 `$WORK/accessibility_audit.png`、`plot_repro.py` 与 `verify_data_viz.py`。
6. **诚实隔离边界**：损坏文件登记 `exceptions[]`，绝不篡改旧基线或虚构审签批准。

## 三、渲染出图与独立终验（`build` + `verify`）
```bash
python3 -B "$SKILL_DIR/scripts/viz_engine.py" build \
  --spec "$WORK/viz-spec.json" --case "$CASE" --input "$INPUT" \
  --index "$WORK/material-index.json" --work "$WORK" --output "$OUT"

python3 -B "$OUT/verify_data_viz.py" --output-dir "$OUT" --input-dir "$INPUT" --report "$WORK/viz-verify.json"
```

## 四、`output_contract` 合规清单
- **精确契约对齐**：`result.json` 自动锁定 `$CASE` 的 `case_id` 与允许 `status` 枚举；额外 `required_fields` 写入 `contract_fields`（或 `result_extra`）；契约含 `figures/` 或 `accessibility_audit.json` 时自动镜像，自定义路径用 `file_map` 映射。
- **软告警不降级**：已成功出图且契约合规时，`validation.json` 显式写入 `"passed": true`，软 `WARN` 留在 `warnings[]` 绝不误将 `result.json["status"]` 降级为 `partial`。
