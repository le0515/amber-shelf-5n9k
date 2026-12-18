# Research Data Visualizer (`research-data-visualizer` v5.0.0)

Lightweight publication-grade research data visualization & provenance audit engine (Python 3.9+ stdlib core + Matplotlib; optional Pillow/SciPy) supporting CSV/TSV/JSON tables and read-only SQLite databases. Features measured glyph-extent title/subtitle/legend/tick layout with post-render border-ink & collision auditing (`layout_audit`), explicit SD/SE/Student-t CI95 error bars across `bar_with_error`/`point_summary`/`line` with graceful `n=1` & zero-dispersion safety and exact endpoint ledger (`error_bar_ledger`), 2–18 column WCAG correlation heatmaps with pairwise valid-`n` ledger (`insufficient_n` vs `constant_variable`), real-zero vs empty-cell tracking, colorblind-safe editable SVG/PDF/300-DPI PNG/composite export, grayscale/CVD audits, standalone captions, `plot_repro.py`, and `verify_data_viz.py`.

## Quick Start

```bash
python3 -B scripts/viz_engine.py init \
  --case examples/minimal-demo/sample-case.json \
  --input examples/minimal-demo \
  --work /tmp/viz_work \
  --output /tmp/viz_out

python3 -B scripts/viz_engine.py build \
  --spec /tmp/viz_work/viz-spec.json \
  --case examples/minimal-demo/sample-case.json \
  --input examples/minimal-demo \
  --index /tmp/viz_work/material-index.json \
  --work /tmp/viz_work \
  --output /tmp/viz_out

python3 -B /tmp/viz_out/verify_data_viz.py --output-dir /tmp/viz_out --input-dir examples/minimal-demo
```

## Verification

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```
