# 科研数据可视化领域规范与高级选项（v4.1.1）

## 1. 图表类型与统计编码细则
- **`bar_with_error`**：支持单因子与双因子分组柱形图；`error_bar_definition` 取 `sd` / `se` / `ci95`（精确双侧 t 临界值，无 SciPy 时使用标准库精确表与 Cornish-Fisher 近似）/ `iqr` / `none`；强制 `y=0` 基准线（`truncated_baseline: false`），任一组 `n=1` 禁止估计误差区间；设 `show_points: true` 叠加观测点。双因子柱形图严格区分实测 `0` 与空组合：空组合写入 `figure_data_summary.csv`（`detail_kind=empty_cell`，标明 `unobserved` 或 `no_valid_value`），≤ 36 组合逐槽标 `NA`，> 36 组合省略槽标并在图注引导查阅 `figure_data_summary.csv`。
- **`box` / `violin`**：支持 `group_order`（含 SQLite `"1"` ↔ `"1.0"` 数值规范等价）、`show_points: true` 与自动不交叉 Kruskal-Wallis + Holm 显著性括号；分类标签按真实字形尝试 8 档排版（不旋转 → 词换行 → 30°/55°/90° + 密集回退）确保零重叠。
- **`line`**：支持数值、ISO 日期与有序分类 x 轴及 `log_x`/`log_y`；重复 `x` 需显式声明 `replicates: "mean"` 或 `"median"`（支持 `ci95`/`sd`/`se`/`iqr` 阴影误差带）；缺失 `y` 保持断线与断带。
- **`scatter`**：支持 `group_col` 差异颜色/标记、`log_x`/`log_y` 及 `show_trendline: true`（分组 OLS + 95% CI 阴影带 + 避让角注 `r/ρ/R²/p`）。
- **`heatmap_corr`**：2–18 列相关热图，`cividis` 色盲友好配色与 WCAG 自动反色文字，逐格标注 `r` 与有效配对数 `n=`，全部配对写入 `figure_data_summary.csv`。
- **`histogram`**：单变量分布直方图，附均值/SD/中位数标注。

## 2. 导出排版、契约映射与复跑核验
- 所有 `.svg`（`svg.fonttype='none'`）、`.pdf`（`pdf.fonttype=42`）与 300-DPI `.png` 均以 `bbox_inches="tight"` 防裁切导出；自动生成 `figure_composite.png`、`accessibility-audit.json` 与四联灰度/CVD 审计预览 `$WORK/accessibility_audit.png`。
- 支持 `file_map`、`contract_fields`/`result_extra`、`figures/` 镜像与 `accessibility_audit.json` 别名；软告警保留在 `warnings[]` 不降级 `result.json["status"]`，`validation.json["passed"]` 显式反映出图与契约状态。
- 复跑与独立核验：`python3 -B /app/output/verify_data_viz.py --output-dir /app/output --input-dir /input` 与 `python3 -B /app/output/plot_repro.py /input /app/work/recheck`。
