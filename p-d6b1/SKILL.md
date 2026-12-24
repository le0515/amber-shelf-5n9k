---
name: statistical-analysis-interpreter
description: >-
  Evidence-first statistical analysis and scientific interpretation for messy CSV,
  TSV, JSON, and read-only SQLite research tables. Audits missing values, invalid
  numerics, exact duplicates, and outliers across four separate ledgers before
  derivation; protects integer-coded grouping columns (e.g., Wine class 1/2/3);
  runs assumption-aware 12-method inference with raw-unit CIs, effect sizes, Holm
  multiplicity control, OLS HC3/Cook's D/RESET-2 diagnostics, honest zero-variance
  null handling, reproducible pure-SVG evidence, independent source recomputation,
  and contract-aware atomic output finalization.
license: MIT
metadata:
  version: "10.0.0"
  compatibility: "Python 3.9+ stdlib only (auto-uses scipy when available)"
---

# Statistical Analysis & Scientific Interpretation (v10.0.0)

> Budget: **64 requests / 900 s / 16,384 tokens**. Read `/input/case.json`, `/input/task.md`, and real data files first; never guess values from dataset names or impute missing sentinels (`NA`, `-999`) as zero.

## Core Rules
1. **Audit raw columns first (4 independent ledgers)**: Separately log missing cells (preserving true `0`), invalid numeric strings, exact duplicate groups (default `retain` + sensitivity re-check; `drop_exact` only when justified), and Tukey/Modified-Z outliers (`flag_and_retain`).
2. **Protect integer-coded groups & read-only SQLite**: Classify low-cardinality integer group columns (`class`/`cultivar`/`arm`/`group`) as `categorical_coded`, never continuous numeric. Open SQLite strictly under `mode=ro&immutable=1` + `PRAGMA query_only=ON` + read-only authorizer.
3. **Assumption-aware inference & honest boundaries**: Check normality and Brown-Forsythe homoscedasticity before routing across 12 methods (`welch_t`, `student_t`, `mann_whitney`, `anova`, `welch_anova`, `kruskal` + Holm post-hocs, `paired_t`, `wilcoxon`, `pearson`, `spearman`, `chi_square`, exact 2x2 `fisher`, `ols` with HC3/Cook's D/RESET-2). When variance is zero or `n < 2`, report inferential statistics honestly as `null`.
4. **Scientific wording & strict numeric traceability**: Report raw-unit estimates, CIs, effect sizes, exact p-values, and assumptions cleanly without dumping raw dicts. Distinguish statistical significance from practical magnitude or causation; non-significance is not equivalence; mean CI is not an individual range. When a task requires strict numeric traceability in `report.md` (no uncomputed numbers), output ONLY the computed statistics requested by the contract—do not add extra digits (such as section numbers, `95%`, `0.05`, or `case_id` numbers) in report prose.
5. **Contract-aware clean delivery**: Respect `/input/case.json["output_contract"]` (`required_files` & `allowed_files`). Route extra audit files to work dir when `allowed_files` is strict; compute `all_present` from actual disk checks in `result.json` when permitted.

## 3-Step Closed-Loop Commands

Run `scripts/stat_cli.py` and `scripts/verify_recompute.py` directly (use `/app/output` & `/app/work`, or `/output` & `/work` according to workspace mounts):

```bash
# Step 1: Read-only schema, column-role & output_contract discovery
python3 -B /skills/weekly-skill/scripts/stat_cli.py inspect --input /input --case /input/case.json --out /app/work/inventory.json

# Step 2: Run 4-ledger audit, inference, SVG chart & traceable report (pass --plan if custom SQL/methods needed)
python3 -B /skills/weekly-skill/scripts/stat_cli.py analyze --input /input --case /input/case.json --out /app/output --work /app/work

# Step 3: Independent source-to-output recomputation & contract finalization
python3 -B /skills/weekly-skill/scripts/verify_recompute.py --input /input --out /app/output --work /app/work
python3 -B /skills/weekly-skill/scripts/stat_cli.py finalize --case /input/case.json --out /app/output --evidence /app/work/analysis_evidence.json
```

### Optional `/app/work/plan.json` Overrides
Declare explicit design choices before rerunning Step 2 with `--plan /app/work/plan.json`:
- `sql`: single read-only `SELECT` / `WITH` query for SQLite joins.
- `group_column`, `target_column`, `eligibility_column`, `group_order`, `contrast` (`"B-A"` or `"A-B"`), `method`, `alpha`.
- `column_roles`: `{"class": "categorical_coded"}`; `cleaning`: `{"duplicate_policy": "retain"|"drop_exact"}`.
- `derive`: `ratio`, `diff`, `log10`, or `bin` definitions; `analyses`: extra `correlation`, `paired_comparison`, `categorical_association`, or `ols` blocks. Full schema in [references/methods-spec.md](./references/methods-spec.md) and [assets/plan-template.json](./assets/plan-template.json).

## Limits & Non-Blocking Fallbacks
- Falls back cleanly to high-precision pure-Python distributions if `scipy` is unavailable.
- Does not fabricate survival models, mixed-effects longitudinal models, equivalence/TOST, or multiple imputation; state those boundaries explicitly when encountered.
