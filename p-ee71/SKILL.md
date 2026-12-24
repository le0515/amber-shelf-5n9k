---
name: slide-template-adapter
description: Native academic PPTX template migration and template-based deck builder with strict output_contract["layouts"] binding, cover/picture-aware layout selection, hybrid placeholder inheritance (zero ghost placeholders), empty-footer preservation, zero-autofit OOXML stripping, non-invasive 2D edge-band probing, card/group/table/theme-aware WCAG contrast adaptation, 4:3/16:9 narrow-canvas scaling, internal slide hyperlink rebinding, single-pass auto-reverting font micro-refit, automatic PDF figure cropping (figure_id), numeric provenance map (content_map.json), and strict allowed_files / open output_contract routing.
license: MIT
metadata:
  version: "10.1.1"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 学术演示稿模板适配引擎（Slide Template Adapter v10.1.1）

> **首要动作**：始终直接调用挂载脚本 `scripts/ppt_engine.py`（通过 `weekly_cli` 或 `python3 -B`），**不要手写 `python-pptx` 脚本搬运对象**。引擎高内聚为 3 模块（`ooxml_core.py`/`adapter_ops.py`/`ppt_engine.py`），自动识别 `template.pptx` 与 `source.pptx`、严格绑定 `output_contract["layouts"]`、保持空页脚留空、剥离 `<a:normAutofit>`、自动跳过非 PDF 白名单场景的慢速渲染，并隔离审计产物。

## 两步极速闭环（立即执行）

```bash
# 第 1 步：自动盘点并执行全册原生模板迁移（Mode A1 可直接省略 --spec/--index 一步成稿）
python3 -B /skills/weekly-skill/scripts/ppt_engine.py build \
  --case /input/case.json --input /input --work /app/work --output /app/output

# 第 2 步：独立核验（自动联查 /app/output 与 /app/work/audit_artifacts）
python3 -B /skills/weekly-skill/scripts/ppt_engine.py verify --output /app/output --work /app/work --input /input
```

- 当第 1 步输出 `BUILD PASS` 且第 2 步输出 `VERIFY PASS` 时**立即结束并简短回复**，无需手工修改或重复重跑 PPTX。
- 若需自定义槽位映射（Mode A2）或无原稿基于论文/CSV 套模板新建（Mode B），先运行 `init`，编辑 `/app/work/deck-spec.json` 后加 `--spec /app/work/deck-spec.json` 执行 `build`：
  ```bash
  python3 -B /skills/weekly-skill/scripts/ppt_engine.py init --case /input/case.json --input /input --work /app/work --output /app/output
  ```

## 核心原则与双模式速查
1. **字节级母版锁定 + 严格遵守 `output_contract["layouts"]`**：核验 `template_xml_changed == []`；严格套用 `case.json["output_contract"]["layouts"]` 指定版式索引（如 `[6, 6]`、`[5, 1, 5, 5, 6]`）；混合占位符继承清幽灵框；**空页脚占位符默认留空**（仅显式 `show_source_footer: true` 或 `source_footer` 才写入）；自动剥离 `<a:normAutofit>`/`<a:spAutoFit>`。
2. **WCAG 对比度自适应 + 2D 页眉避让 + 单次防回退微调**：覆盖文本框/卡片/组合/背景图/母版 `txStyles`/透明表格单元格（仅 WCAG `< 3.0` 翻色）；保留原生图表与 `.xlsx`（负值柱安全）、合并表、裁切图、`.svg`、旋转 PDF 裁图、内部超链接与讲稿。
3. **严格 `allowed_files` 双模路由**：白名单非空时 `/app/output` 仅写允许文件，审计/版本链自动隔离至 `/app/work/audit_artifacts/`；开放契约完整落盘并启用 LibreOffice+PyMuPDF 实测页眉探测与单次微调。

- **Mode A1（有原稿自动迁移，默认）**：`{"mode": "from_template", "template_rel": "template.pptx", "starting_deck_rel": "source.pptx", "slides": []}`。
- **Mode A2（有原稿显式槽位/等比）**：指定 `source_slide`、`layout_index`/`layout_name`、`slots`、`source_anchors[]` 或 `"placement": "uniform"`。
- **Mode B（无原稿套模板新建）**：省略 `starting_deck_rel`，逐页提供 `slide_number`、`title`、`bullets`、`figure_id`/`table`/`chart`/`image_rel`、`speaker_notes`、`source_anchors[]`（封面禁印 `case_id` 或 `/input/` 路径；详表见 [references/domain-rules.md](./references/domain-rules.md)）。

## 开放契约交付、审计指标与降级边界
- **开放 `/app/output/` 产物**：`presentation.pptx`（匹配契约文件名）、`template_integrity.json`、`template-adaptation-audit.json`、`template-adaptation-report.md`、`content_map.json`、`evidence-map.md/.csv`、`versions/v0_start.pptx..vK.pptx`、`change_log.md`、`reproduce.sh`、`page-audit.json` 与 `result.json`。
- **严格 `allowed_files` 产物**：`/app/output/` 仅留白名单文件，审计与版本链自动存放于 `/app/work/audit_artifacts/`；无 `.pdf`/`.png` 要求时自动跳过慢速 LibreOffice 渲染，毫秒级完成 OOXML 校验。
- **关键审计指标**：`template_integrity.json` 中 `autofit_free == true`、`template_parts_byte_identical == true`、`all_slides_have_layout_rel == true`、`picture_aspect_ratio_issues == []`。
- **高保真对象支持**：完整保留 4:3/16:9/3:2 比例缩放、合并单元格表格、负值柱安全原生图表与 `.xlsx`、裁切图、`.svg` 光栅化、旋转 PDF 裁图、组合图形与跨页内部超链接。
- **缺省依赖降级**：缺少 LibreOffice/PyMuPDF 时平滑回退 XML 页眉页脚边界探测，不阻断模板适配与新建。
- **核验即收口**：`build` 返回 `BUILD PASS` 且 `verify` 返回 `VERIFY PASS` 后直接简短汇报，禁止手工改写或重复重跑 PPTX。
- **页脚留空保护**：仅在显式指定 `show_source_footer: true` 或 `source_footer` 时填充页脚占位符，否则严格保持空页脚留空。
- **零漂移回退**：单次有界微调仅在严格降低溢出时接受，否则逐字节回退至微调前版本。
- **双模式切换**：有 `source.pptx` / `starting.pptx` 时默认 Mode A1 全册自动迁入；无原稿时切 Mode B 并引用 `init` 自动生成的 `figure_id`。
- **只读输入边界**：严禁修改 `/input/` 下任何模板或原稿文件，全部草稿与中间产物均置于 `/app/work/`。

## 异常与快速排障
- 若目标模板存在多套母版，可在 `deck-spec.json` 指定 `master_index` 与 `layout_index` / `layout_name`。
- 若源稿含深色卡片或透明表格，WCAG 对比度检查会自动逐单元格判定真实底色，避免误翻色。
- 若启用严格白名单且需额外核对审计指标，可直接读取 `/app/work/audit_artifacts/template_integrity.json`。
- 完整字段字典与样例见 [references/domain-rules.md](./references/domain-rules.md) 与 [assets/deck-spec-template.json](./assets/deck-spec-template.json)。
