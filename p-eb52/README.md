# figure-series-style-unifier (v10.0.0)

Lossless pure-SVG scientific figure series style unifier with 148 CSS color parsing, exact alpha compositing, `<symbol>` protection, `<marker>` sync, single-pass term replacement, and nested-transform collision resolution.

## Quick Start

```bash
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

## Components
- `SKILL.md`: Agent routing guide and 3-step CLI loop.
- `scripts/svg_color_style.py`: 148 CSS named colors, multiplicative alpha compositing, single-pass term replacer.
- `scripts/svg_series_engine.py`: Lossless SVG restyler, nested-transform collision solver, programmatic geometry auditor.
- `scripts/svg_series_cli.py`: `inspect`, `unify`, `verify` CLI with contract-aware output routing.
- `tests/`: 5 unit test suites covering colors/alpha, single-pass terms, symbol/marker preservation, nested-transform collision avoidance, and CLI contracts.
