# 学术演示稿精准修订引擎（`academic-slide-editor` v5.0.0）

## 好任务
研究者在组会、答辩或投稿返修前常收到局部修订意见，需要精准更新指定页的结论措辞、表格单元格、实验原图、原生图表单个数据点或重叠数据标签，并确保修订后演示稿完全可编辑、数字格式与样式无损、未改页面与原有讲稿零漂移、原稿有完整备份可追溯。

## 好作品
本 Skill 采用 `init → build + verify` 闭环（入口 [SKILL.md](SKILL.md)，操作细节见 [references/domain-rules.md](references/domain-rules.md)），v5.0.0 在精准原位编辑与二次回读基础上完成四项关键升级：
1. **原生类别图表定点编辑加固（`update_chart_point`）**：支持柱状图、水平条形图与折线图无歧义查找（安全拦截重复分类与歧义系列），同步修改图表 XML `<c:numCache>` 与内嵌 `.xlsx` 单元格并保留原 `<c:formatCode>` 与工作簿单元格样式，保证其余未改包部件零漂移；若更新值超出固定轴限，发出清晰非阻断 `warnings[]`。
2. **可选单点数据标签避让微调（`nudge_chart_label`）**：纯 opt-in 操作，针对单点写入标准 OOXML `<c:dLbl>`（`<c:layout><c:manualLayout>` 与/或 `<c:dLblPos>`），不改动内嵌工作簿与任何其他页面。
3. **非阻断前后渲染 PDF 像素差分审计（`render_diff_audit`）**：配合 LibreOffice 与 PyMuPDF 在同环境下对比修订前后 PDF 的逐页 RGB 像素，确认未改页 0 像素变化，并自动检出被遮挡的隐形替换（如 `replace_image` 在 XML 成功却在目标框内产生 0 像素变化），结果写入 `page-audit.json["render_diff_audit"]` 与 `warnings[]`，绝不阻断或降级健康成稿。
4. **全量对象保真与零自毁交付**：完整支持跨格式 run 改字、多段精简、`replace_cell`、`replace_image`、整表 `chart` 同步、`append` 与 `from_template`；绝不因软性审阅提示丢弃修订或将有效成稿标为 `partial`。

## 好效果
- **全量回归与消融验证**：离线单元测试覆盖柱/条/折线图定点双同步、重复分类拦截、超固定轴限非阻断警告、单点标签微调与工作簿零改动、未改页 0 像素与遮挡换图检测、跨格式 run 改字、未改页 XML 零漂移及严格模式消融探针，100% 通过。
- **真实 LibreOffice + PyMuPDF 端到端实测**：在临时靶场完成含原生图表定点编辑、标签微调、未改页 0 像素核验与遮挡检测的真实渲染全流程，`result.json["status"] == "completed"` 且 `preflight_skill.py` 零错误零警告通过。
