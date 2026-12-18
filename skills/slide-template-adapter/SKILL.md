---
name: slide-template-adapter
description: Academic presentation template and master/layout adaptation engine supporting real `.pptx` master/layout templates and starting decks (via python-pptx with pure-stdlib OpenXML fallback), placeholder-slot mapping without destroying master themes/fonts/footers, aspect-ratio-locked real figure migration, verbatim numeric and source-anchor preservation (`snap_quote_5level`), anti-overflow slide density checks, headless LibreOffice PDF/PNG visual-QA previews, and standalone `verify_pptx_deck.py`.
---

# Academic Presentation Template & Layout Adapter (`v1.0.0`)

Adapt existing academic slides or research materials into a target organizer `.pptx` master/layout template — preserving 100% of master fonts, color themes, headers/footers, and native placeholder geometry while mapping every title, bullet, real figure, and speaker note losslessly and verifying rendered PDF/PNG previews for zero clipping or overflow.

## Fast 2-Step Workflow

### Step 1: Inspect Target Template Masters, Starting Deck & Sources (`init`)

```bash
python3 /skills/weekly-skill/scripts/ppt_engine.py init \
  --case /input/case.json \
  --input /input \
  --work /app/work \
  --output /app/output
```

Read `/app/work/corpus-digest.md` (32 KB) and `/app/work/pptx-inventory.json`. Map the target `.pptx` template's exact `slide_layouts[]` (indices, names, placeholder slots), the starting deck's slide inventory (if supplied), source papers/figures, and `/input/case.json` fixed audience/time/slide-count constraints.

### Step 2: Populate Template-Adaptation Spec & Render Adapted `.pptx` (`build`)

Update `/app/work/deck-spec.starter.json` -> `/app/work/deck-spec.json`:
- **`mode: "from_template"`** with **`template_rel`** set to the target organizer `.pptx` template (and **`starting_deck_rel`** noted in provenance when migrating an existing deck), plus fixed `audience`, `time_budget_minutes`, and `slide_count_target`.
- **`slides[]`**: Map each slide cleanly onto a real `layout_index` from `pptx-inventory.json`:
  - `slide_number`, `layout_index`, `narrative_role`, `title`, concise `bullets[]` (`<= 6` bullets, `<= 140` words / `<= 280` CJK chars so text fits native template placeholders without overflow),
  - `image_rel` (real `/input/` figure files inserted aspect-ratio-locked; never dummy placeholders),
  - `verified_metrics[]` (preserved verbatim from source), `speaker_notes`, `source_anchors[]` (`snap_quote_5level`), and `uncertainty_note`.
- **`contract_fields`**: Populate any extra keys required by `/input/case.json`.

Optionally write `/app/work/answer.md`, then run:

```bash
python3 /skills/weekly-skill/scripts/ppt_engine.py build \
  --spec /app/work/deck-spec.json \
  --answer-file /app/work/answer.md \
  --case /input/case.json \
  --input /input \
  --index /app/work/material-index.json \
  --work /app/work \
  --output /app/output \
  --strict
```

Inspect rendered `/app/output/academic-presentation-slide*.png` previews visually to verify template fidelity, footer preservation, and zero text/figure overlap; fix any `--strict` error until `validation.json` reports `PASS`.

## Non-Negotiable Template-Adaptation Rules

1. **Zero Master/Theme Destruction**: Open the actual target `.pptx` template and use its native slide layouts and placeholders without overriding master fonts, colors, or footers.
2. **Lossless Metric & Content Migration**: Preserve every figure number, unit, sample size, and citation verbatim (`verified_metrics[]` + `source_anchors[]`); never drop footnotes/caveats silently.
3. **Overflow & Aspect-Ratio Safety**: Enforce bullet/word caps for native slots and lock image aspect ratios; never insert placeholder boxes.
4. **Honest Technical vs Scientific Boundary**: Technical file checks verify openability and template structure only; they do not certify presentation science or quality.

## Deliverables Under `/app/output/`

- `academic-presentation.pptx` (adapted editable `.pptx`), plus rendered `academic-presentation.pdf` & `academic-presentation-slide*.png`
- `result.json`, `slide-plan-table.csv`, `speaker-notes.md`, `slide-diff-ledger.json`, `input-provenance-audit.json`, `operations-log.json`, `validation.json`
- Standalone `verify_pptx_deck.py`

In your final reply, concisely summarize template master/layout mapping, preserved styling and adapted slide count, lossless metric/figure verification, rendered preview inspection, and `/app/output/` deliverables.
