---
name: figure-series-style-unifier
description: >-
  Lossless pure-SVG scientific figure series style unifier (G01). Normalizes
  148 CSS named colors with exact multiplicative alpha compositing into role-
  separated palettes (outline, primary, secondary, accent, text), protects
  supplied <defs><symbol> icon fidelity, synchronizes <marker> arrowheads,
  inlines <style> CSS blocks, applies single-pass non-overlapping terminology
  replacement (terms.csv/JSON), resolves nested-transform label collisions
  inside frame bounds while locking scientific numbers/units, and verifies
  every output via programmatic SVG geometry & consistency audits.
license: MIT
metadata:
  version: "10.0.0"
  compatibility: "Python 3.9+ with lxml"
---

# Figure Series Style Unifier — Lossless SVG Engine (v10.0.0)

> Budget: **64 requests / 900 s / 16,384 tokens**. Keep `/input` strictly read-only; never fabricate visual inspection claims—verify every SVG deterministically via the built-in geometry and consistency auditor.

## Core Rules
1. **Role-separated palette & 148 CSS color fidelity**: Parse `#hex`, `rgb/rgba`, `hsl/hsla`, and all 148 CSS color names with exact multiplicative alpha compositing. Apply `outline`/`accent` to stroke roles (including `<marker>` arrowheads), `primary`/`secondary` to fill roles, and `text` fill + uniform `font-size`/`font-family` to all `<text>`/`<tspan>`. Never trigger `fill == stroke` collapse.
2. **Protect symbols, geometry & scientific tokens**: Keep `<defs><symbol>` internal icon layers untouched by global recoloring, preserve every element `id`, `viewBox`, `<use>` reference, and shape coordinate, and enforce 100% verbatim retention of scientific values and units (`n=...`, `mL`, `mg`, `°C`, etc.).
3. **Single-pass terminology normalization**: Apply `terms.csv` (auto-detecting reversed headers and `;`/`|` aliases) and `design.json["terms"]` in one longest-first regex pass so chained substitutions never corrupt target terms.
4. **Nested-transform collision avoidance**: Accumulate nested `<g transform="translate(...)">` / `matrix(...)` offsets to detect and resolve label collisions against icons (`<use>`), shapes, other labels, and outer frame bounds—moving only tag/label coordinates inside the frame.
5. **Contract-aware clean delivery**: Honor `/input/case.json["output_contract"]` (`required_files` & `allowed_files`). Route extra `style_config.json` / `asset_mapping.json` / `consistency_audit.json` into `/app/work` when `allowed_files` is strict, or into `/app/output` alongside disk-verified `result.json` on open contracts.

## 3-Step Closed-Loop Commands

```bash
S=/skills/weekly-skill/scripts
mkdir -p /app/work /app/output

# Step 1: Read-only inventory of SVG panels, design.json, terms.csv & output_contract
python3 -B "$S/svg_series_cli.py" inspect --input /input --case /input/case.json --out /app/work/series-inventory.json

# Step 2: Unify palette roles, fonts, markers, terms & nested-transform label clearance
python3 -B "$S/svg_series_cli.py" unify --input /input --case /input/case.json --out /app/output --work /app/work

# Step 3: Programmatic SVG geometry, collision, term & contract verification
python3 -B "$S/svg_series_cli.py" verify --input /input --case /input/case.json --out /app/output --work /app/work
```

Pass `--spec /app/work/custom-design.json` to Steps 2 and 3 if overriding palette roles, `font_size`, `font_family`, `stroke_width`, `corner_radius`, or `terms`. See [references/style-rules.md](./references/style-rules.md) and [assets/design-template.json](./assets/design-template.json).

## Limits & Fallbacks
- Pure vector engine (`lxml` only); does not hallucinate missing scientific data or depend on external browser engines.
- Bounding-box collision solver uses deterministic Latin/CJK glyph width estimates; non-rectangular clip paths or custom web fonts may require minor manual coordinate tuning via `--spec`.
