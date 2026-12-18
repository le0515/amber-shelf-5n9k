# Scientific Data Cleaner (`scientific-data-cleaner` v5.0.0)

Lightweight zero-dependency Python 3.9+ declarative scientific data cleaning, separate `unit_column` exact-Decimal SI conversion, superscript scientific notation parsing, 5-state missing/zero separation, cell-level audit logging, and zero-drift quality report reconciliation engine.

## Quick Start

```bash
python3 -B scripts/clean_engine.py init \
  --case examples/minimal-demo/sample-case.json \
  --input examples/minimal-demo \
  --work /tmp/clean_work \
  --output /tmp/clean_out

python3 -B scripts/clean_engine.py build \
  --spec assets/clean-spec-template.json \
  --case examples/minimal-demo/sample-case.json \
  --input examples/minimal-demo \
  --index /tmp/clean_work/material-index.json \
  --work /tmp/clean_work \
  --output /tmp/clean_out --strict

python3 -B /tmp/clean_out/verify_delivery.py --input-dir examples/minimal-demo --output-dir /tmp/clean_out
python3 -B /tmp/clean_out/reproduce_clean.py --output-dir /tmp/clean_out --input-dir examples/minimal-demo
```

## Verification

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

## Scope & Limitations

- Built for published aggregate table transcriptions with storage/encoding faults, data dictionaries, per-metric SI unit/QC rules, and explicit cleaning workorders.
- Never modifies `/input/`, never silently imputes missing/invalid values with mean/median/0, and never infers raw population statistics.
- Preserves leading-zero and long >=16-digit identifiers, trailing zeros, order-independent duplicate resolution with conflict ledgers, unit-bearing zero sentinel protection, exact reversible scientific notation/bound conversions, case-sensitive SI units (`mW` != `MW`, `m` != `M`), unit exponents (`m²`/`cm⁻²`), and ambiguous slash dates for downstream audit.
