# 学术演示稿精准修订引擎（`academic-slide-editor` v4.1.1）

## 好任务
研究者在组会、答辩或投稿返修前常收到局部修订意见，需要精准更新指定页的结论措辞、表格单元格、实验原图与原生图表数据，并确保修订后演示稿完全可编辑、未改页面与原有讲稿零漂移、原稿有完整备份可追溯。

## 好作品
本 Skill 采用 `init → build + verify` 闭环（入口 [SKILL.md](SKILL.md)，操作细节见 [references/domain-rules.md](references/domain-rules.md)），v4.1.0 在高精度本地对象编辑引擎基础上完成关键工程化升级：
1. **高保真原位编辑与二次回读**：支持跨格式 run 文本替换（保护手动换行与动态页码域）、`replace_paragraphs`、`replace_cell`（含合并单元格保护）、`replace_image`（原图框内等比居中）、原生 `chart` 缓存与内嵌 Excel 工作簿同步，以及 `action: "append"` 和 `mode: "from_template"`；自动输出 `starting_deck_backup.pptx`、`slide-diff-ledger.json` 与 `slide-diff-report.md`，保存后二次打开校验未改页 XML 哈希、`reopened_match` 与 `workbook_verified`。
2. **彻底消除误阻断与修订回退**：清晰区分真实结构性错误（缺源文件、非法 `shape_id`、PPTX 损坏、母版/未改页漂移、契约必需文件缺失）与软性审阅提示（缺失 `source_anchors`、未逐字匹配引文、缺本地预览等）；绝不因锚点告警丢弃或暂缓用户请求的页面编辑，健康交付统一输出 `status == "completed"` 与简洁客观的修订摘要。
3. **PyMuPDF 渲染后 PDF 几何审计与前后视觉对照**：自动调用 LibreOffice 与 PyMuPDF 生成 `before_after_diff.png` 与 `deck_contact_sheet.png`，并对渲染 PDF 每页执行文本-文本重叠、文本-前景图重叠、页边界裁切与拥挤度实测（输出至 `page-audit.json`），无渲染器时优雅降级不报错。
4. **完整 `output_contract` 自动适配**：自动解析 `case.json`、`output_contract` 与 `task.md` 要求的输出 `.pptx`/`.pdf` 命名及结果字段。

## 好效果
- **全量回归与消融验证**：离线单元测试覆盖富文本跨 run 改字、表格单元格与原生图表工作簿同步、原位换图、无锚点修订忠实落盘、未改页 XML 零漂移、`from_template` 新建、PyMuPDF 真实 PDF 几何审计及严格模式消融探针，100% 通过。
- **真实 LibreOffice + PyMuPDF 端到端实测**：在临时靶场完成全流程实测，生成真 PDF、逐页 PNG、`before_after_diff.png`、`deck_contact_sheet.png` 与 `page-audit.json["pdf_geometry_summary"]`，`result.json["status"] == "completed"` 且 `preflight_skill.py` 零错误零警告通过。
