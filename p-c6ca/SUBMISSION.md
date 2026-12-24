# 学术演示稿精准修订引擎（`academic-slide-editor` v10.1.0）

## 好任务
科研人员在组会汇报、答辩与审稿返修前，高频面对“修改已有 PPTX 局部数字/结论/表格/实验图/原生图表与增删重排页面”以及“基于固定模板与论文材料生成可追溯演示稿”两类任务。本 Skill 面向“可编辑、可追溯、未改页零漂移、可逐版回退与复现”的科研演示稿精准修订与模板成稿场景。

## 好作品
本 Skill 采用 `init → deck-spec.json (或扁平 revision.json) → build + verify` 确定性三步闭环（入口 [SKILL.md](SKILL.md)，完整规则与字段字典见 [references/domain-rules.md](references/domain-rules.md)），高内聚为 3 个核心模块：`scripts/ooxml_core.py`、`scripts/deck_ops.py` 与 `scripts/ppt_engine.py`：
1. **高保真原位编辑、增删重排与二次回读验真**：跨 run 替换保样式/超链接/动态域、`replace_paragraphs`、`replace_cell`（合并格保护）、`replace_image`（等比居中/重置裁切/`.svg`）、`chart` 与 `update_chart_point`（双向同步 `.xlsx`，递归兼容 `<p:grpSp>` 分组内图表）、安全处理缺失 `notesSlide`、`action: "delete"` 删页与 `slide_order` 重排，未改页 XML SHA-256 100% 零漂移校验。
2. **自动论文切图、科学数值溯源与 OOXML 独立审计**：220-DPI 自动去图注 PDF 切图（`figure_id`）、`content_map.json` 逐页数值溯源、`template_integrity.json` 与 `<a:normAutofit>` 剥离。
3. **版本链、复现与严格 `allowed_files` 双模路由**：自动归档 `starting_deck_backup.pptx`、`versions/v0..vK.pptx`、`change_log.md` 与 `reproduce.sh`；严格白名单模式下仅将允许文件写入输出目录，其余审计文件自动隔离至 `/app/work/audit_artifacts/`。

## 好效果
- **离线单元与回归验证**：在本目录执行 `python -B -m unittest discover -s tests -v`（覆盖原位 run/段落扩写、删页重排、缺失 `notesSlide` 安全写入、分组图表与 `.xlsx` 双同步、严格 `allowed_files` 路由、扁平 `revision.json` 兼容、自动切图、数值溯源与 `template_integrity.json`）。
- **适用边界**：仅修改简单单绘图区分类图表（组合图/散点图需人工审阅）；缺少 LibreOffice/PyMuPDF 时 PDF 渲染、自动切图与几何审计自动平滑降级并记录告警。
