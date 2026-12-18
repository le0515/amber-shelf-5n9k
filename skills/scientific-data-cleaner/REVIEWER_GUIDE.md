# Reviewer Guide — `scientific-data-cleaner` v5.0.0

## Architecture Overview

| Component | Purpose |
|---|---|
| `SKILL.md` | Concise 4-step execution protocol (`init` -> edit spec -> `build` -> `verify`) + minimal JSON spec + `output_contract` checklist |
| `scripts/clean_engine.py` | Compact stdlib engine: byte/encoding/zero-width/UTF-16 profiling, exact-Decimal inline & separate `unit_column` SI conversion, superscript scientific notation with unit-power safety, 5-state missing separation, leading-zero ID & ISO date handling, zero-drift post-clean statistics, `reproduce_clean.py`, and `verify_delivery.py` |
| `scripts/core_guardrails.py` | Shared strict JSON I/O, SHA-256 helpers, non-overwriting early partial checkpoint, strict `output_contract` adapter & validator |
| `references/domain-rules.md` | 5-state taxonomy, case-sensitive SI conversion, scientific notation, date ambiguity, deduplication, and physical QC policies |
| `assets/clean-spec-template.json` | Reusable declarative `clean-spec.json` template |
| `examples/minimal-demo/` | Synthetic dirty published aggregate table with UTF-8 BOM, mojibake, full-width digits, `-999`, `<LOD`, true `0`, mixed units, physical outlier, and near-duplicate primary key |
| `tests/test_workflow.py`, `tests/test_v41_surgical.py` & `tests/test_v5_upgrades.py` | E2E workflow tests + targeted unit tests for v4.1.1 & v5.0.0 capabilities |
| `benchmarks/run_ablation.py` | 6 adversarial probes confirming guardrail detection |

## Independent Verification Checklist

1. Run `python3 -B -m unittest discover -s tests -v` — verifies strict `init -> build -> verify_delivery.py / reproduce_clean.py` pass with zero `.pyc` leakage.
2. Run `python3 -B benchmarks/run_ablation.py` — confirms 6/6 adversarial probes trigger exact expected warnings.
3. Inspect `/app/output/cleaning-audit-log.csv`, `/app/output/cleaned/*_cleaned.csv`, and `/app/output/validation.json` — confirms exact table reconciliation and non-fatal soft warnings.
