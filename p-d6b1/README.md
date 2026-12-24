# statistical-analysis-interpreter (v10.0.0)

Evidence-first statistical analysis and scientific interpretation skill for messy CSV, TSV, JSON, and read-only SQLite research datasets.

## Quick Start

```bash
python3 -B scripts/stat_cli.py inspect --input examples/minimal-demo --case examples/minimal-demo/sample-case.json
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

## Components
- `SKILL.md`: Agent routing guide and 3-step CLI workflow.
- `scripts/stat_core.py`: Read-only loaders, 4-ledger audit, 12-method inference engine, pure-SVG renderer.
- `scripts/stat_cli.py`: `inspect`, `analyze`, `finalize` CLI with dynamic `output_contract` handling.
- `scripts/verify_recompute.py`: Independent source-to-output SHA-256 and numeric recomputation verifier.
- `references/methods-spec.md`: Complete method routing table and `plan.json` schema.
- `assets/plan-template.json`: Starter `plan.json` template.
- `tests/`: 6 focused unit test suites covering loaders, 4 ledgers, zero-variance, SQLite, Wine-coded multi-group, OLS/HC3/RESET-2, recomputation, and contract finalization.
