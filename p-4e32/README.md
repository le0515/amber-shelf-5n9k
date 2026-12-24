# academic-slide-editor (v10.0.0)

Surgical OOXML PPTX editor and clean academic presentation builder.

## Quick Start

```bash
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

## Components
- `SKILL.md`: Agent routing guide and 3-step CLI loop.
- `scripts/ooxml_surgical.py`: PPTX inspector, byte-preserving OOXML patcher, chart-xlsx dual-sync, and clean deck builder.
- `scripts/deck_qa.py`: Untouched-slide zero-drift verifier, chart-xlsx consistency checker, autofit/cover/numeric provenance audit, and non-blocking PDF render QA.
- `scripts/deck_cli.py`: `inspect`, `apply`, `verify` CLI driver with contract-aware output routing.
- `tests/`: 5 unit test suites covering cross-run edits, untouched-slide SHA-256 zero-drift, table+notes sync, chart+xlsx dual-sync, slide structure ops, and contract delivery.
