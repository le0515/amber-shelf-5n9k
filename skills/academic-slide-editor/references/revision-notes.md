# 本地修订引擎演进记录（v5.0.0）

## 5.0.0
- 新增原生类别图表定点编辑（`update_chart_point` / `edit_chart_point`），支持柱状图、水平条形图与折线图的无歧义 `(series, category)` 查找与重复分类安全拦截，同步修改图表 XML `<c:numCache>` 与内嵌 `.xlsx` 单元格并完整保留数字格式与未改包部件；超出手动固定轴限时发出非阻断 `warnings[]`。
- 新增可选单点标签防重叠微调（`nudge_chart_label` / `reposition_label`，纯 opt-in），对目标单点写入标准 OOXML `<c:dLbl>`（`<c:layout><c:manualLayout>` 与/或 `<c:dLblPos>`），确保内嵌工作簿与其余页零改动。
- 新增非阻断前后渲染 PDF RGB 像素差分审计（`render_diff_audit`），核查未改页 0 像素变化并检测被遮挡的隐形替换（如 `replace_image` 在目标框内产生 0 可见像素变化），结果记入 `page-audit.json` 与 `warnings[]` 绝不阻断交付。
- 精简 `SKILL.md` 至 80–90 行高信噪比结构，完整保留非阻断健康交付（`status == "completed"`）、二次回读验真与 PyMuPDF PDF 几何审计。

## 4.x / 3.x 基线能力（完整保留）
- 跨格式 run 改字保护手动换行与动态页码域、`replace_paragraphs`、`replace_cell`、`replace_image`、整表原生图表缓存与内嵌工作簿回读验真、未改页 XML 哈希守护、`starting_deck_backup.pptx` 自动备份及 PyMuPDF 渲染后 PDF 几何审计。
