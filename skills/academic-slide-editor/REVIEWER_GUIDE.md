# 复核指南（v5.0.0）

按[样例命令](examples/minimal-demo/README.md)或单元测试构建合成稿，先打开修订后的 `.pptx`，再核对 `slide-diff-report.md`、`slide-diff-ledger.json` 与 `page-audit.json`。

1. 用 PowerPoint 或 LibreOffice 选中已修改的文本、表格单元格、原生图表数据点/微调标签与图片，确认对象保持原生可编辑、数字格式完整且未改页无损。
2. 对照 `/app/work/before_after_diff.png`、`/app/output/deck_contact_sheet.png` 与 `page-audit.json["render_diff_audit"]`，核查未改页 0 像素变化及是否存在被遮挡的隐形替换。
3. 检查 `slide-diff-ledger.json` 中的 `reopened_match`、`workbook_verified` 与 `workbook_unchanged`，以及 `page-audit.json` 中的 `template_parts_changed`、`untouched_xml` 与 `pdf_geometry_summary`。
4. 在输出目录运行 `python3 -B verify_pptx_deck.py . ../input`，验证成稿结构、交付文件摘要与原始输入不可变性。

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```
