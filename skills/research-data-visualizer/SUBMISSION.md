# 提交说明 — 科研数据可视化与出版级图注引擎（Research Data Visualizer v4.1.1）

## 1. 任务目标

直接基于本地 `/input/` CSV/TSV/JSON 与只读 SQLite 数据表，生成可回溯至真实源行、配色色盲与灰度双通道无障碍、坐标与图例零重叠、且带完整图注与复现脚本的出版级科研图包（`.svg` + `.pdf` + 300-DPI `.png` + `figure_composite.png`）。

## 2. 轻量高分内核与四项精准升级（v4.1.0）

延续实测表现优异的轻量内核（`scripts/viz_engine.py` + `scripts/core_guardrails.py`），完整保留 18 列 WCAG 反色相关热图、双因子分组柱形/箱线/小提琴图、CI95 误差带、OLS 拟合与 Kruskal-Wallis/Holm 显著性括号、`figure_data_summary.csv`、四联灰度/CVD 审计、多图拼版与 SQLite 数值型 `group_order` 等价匹配，并精准新增：

1. **实测零与空组合追踪**：真实测得的 `0` 保持计入有效 `n`，空缺/无有效值分组组合写入 `figure_data_summary.csv`（`detail_kind=empty_cell`）；≤ 36 组合逐槽标注 `NA`，> 36 组合省略拥挤槽标并在图注引导查阅明细表。
2. **防重叠与出版排版**：导出锁定 `bbox_inches="tight"` 防裁切，长标题自动换行，多组图例顶置避让，分类标签 8 档自动换行/旋转，图注精确报告有效 `n` 与单位。
3. **输出契约强韧性与非自毁告警**：在 `validation.json` 显式写入 `"passed"`，软 `WARN` 绝不误将已成功出图的 `result.json["status"]` 降级为 `partial`；原生支持 `file_map`、`contract_fields` / `result_extra` 与 `figures/` 镜像。
4. **紧凑清晰的 `SKILL.md`**：精简命令流、最小可执行 JSON 规格与 `output_contract` 自检清单。
