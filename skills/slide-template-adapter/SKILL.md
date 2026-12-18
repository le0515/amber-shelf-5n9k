---
name: slide-template-adapter
description: Native academic PPTX template migration and template-based deck builder supporting 4:3/16:9 and narrow-canvas slot pull-in, automatic top/bottom banner reservation, native charts with embedded workbooks, merged tables, cropped images, grouped shapes, hyperlinks, speaker notes, zero-config slides:[] auto-migration, fresh paper-to-template creation, before/after diff, and PyMuPDF post-render PDF geometry audit.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 学术 PPT 模板适配

预算为 64 次请求、900 秒，每次最多 16,384 tokens。字段详见 [领域规则](./references/domain-rules.md)。

## 1. 盘点模板和源稿

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" init --case /input/case.json --input /input --work /app/work --output /app/output
test -f /app/work/deck-spec.json || cp /app/work/deck-spec.starter.json /app/work/deck-spec.json
```

阅读 `/app/work/corpus-digest.md` 和 `pptx-inventory.json`，确定源稿和目标模板。模板示例页可替换，母版、主题和版式 XML 必须保持原样。

- 在 `masters[].layouts[].placeholders` 查看版式索引、名称、占位符 `idx` 和边界。
- 在源稿 `slides[].objects[]` 记录对象 `id`、类型与原文。迁移时保留原生图表和内嵌工作簿、合并表格、图片比例与裁切、组合图形、超链接和讲稿。

## 2. 编排 `deck-spec.json`

### 有源稿时整册迁移

将 `starting_deck_rel` 和 `template_rel` 写为相对 `/input/` 的路径。用 `slides: []` 保留原页序，自动匹配版式和页数。画幅从 4:3 变到 16:9 或竖版时，局部收进越界占位框，避开模板上下横幅。

```json
{
  "case_id": "ADAPT_01",
  "mode": "from_template",
  "starting_deck_rel": "starting.pptx",
  "template_rel": "template.pptx",
  "output_pptx_name": "adapted_deck.pptx",
  "slides": [],
  "contract_fields": {}
}
```

若需重排页面、指定版式或左右栏，在 `slides` 中按成稿顺序为每个 `source_slide` 写一项。以下是一页的映射，另见[完整模板](./assets/deck-spec-template.json)。

```json
{
  "source_slide": 1,
  "master_index": 0,
  "layout_index": 3,
  "layout_name": "Two Content",
  "slots": [
    {"shape_id": 3, "idx": 1},
    {"shape_id": 4, "box": [0.52, 0.24, 0.42, 0.60]}
  ]
}
```

- `source_slide` 从 1 起，`master_index`、`layout_index` 从 0 起。自由文本框标题可指定 `title_shape_id`。
- 每个 `shape_id` 选用占位符 `idx` 或比例框 `box`，依次给出左、上、宽、高。空白版式自动标题和正文会避让横幅。显式 `box` 保持原位置，请自行预留横幅空间。
- 若要求所有元素保持相对位置和比例，改用 `"mode": "adapt_existing"` 做整页等比居中缩放，可配 `"layout_map": {"1": 0}`。

### 无源稿时按材料新建

用 `mode` 为 `from_template`，指定 `template_rel`，省略 `starting_deck_rel`。按示例逐页填写标题、要点、讲稿和证据。可选 `table`、`chart`、`image_rel` 或 `pdf_crop`，沿用模板页脚和页码。

```json
{
  "case_id": "FRESH_TPL_01",
  "mode": "from_template",
  "template_rel": "conference_template.pptx",
  "slide_count_target": 1,
  "slides": [
    {
      "slide_number": 1,
      "layout_index": 1,
      "narrative_role": "findings",
      "title": "新方法的实测产率为 85%",
      "bullets": ["查看表格中的方法和产率。"],
      "table": {"source_rel": "chart.csv", "columns": ["Method", "Rate"]},
      "speaker_notes": "说明实验条件与基线对照口径。",
      "source_anchors": [{"source_rel": "source.md", "locator": "Update", "quote": "New yield 85%."}]
    }
  ]
}
```

## 3. 构建并验收

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" build --spec /app/work/deck-spec.json --index /app/work/material-index.json \
  --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_pptx_deck.py /app/output /input
```

1. 核对 `template-adaptation-audit.json` 的 `template_xml_changed == []`、`aspect_ratio_adapted` 和 `pages_by_source`，以及 `page-audit.json` 的 `template_parts_changed == []`。迁移时检查 `slide-diff-ledger.json` 的 `inherited_slot_emu`、`slot_emu`、`actual_emu` 和 `reopened_verified`。
2. 若有 LibreOffice 与 PyMuPDF，检查 `pdf_geometry_summary` 和 `/app/output/deck_contact_sheet.png`。迁移时另看 `/app/work/before_after_diff.png`，核对断词、重叠、表头、图例、图片裁切及页眉页脚。长文本裁切时，局部 `refit` 只保留改善后的结果。
3. 按 `task.md` 和 `output_contract` 核对 PPTX、PDF 文件名及 `result.json` 的必需字段、`master_inherited`、`aspect_ratio_adapted` 与 `contract_fields`。有效成稿通过回读且满足契约时 `status` 为 `completed`，软提示留在 `warnings`。核对 `speaker-notes.md`、`delivery-hashes.json` 和 `VERIFY PASS`。
