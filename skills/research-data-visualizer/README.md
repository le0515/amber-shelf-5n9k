# Research Data Visualizer (`research-data-visualizer` v4.1.1)

Lightweight publication-grade research data visualization engine (Python 3.9+ stdlib core + Matplotlib; optional Pillow/SciPy) supporting CSV/TSV/JSON tables and read-only SQLite databases. Generates colorblind-safe editable SVG, vector PDF, 300-DPI PNG, multi-panel composite figures, grayscale/CVD accessibility audits, `figure_data_summary.csv` (including `detail_kind=empty_cell`), standalone captions, `plot_repro.py`, and `verify_data_viz.py`.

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

## 4.1.1

各图型统一按列处理缺失码并保留零值类别。热图复用已解析数据，散点图注分组列出样本量和拟合结果。
