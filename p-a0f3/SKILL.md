---
name: slide-template-adapter
description: >-
  Native academic PPTX template migration and aspect-ratio adapter (v10.0.0).
  Genuinely inherits target template masters, layouts, themes, and .rels byte-
  for-byte; scales 4:3, 16:9, and 3:2 slides into non-invasive 2D safe bands
  without picture distortion; adapts text and table contrast to light/dark
  themes (WCAG >= 3.0); preserves native editable tables, native charts with
  synced embedded .xlsx workbooks, and speaker notes; removes ghost empty
  placeholders and strips normAutofit; verifies template integrity, content
  preservation, and non-blocking LibreOffice+PyMuPDF visual rendering.
license: MIT
metadata:
  version: "10.0.0"
  compatibility: "Python 3.9+ with python-pptx, lxml, openpyxl (optional LibreOffice / PyMuPDF)"
---

# Academic Slide Template Adapter (v10.0.0)

> Budget: **64 requests / 900 s / 16,384 tokens**. Always inspect the real target `template.pptx` and starting deck first; never overwrite target master/layout/theme XML or leave ghost placeholders behind.

## Core Rules
1. **Byte-identical template inheritance**: Build directly on the supplied `template.pptx` and lock all `slideMasters/*.xml`, `slideLayouts/*.xml`, `theme/*.xml`, and `.rels` bytes (`template_parts_byte_identical == true`).
2. **Clean aspect-ratio migration (`4:3 ↔ 16:9 ↔ 3:2`)**: Map coordinates into non-invasive 2D safe bands (protecting template header/footer edges), scale pictures uniformly (`min(sx, sy)`) to avoid stretching, remove every unused empty placeholder (`empty_placeholders == 0`), and strip `<a:normAutofit>`/`<a:spAutoFit>`.
3. **WCAG contrast & native editability**: Detect light vs dark target backgrounds and adjust low-contrast text (`< 3.0`) across textboxes and table cells. Preserve native editable tables, native charts with embedded `.xlsx` workbooks, and speaker notes verbatim.
4. **Contract-aware clean delivery**: Read `/input/case.json["output_contract"]` (`required_files` & `allowed_files`). Route extra `template_integrity.json`, `versions/`, and `reproduce.sh` into `/app/work` when `allowed_files` is strict; write disk-verified `result.json` (real `all_present`) cleanly when permitted.

## 3-Step Closed-Loop Commands

```bash
S=/skills/weekly-skill/scripts
mkdir -p /app/work /app/output

# Step 1: Read-only inventory of target template, source deck & output_contract
python3 -B "$S/adapt_cli.py" inspect --input /input --case /input/case.json --out /app/work/adapt-inventory.json

# Step 2: Migrate source deck into target template cleanly
python3 -B "$S/adapt_cli.py" adapt --input /input --case /input/case.json --out /app/output --work /app/work

# Step 3: Verify template byte-identity, content preservation, chart-xlsx sync, render QA & contract
python3 -B "$S/adapt_cli.py" verify --input /input --case /input/case.json --out /app/output --work /app/work
```

Optional overrides: pass `--template <rel_or_abs>`, `--source <rel_or_abs>`, or `--plan /app/work/adapt-plan.json` (`margin_x_ratio`, `margin_top_ratio`, `margin_bottom_ratio`, `output_pptx_name`). See [references/adaptation-rules.md](./references/adaptation-rules.md) and [assets/adapt-plan-template.json](./assets/adapt-plan-template.json).

## Limits & Non-Blocking Fallbacks
- LibreOffice + PyMuPDF visual PDF check runs when installed and degrades non-blockingly in minimal runtimes.
- Does not invent missing slides, numbers, or charts absent from source materials.
