---
name: paper-to-slides-architect
description: Non-blocking evidence-grounded academic slide deck engine from research papers (PDF/MD/DOCX/CSV) with page-specific anchors, executive KPI metric strips, left/right 2-column layouts, normalized native editable CSV charts and tables, bounded PDF crops, structured speaker notes, usable-seconds pacing, non-blocking CI/notes consistency audit, PyMuPDF post-render PDF geometry audit, title/footer-safe overflow fixfit, and verified PPTX/PDF/contact-sheet delivery.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 论文转学术 PPT

预算为 64 次请求、900 秒，每次最多 16,384 tokens。字段详见 [领域规则](./references/domain-rules.md)。

## 1. 盘点论文、数据和模板

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" init --case /input/case.json --input /input --work /app/work --output /app/output
test -f /app/work/deck-spec.json || cp /app/work/deck-spec.starter.json /app/work/deck-spec.json
```

阅读 `/app/work/corpus-digest.md`、`pptx-inventory.json` 和 `/input/case.json` 的 `output_contract`。确认听众、时长、页数、母版、占位符和要求的 PPTX/PDF 文件名。已有草稿会保留，切换任务时另建工作目录。

## 2. 编排 `deck-spec.json`

先给核心结论，再交代研究缺口、实验设计、定量证据、机理或消融结果与适用边界。有模板时指定 `mode` 为 `from_template`，填写 `template_rel` 和真实的 `layout_index`。

- 每页用标题表达一个可核查的结论。正文建议至多 6 条、140 个英文词或 280 个汉字。用 `kpi_cards` 突出关键数值，`media_side` 选 `left` 或 `right`。
- 每页的 `source_anchors` 写明物理页、章节或行号和逐字引文。检查正文、图表、指标卡及讲稿中的符号、单位（`mW` 与 `MW`）、不等号、误差和置信区间。缺证据时说明限制，不补造数据或占位图。
- 汇报在 3 分钟以上时，按 `duration * 60 - 60` 秒分配各页 `seconds`。讲稿解释过渡、读图和局限，避免照念正文。记录 `omitted_items` 及至少两组 `backup_qa`，覆盖混杂因素和外推限制。

下例仅展示 8 页中的第 4 页。实际按顺序填全 `slides`，见[完整模板](./assets/deck-spec-template.json)。

```json
{
  "case_id": "CASE_01",
  "mode": "from_template",
  "template_rel": "conference_template.pptx",
  "output_pptx_name": "presentation.pptx",
  "deck_title": "Selective Cu-Ag Tandem Electroreduction",
  "audience": "Catalysis symposium (10 min)",
  "time_budget_minutes": 10,
  "slide_count_target": 8,
  "slides": [
    {
      "slide_number": 4,
      "layout_index": 1,
      "narrative_role": "core_quantitative_evidence",
      "title": "Tandem Cu-Ag raises C2+ Faradaic efficiency to 88.4 ± 0.8%",
      "kpi_cards": [
        {"label": "C2+ FE", "value": "88.4 ± 0.8%", "delta": "vs 48.2% on bare Cu"},
        {"label": "95% CI", "value": "[87.6, 89.2]%", "delta": "Cu-Ag"}
      ],
      "media_side": "right",
      "bullets": [
        "**Selectivity gain**: C2+ FE reaches 88.4 ± 0.8% (95% CI [87.6, 89.2]).",
        "**Stability boundary**: 50 h continuous test performed only in 1 M KOH flow cell."
      ],
      "chart": {
        "source_rel": "metrics.csv",
        "category": "Catalyst",
        "series": ["C2_FE_pct"],
        "kind": "column",
        "axis_title": "C2+ FE (%)",
        "evidence": [{"label": "Cu-Ag", "series": "C2_FE_pct", "unit": "%", "anchor": 1}]
      },
      "seconds": 75,
      "speaker_notes": {
        "transition": "Having established the tandem site geometry, we now examine C2+ selectivity.",
        "emphasis": "Direct attention to the right bar: Cu-Ag reaches 88.4 ± 0.8% vs 48.2% on bare Cu.",
        "backup": "Note that durability beyond 50 h and neutral-pH media remain untested."
      },
      "source_anchors": [
        {"source_rel": "paper.pdf", "page": 4, "locator": "p. 4", "quote": "Cu-Ag achieved 88.4 ± 0.8% C2+ FE (95% CI [87.6, 89.2]) versus 48.2% on bare Cu over 50 h in 1 M KOH."}
      ],
      "uncertainty_note": "Only alkaline conditions were tested."
    }
  ],
  "omitted_items": ["Extended XPS deconvolution tables deferred to backup slides due to 10-min limit."],
  "backup_qa": [
    {"question": "Does Ag leaching degrade performance past 50 h?", "answer": "No longer-term data were reported."},
    {"question": "Can these results be extrapolated to neutral media?", "answer": "Only 1 M KOH was tested."}
  ],
  "contract_fields": {}
}
```

每页最多选一种媒体，也可仅用要点、指标卡和页底来源。

- `chart` 绑定 CSV/TSV，生成含工作簿的原生图表。用 `chart.evidence` 对应数据点和引文。
- `table` 可给 `headers` 与 `rows`，或给 `source_rel`、`columns` 和 `max_rows`。检查行数，长表分页。
- `image_rel` 使用原图。`pdf_crop` 从 `pdf_figure_candidates` 复制 `source_rel`、`page`、`rect_pt`，补 `caption` 与同页锚点。坐标按 PDF 显示方向计算，旋转页无需再转。

## 3. 构建与验收

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" build --spec /app/work/deck-spec.json --index /app/work/material-index.json \
  --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_pptx_deck.py /app/output /input
```

默认不加 `--strict`。遇到 `BUILD NEEDS_FIX`，按 `[FIX]` 修订规格并重跑，最多两轮。单页媒体异常不应清空母版，检查是否漏图。`warnings` 记录软提示，`claim-source-map.json` 的 `ci_notes_warnings` 提示区间倒置、跨引文拼接和讲稿误差冲突。

安装 LibreOffice 与 PyMuPDF 时，检查真实 PDF、逐页 PNG、`deck_contact_sheet.png` 及 `page-audit.json` 的 `pdf_geometry` 和 `pdf_geometry_summary`。排查遮挡、溢出、缺图和裸露的 Markdown。正文越界时 `fixfit` 最多调整两轮，保护标题与页脚，字号下限 13 pt。

- [ ] 按工单核对 `/app/output/` 文件名及 `result.json` 的 `case_id`、`primary_pptx`、`actual_slide_count`、`deliverables` 和 `contract_fields`。完成且符合契约时 `status` 为 `completed`。
- [ ] 核对 `evidence-map.md`、`evidence-map.csv`、`claim-source-map.json`、`speaker-notes.md` 和 `delivery-hashes.json`，确认 `VERIFY PASS`。
