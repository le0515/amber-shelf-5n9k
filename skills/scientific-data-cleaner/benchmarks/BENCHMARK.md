# Local Synthetic Ablation Benchmark — `scientific-data-cleaner` v1.0.0

> Notice: All probes in `benchmarks/run_ablation.py` execute on the synthetic table in `examples/minimal-demo/` inside temporary directories. They verify guardrail sensitivity and do not represent formal platform cases or scores.

| Probe | Injected Failure Mode | Expected Guardrail Trigger |
|---|---|---|
| P1 | Forbidden silent mean imputation declared (`missing_strategy="impute_mean"`) | `no_silent_imputation_guard = WARN` |
| P2 | Unmapped unit left undeclared (`ug/L` removed from `unit_conversions`) | `unit_and_encoding_traceability = WARN` |
| P3 | Report-vs-table row count discrepancy (`expected_cleaned_row_counts=99` vs actual `6`) | `report_table_reconciliation = WARN` |
| P4 | Input table omitted (`table_rules=[]`) | `all_tables_processed = WARN` |
| P5 | Input file mutated after `init` (tampered byte in `/input/`) | `input_immutability_verified = WARN` |
| P6 | Unnegated overclaim (`"imputed missing values with mean and inferred population statistics"`) | `no_raw_experiment_or_population_overclaim = WARN` |
