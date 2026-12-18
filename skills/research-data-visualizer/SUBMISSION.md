# 提交说明 — 科研数据可视化与出版级图注引擎（Research Data Visualizer v5.0.0）

## 1. 任务目标

直接基于本地 `/input/` CSV/TSV/JSON 与只读 SQLite 数据表，生成可回溯至真实源行、配色色盲与灰度双通道无障碍、字形实测防裁切与零碰撞、误差线端点与相关配对 `n` 全量可核验的出版级科研图包（`.svg` + `.pdf` + 300-DPI `.png` + `figure_composite.png`）。

## 2. 轻量高分内核与 v5.0.0 核心升级

延续轻量稳定内核（`scripts/viz_engine.py` + `scripts/core_guardrails.py`），完整保留 18 列 WCAG 反色热图、双因子分组柱/箱/小提琴图、实测零与空组合分离、OLS 与 Kruskal-Wallis/Holm 显著性括号、四联灰度/CVD 审计、多图拼版与 SQLite 数值型 `group_order` 等价匹配，并精准融合三项深度升级：

1. **字形实测排版与出图后边界/碰撞审计**：通过 Matplotlib 渲染器 / Pillow 字体度量（及 CJK 感知启发式回退）实测主副标题、坐标轴标签、刻度与图例边界，自动换行并动态扩展画布与边距；出图后审计导出 PNG 边缘非背景墨迹像素、SVG 合法性与文本碰撞，输出 `layout_audit` 至 `data-provenance-audit.json`、`result.json` 与 `validation.json`（0 越界墨迹、0 碰撞）。
2. **显式 SD / SE / Student-t CI95 误差线与 `n=1`/零离散安全**：在 `bar_with_error`、`point_summary` 与 `line` 中统一支持 `sd`/`se`/`ci95`（精确 Student-t 临界值）/`iqr`/`none`（兼容 `error_bar_definition` 与 `error_bar` 别名）；单观测 `n=1` 安全绘值且不画伪误差线并记明确说明，零离散组无 NaN 优雅标记，全量端点（`mean`/`err_low`/`err_high`/`n`/`error_mode`/`note`）写入 `error_bar_ledger` 与 `figure_data_summary.csv`。
3. **多变量相关热图配对有效 `n` 台账**：相关热图精确记录每对变量有效 `n`，清晰区分缺测样本不足（`n<3`, `reason="insufficient_n"`）与常量方差列（`r=null`, `reason="constant_variable"`），在图面单元格、图注及 `pairwise_n_ledger` 中并列透明披露。
4. **契约强韧性与非自毁软告警**：`validation.json` 显式记录 `"passed"`，软 `WARN` 不降级有效交付的 `status`，支持 `file_map`、`contract_fields`/`result_extra`、`figures/` 镜像与 `accessibility_audit.json` 别名。
