---
name: statistical-analysis-interpreter
description: Evidence-first statistical analysis and scientific interpretation for messy CSV/TSV/JSON/read-only-SQLite research tables. Audits missing values, invalid numeric strings, exact duplicates, and outliers across four separate ledgers; supports explicit analysis plans, custom sentinels, eligibility filters, multi-table SQLite read-only INNER JOIN, derived columns, assumption-aware 12-method inference with raw-unit CIs, effect sizes, Holm multiplicity control, OLS HC3/Cook's D/RESET-2 diagnostics, reproducible SVG evidence, independent source recomputation, and strict allowed_files / open output_contract routing.
license: MIT
metadata:
  version: "10.1.1"
  compatibility: "Python 3.9+ stdlib only (auto-uses numpy/scipy when installed)"
---

# Statistical Analysis & Evidence-First Interpretation (v10.1.1)

> **MANDATORY FIRST ACTION**: Always invoke the mounted CLI `scripts/stat_runner.py` directly (via `weekly_cli` or `python3 -B`) BEFORE writing any custom Python code! Do NOT hand-write statistical scripts or manually edit `report.md` after `VERIFY PASS`—`stat_runner.py` already handles multi-table read-only SQLite `INNER JOIN`, `eligible=1` filtering, custom sentinels (`-999`, `<LOD`), `B-A` contrast, Welch t / 12-method inference, zero-variance JSON `null`, strict `allowed_files` routing, and zero-stray-number `report.md` generation.

## 2-Call Fast Closed-Loop Workflow (Execute Immediately)

```bash
# Call 1: Run full audit + statistical inference + contract-routed output (stats.json / report.md / result.json)
python3 -B /skills/weekly-skill/scripts/stat_runner.py analyze \
  --input /input --case /input/case.json --out /app/output --work /app/work --seed 20250308

# Call 2: Independent source recomputation & stats.json / SVG hash verification
python3 -B /skills/weekly-skill/scripts/verify_recompute.py --output-dir /app/output --work-dir /app/work
```

- When Call 1 prints `contract_valid=True` and Call 2 prints `VERIFY PASS`, **stop immediately and return a concise summary**—never rewrite `report.md` by hand (adding `95%`, `0.05`, or extra counts violates strict numeric-provenance contracts!).
- If `task.md` specifies custom derived columns (`derive`), non-standard SQLite queries (`sql`), subgroup rules, or specific predeclared methods not auto-detected, run `inspect` first, write `/app/work/plan.json`, and rerun Call 1 with `--plan /app/work/plan.json`:
  ```bash
  python3 -B /skills/weekly-skill/scripts/stat_runner.py inspect --input /input --case /input/case.json --out /app/work/inventory.json
  ```
- Only run `finalize` / `validate-output` with `--values /app/work/contract_values.json` when `needs_agent_mapping` is non-empty and `result.json` is allowed by `output_contract`.

## Non-Negotiable Statistical Rules
1. **Compute, never invent**: Never substitute remembered values from named datasets (Concrete, Iris, Wine), never zero-fill missing/invalid values, never silently drop outliers.
2. **Four separate quality ledgers**: Independently track missing cells, invalid numeric strings, exact duplicate groups (`duplicate_policy`: default `retain` + `duplicate_sensitivity`), and Tukey/Modified-Z outliers (`flag_and_retain`) on raw columns before derivation.
3. **Honest zero-variance & guarded wording**: When both groups have zero variance, output JSON `null` for `t/df/p/cohen_d/ci_low/ci_high` and explain why. Report raw-unit estimates, CIs, effect sizes, df, raw & Holm-adjusted p-values, and unverified assumptions (row independence). Non-significance is NOT equivalence; mean CIs are NOT individual ranges; rank tests assess stochastic ordering.
4. **Read-only SQLite boundary**: Single `SELECT`/`WITH` or allow-listed schema `PRAGMA` under `mode=ro` + `query_only=ON` + authorizer.
5. **Strict `allowed_files` routing**: When `output_contract["allowed_files"]` is non-empty, only whitelisted files are written to `/app/output` (auxiliary audit artifacts are isolated in `/app/work/audit_artifacts/`).

## Predeclared `plan.json` Method Reference (12 Supported Methods)

| Design | `type` | `method` options | Output & key boundary |
|---|---|---|---|
| 2 independent groups | `group_comparison` | `auto`, `welch_t`, `student_t`, `mann_whitney` | Mean diff + CI + Cohen's d / Hedges' g; zero-var → `null` |
| >=3 independent groups | `group_comparison` | `auto`, `anova`, `welch_anova`, `kruskal` | F/H, eta²/epsilon², automatic Holm pairwise `posthoc.csv` |
| Paired observations | `paired_comparison` | `auto`, `paired_t`, `wilcoxon` | Diff (`col1 - col2`), Cohen's dz / matched rank-biserial |
| Numeric association | `correlation` | `auto`, `pearson`, `spearman` | r / rho + Fisher-z CI, raw & Holm p |
| Contingency table | `categorical_association` | `auto`, `chi_square`, `fisher` | chi² + Cramér's V; exact Fisher + Woolf OR CI (2×2 only) |
| Linear regression | `ols` | `ols` | R²/adj-R², OLS & HC3 SE/CI, Shapiro, Cook's D > 4/n, RESET-2 |

Optional `plan.json` keys: `cleaning: {"duplicate_policy": "retain"|"drop_exact"}`, `sentinels`, `eligibility_column`, `contrast`, `column_roles`, `sql`, `group_order`, `derive`. Full schema: [references/methods-and-contract.md](./references/methods-and-contract.md).

## Open-Contract Deliverables & Boundaries
- **Open `/app/output/` bundle**: `result.json`, `analysis_evidence.json`, `report.md`, `cleaned.csv`, `row_quality.csv`, `raw_snapshot.csv`, `descriptives.csv`, `posthoc.csv` (when `k >= 3`), `assumptions.json`, `run.json`, `reproduce.py`, and `figures/*.svg` (with embedded `data_hash`).
- **Strict `allowed_files` bundle**: only whitelisted files (e.g., `stats.json`, `report.md`) in `/app/output/`; auxiliary ledgers isolated under `/app/work/audit_artifacts/`.
- **Out-of-scope methods**: mixed/longitudinal models, survival analysis, equivalence/TOST, multiple imputation, mediation, and causal identification—state boundaries honestly instead of substituting routine tests.
- **No silent approximations**: missing optional `scipy`/`numpy` falls back cleanly to pure Python 3.9+ stdlib with exact provenance recorded in `run.json`.
