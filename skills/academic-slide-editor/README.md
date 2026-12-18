# 学术演示稿精准修订引擎（`academic-slide-editor` v5.0.0）

按审稿或组会修订意见对已有学术 PPTX 执行原位编辑，支持跨格式 run 改字、多段精简、表格单元格更新、原位等比换图、柱/条/折线图定点及整表工作簿同步、可选单点标签防重叠微调、末尾补页与套模板新建，同时守护未改页 XML 哈希与原始讲稿零漂移。

## 核心能力（v5.0.0）
- **类别图表定点编辑加固（`update_chart_point`）**：支持柱状图、水平条形图与折线图无歧义 `(series, category)` 查找（安全拦截重复分类），同步修改图表 XML `<c:numCache>` 与内嵌 `.xlsx` 单元格并完整保留数字格式，确保仅目标图表部件与其内嵌工作簿发生变化；若新值超出手动固定轴限，记录非阻断 `warnings[]`。
- **可选单点标签防重叠微调（`nudge_chart_label`）**：仅在显式请求时通过 OOXML `<c:dLbl>`（`<c:layout><c:manualLayout>` / `<c:dLblPos>`）微调单一数据标签，保持内嵌工作簿 SHA-256 与其余页零改动。
- **非阻断前后渲染 PDF 像素差分审计（`render_diff_audit`）**：配合 LibreOffice 与 PyMuPDF 同环境渲染前后稿并逐页计算 RGB 像素差，核查未改页 0 像素变化并检测被遮挡的隐形替换（如 `replace_image` 被上层形状覆盖导致目标框 0 像素变化），严格非阻断不降级 `status`。
- **零自毁交付与契约对齐**：无页面暂缓与冗余降级，健康修订统一输出 `status == "completed"`、`starting_deck_backup.pptx`、`slide-diff-report.md`、`before_after_diff.png`、`deck_contact_sheet.png` 与 `pdf_geometry_summary`。

## 依赖与本地验证
- [操作规范](SKILL.md) | [本地样例](examples/minimal-demo/README.md) | [完整规格示例](assets/deck-spec-template.json) | [字段细节](references/domain-rules.md) | [核验指南](REVIEWER_GUIDE.md)

需要 Python 3.9+、`python-pptx`、`Pillow`（可选 LibreOffice 与 PyMuPDF 用于真 PDF 渲染、像素差分与几何审计）。

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```
