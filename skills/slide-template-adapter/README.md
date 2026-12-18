# 学术演示稿模板适配引擎（`slide-template-adapter` v4.1.1）

将已有学术 PPTX 完整迁移到目标会议/机构母版与版式，或基于论文与定量数据直接套用目标模板新建演示稿。完整保留目标母版/主题 XML、原生图表及内嵌 Excel 工作簿、合并单元格表格、图片裁切、组合图形、超链接与演讲者备注。

## 核心能力（v4.1.0）
- **窄画布自动收进与横幅避让**：支持 4:3 ↔ 16:9 及窄幅/竖版模板，仅在新建页局部将越界占位框成组收进画布并为上/下沿固定文字横幅预留实测空间，图片零出界、母版 XML 零篡改。
- **双模式流畅交付**：支持模式 A（`starting_deck_rel` + `template_rel`，支持 `slides: []` 零配置全册迁移、显式 `slots`/`box` 映射与 `adapt_existing` 整页等比缩放）与模式 B（仅 `template_rel`，基于论文/CSV/原图直接套模板新建）。
- **非阻断健康交付**：清晰区分结构性错误与软告警，健康迁移与新建统一输出 `result.json["status"] == "completed"` 与简洁摘要，绝不因软性提示回退页面或误标 `partial`。
- **PyMuPDF 渲染后 PDF 几何审计与视觉对比**：配合 LibreOffice 与 PyMuPDF 生成 `before_after_diff.png`、`deck_contact_sheet.png`，并在 `page-audit.json` 与 `template-adaptation-audit.json` 输出逐页 `pdf_geometry` 与 `pdf_geometry_summary`。

## 依赖与本地验证
- [操作规范](SKILL.md)
- [本地样例与复现](examples/minimal-demo/README.md)
- [完整规格示例](assets/deck-spec-template.json)
- [字段与操作细节](references/domain-rules.md)
- [核验指南](REVIEWER_GUIDE.md)

需要 Python 3.9+、`python-pptx`、`Pillow`（可选 LibreOffice 与 PyMuPDF 用于真 PDF 渲染、前后对照图、文本回读与几何审计）。

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

## 4.1.1

在空白版式自动布局时给模板横幅预留空间，手工指定的坐标保持不变。
