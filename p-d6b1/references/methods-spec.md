# Method Routing & `plan.json` Specification

## 1. Twelve Supported Statistical Methods

| Design | `method` | Key Outputs | Assumptions & Guards |
|---|---|---|---|
| 2 independent groups | `welch_t`, `student_t`, `mann_whitney`, `auto` | `difference`, `t`/`u_stat`, `df`, `p`, `cohen_d`, `hedges_g`, `ci_low`, `ci_high`, `rank_biserial`, `hodges_lehmann` | Zero variance or `n < 2` returns `null` (never divides by zero); rank tests assess stochastic ordering. |
| >=3 independent groups | `anova`, `welch_anova`, `kruskal`, `auto` | Omnibus `stat`, `df1`, `df2`, `p`, `eta_squared`/`epsilon_squared`, Holm-adjusted pairwise `posthoc.csv` | Checks normality and Brown-Forsythe variance homogeneity; integer-coded groups (`class=1/2/3`) auto-protected. |
| Paired measurements | `paired_t`, `wilcoxon`, `auto` | `mean_diff`/`median_diff`, `t`/`stat`, `p`, `cohen_dz`/`matched_rank_biserial`, 95% CI | Requires matched lengths and true subject pairing. |
| Numeric correlation | `pearson`, `spearman`, `auto` | `r`, `p`, Fisher-z `ci_low`/`ci_high` | Association does not imply causation. |
| Categorical contingency | `chi_square`, `fisher`, `auto` | `stat`/`odds_ratio`, `p`, `cramers_v` or Woolf OR 95% CI, `min_expected` | Exact `fisher` restricted to 2x2 tables. |
| Linear regression | `ols` | `r2`, `adj_r2`, OLS & HC3 robust SE/t/p/CI, residual Shapiro, Cook's D > `4/n`, Ramsey RESET-2 | Detects singularity cleanly without crashing. |

## 2. Four Separate Raw-Column Quality Ledgers
1. `missing_cells`: Empty strings, `NA`, `NaN`, `null`, `None`, `-999`, `-9999`, `ND`, `<LOD`. True numeric `0` is strictly preserved.
2. `invalid_numeric_strings`: Non-sentinel unparseable tokens in numeric columns.
3. `exact_duplicates`: Identical raw rows grouped by row indices. Default policy is `retain` plus automatic `duplicate_sensitivity` comparison; explicit `drop_exact` supported when justified.
4. `outliers`: Flagged via Tukey 1.5xIQR and Modified Z-score (`|Mz| > 3.5`) under `flag_and_retain`.

## 3. Read-Only SQLite Security Rules
- Always opens with URI `?mode=ro&immutable=1`, executes `PRAGMA query_only=ON`, and attaches an authorizer allowing only `SELECT`, `READ`, `FUNCTION`, and schema `PRAGMA` (`table_info`, `table_list`, `index_list`, `foreign_key_list`, `database_list`).
- Multi-statement SQL and write verbs (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `CREATE`, `ATTACH`) are rejected before execution.
