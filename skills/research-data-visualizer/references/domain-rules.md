# 科研数据可视化领域规范与高级选项（v5.0.0）

## 1. 图表类型与统计编码细则
- **`bar_with_error` / `point_summary`**：支持单因子与双因子分组；`error_bar_definition`（支持 `error_bar` / `error_mode` 别名）取 `sd` / `se` / `ci95`（精确双侧 Student-t 临界值，无 SciPy 时采用标准库精确表与 Cornish-Fisher 近似）/ `iqr` / `none`。`bar_with_error` 强制 `y=0` 基线（`truncated_baseline: false`）；单观测 `n=1` 组优雅绘值且不画伪误差线并记录显式说明（`state="one_observation"`），零离散组安全标记（`state="zero_dispersion"`, 无 NaN）；所有误差线端点（`mean`, `err_low`, `err_high`, `n`, `error_mode`, `state`, `note`）同步写入 `error_bar_ledger` 与 `figure_data_summary.csv`（`detail_kind=error_bar`）。双因子分组保留实测 `0` 计入有效 `n`，空组合写入 `detail_kind=empty_cell`（≤ 36 组合逐槽标 `NA`，> 36 组合省略槽标并在图注引导查阅明细表）。
- **`box` / `violin`**：支持 `group_order`（含 SQLite `"1"` ↔ `"1.0"` 数值规范等价）、`show_points: true` 与不交叉 Kruskal-Wallis + Holm 显著性括号；分类标签经 8 档字形实测防重叠排版。
- **`line`**：支持数值、ISO 日期与有序分类 x 轴及 `log_x`/`log_y`；重复 `x` 需显式声明 `replicates: "mean"` 或 `"median"`，支持 `sd`/`se`/`ci95`/`iqr` 阴影误差带（或 `error_style: "bars"` 误差棒及单点复测自动误差棒），缺失 `y` 保持断线，单观测点 `n=1` 不画伪误差带并登记 `error_bar_ledger`。
- **`scatter`**：支持 `group_col` 差异颜色/标记、`log_x`/`log_y` 及 `show_trendline: true`（分组 OLS + 95% CI 阴影带 + 智能避让角注 `r/ρ/R²/p`）。
- **`heatmap_corr`**：2–18 列相关热图，`cividis` 色盲友好配色与 WCAG 自动反色文字，逐格标注 `r`（或 `NA(n<3)` / `const`）与有效配对数 `n=`；导出完整 `pairwise_n_ledger`，清晰区分 `reason="insufficient_n"`（`n<3`）与 `reason="constant_variable"`（`r=null`），全部上三角配对写入 `figure_data_summary.csv`。
- **`histogram`**：单变量分布直方图，附均值/SD/中位数标注。

## 2. 字形实测排版、边界审计与契约核验
- 支持可选 `subtitle` 字段；基于 Matplotlib 渲染器 / Pillow 字体度量（缺省时 CJK 感知启发式回退）实测主副标题、图例、坐标轴标签与刻度字形边界，自动换行并动态扩展画布与边距。
- 所有 `.svg`（`svg.fonttype='none'`）、`.pdf`（`pdf.fonttype=42`）与 300-DPI `.png` 均以 `bbox_inches="tight", pad_inches=0.14` 导出；出图后自动执行边界非背景墨迹像素、SVG XML 合法性与文本碰撞审计，结果写入 `layout_audit`（`data-provenance-audit.json`、`result.json`、`validation.json` 与 `figure_data_summary.csv`）。
- 自动生成 `figure_composite.png`、`accessibility-audit.json` 与四联灰度/CVD 审计预览 `$WORK/accessibility_audit.png`；支持 `file_map`、`contract_fields`/`result_extra`、`figures/` 镜像与 `accessibility_audit.json` 别名；软告警保留在 `warnings[]` 不降级 `result.json["status"]`。
- 复跑与独立核验：`python3 -B /app/output/verify_data_viz.py --output-dir /app/output --input-dir /input` 与 `python3 -B /app/output/plot_repro.py /input /app/work/recheck`。
