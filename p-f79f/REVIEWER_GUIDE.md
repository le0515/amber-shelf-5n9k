# Reviewer Verification Guide — `statistical-analysis-interpreter` v10.1.0

1. **Run offline unit tests (0 external data or network required)**:
   ```bash
   python3 -B -m unittest discover -s tests -v
   ```
2. **Run end-to-end closed-loop demo on the synthetic toy case (`examples/minimal-demo/`)**:
   ```bash
   python3 -B scripts/stat_runner.py inspect --input examples/minimal-demo --case examples/minimal-demo/case.json
   python3 -B scripts/stat_runner.py analyze --input examples/minimal-demo --case examples/minimal-demo/case.json --out /tmp/stat_v101_out --work /tmp/stat_v101_work
   python3 -B scripts/verify_recompute.py --output-dir /tmp/stat_v101_out --work-dir /tmp/stat_v101_work
   python3 -B scripts/stat_runner.py validate-output --case examples/minimal-demo/case.json --result /tmp/stat_v101_out/result.json
   ```
3. **What to inspect**:
   - Four independent audit ledgers (`missing`, `invalid_numeric`, `exact_duplicates`, `outliers`) + `row_quality.csv` + unmodified `raw_snapshot.csv`;
   - Strict `allowed_files` dual-mode routing (`audit_artifacts/` isolated in `--work`) and zero-stray-number `report.md` when `stats.json` key-value provenance is requested;
   - `verify_recompute.py` independently re-reads the original data source, replays `sentinels` / `eligibility_column` / `derive` / `duplicate_policy`, checks `stats.json` parity, verifies SHA-256, recomputes statistics/p-values/Holm adjustments, and validates SVG embedded `data_hash`.
