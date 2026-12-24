---
name: academic-slide-editor
description: >-
  Surgical OOXML academic PPTX editor and clean deck generator. Preserves
  untouched slides, masters, layouts, and themes byte-for-byte (verified XML
  SHA-256 zero-drift); performs cross-run rich-text edits without losing styling,
  dynamic fields, or linebreaks; updates native tables, speaker notes, and dual-
  syncs chart XML caches with embedded Excel workbooks; strips normAutofit,
  cleans ghost placeholders, audits numeric provenance, and verifies outputs
  with non-blocking LibreOffice+PyMuPDF visual QA and contract-aware delivery.
license: MIT
metadata:
  version: "10.0.0"
  compatibility: "Python 3.9+ with lxml, openpyxl, python-pptx (optional LibreOffice / PyMuPDF)"
---

# Academic Slide Editor — Surgical OOXML Revision & Generation (v10.0.0)

> Budget: **64 requests / 900 s / 16,384 tokens**. Always inspect the real `.pptx` XML, tables, charts, and speaker notes before editing; never touch archived or non-target slides.

## Core Rules
1. **Byte-exact untouched-slide protection**: In `edit_existing` mode, only serialize XML parts for explicitly targeted slides. All untouched slides, masters, layouts, themes, and media remain 100% byte-identical (`zero_drift.passed == true`).
2. **Synchronized multi-element revisions**: When a number, qualifier, or conclusion changes on a target slide, update body text, table cells, native chart XML + embedded `.xlsx` workbook, and speaker notes together in one atomic plan. Target by exact `slide` (and `shape_id` when identical numbers appear on multiple slides).
3. **Rich-text & layout integrity**: Cross-run replacement preserves `<a:rPr>` formatting, `<a:fld>` dynamic fields, and `<a:br>` breaks. Strip `<a:normAutofit>`/`<a:spAutoFit>` on edited/created slides; never print internal `case_id` or `/input/` paths on slide 1.
4. **Contract-aware clean delivery**: Inspect `/input/case.json["output_contract"]` (`required_files` & `allowed_files`). Keep `/app/output` free of unrequested artifacts when `allowed_files` is strict; write `versions/`, `change_log.md`, `reproduce.sh`, `content_map.json`, `qa_summary.json`, and `result.json` (with disk-computed `all_present`) cleanly according to contract.

## 3-Step Closed-Loop Commands

```bash
S=/skills/weekly-skill/scripts
mkdir -p /app/work /app/output

# Step 1: Read-only inventory of slide XML hashes, shapes, tables, charts & notes
python3 -B "$S/deck_cli.py" inspect --input /input --case /input/case.json --out /app/work/deck-inventory.json

# Step 2: Write /app/work/edit-plan.json and apply surgical edits (or create_new)
python3 -B "$S/deck_cli.py" apply --input /input --case /input/case.json \
  --plan /app/work/edit-plan.json --out /app/output --work /app/work

# Step 3: Verify untouched-slide SHA-256, chart-xlsx dual-sync, autofit, visual QA & contract
python3 -B "$S/deck_cli.py" verify --input /input --case /input/case.json --out /app/output --work /app/work
```

### Compact `edit-plan.json` Patch Vocabulary (`mode: "edit_existing"`)
- `{"op": "replace_text", "slide": 2, "old": "12.4%", "new": "14.2%", "shape_id": 4, "include_tables": false}`
- `{"op": "set_table_cell", "slide": 2, "table_index": 0, "row": 1, "col": 2, "text": "14.2%"}` (or `"old"`/`"new"`)
- `{"op": "update_chart", "slide": 3, "chart_index": 0, "categories": ["A","B"], "series": [{"series_index": 0, "values": [14.2, 18.6]}]}` (auto dual-syncs embedded `.xlsx`)
- `{"op": "replace_notes", "slide": 2, "old": "12.4%", "new": "14.2%"}` or `{"op": "set_notes", "slide": 2, "text": "..."}`
- Optional slide ops: `"delete_slides": [4]`, `"reorder_slides": [1, 3, 2]`. Full schema in [references/edit-schema.md](./references/edit-schema.md) and [assets/edit-plan-template.json](./assets/edit-plan-template.json).

## Limits & Non-Blocking Fallbacks
- LibreOffice + PyMuPDF visual PDF check runs when installed and degrades non-blockingly otherwise.
- Does not synthesize unsupported numbers or fabricate chart data from bitmaps.
