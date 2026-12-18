# Reviewer Guide — `research-data-visualizer` v4.1.1

1. **Lightweight Proven Core**: Anchored on the high-scoring lightweight core (`scripts/viz_engine.py` + `scripts/core_guardrails.py`), preserving 18-col WCAG heatmaps, dual-factor grouped bars/boxes/violins, CI95 ribbons, OLS & Kruskal-Wallis/Holm annotations, SQLite numeric `group_order` equivalence, `figure_composite.png`, and 4-panel grayscale/CVD audits.
2. **Real Zero vs Empty-Cell Discipline**: Genuine `0` measurements stay counted in `n`, while missing/unobserved group combinations are emitted as `detail_kind=empty_cell` in `figure_data_summary.csv` (`NA` annotated on bars for `<= 36` combos; suppressed for `> 36` combos with caption guidance to `figure_data_summary.csv`).
3. **Anti-Overlap & Contract Resilience**: Uses `bbox_inches="tight"`, adaptive top legends, auto-wrapped titles, 8-tier tick layout checks, explicit `validation.json["passed"]`, non-fatal soft warnings, `file_map`, `contract_fields`/`result_extra`, and `figures/` mirroring.
4. **Independent Verification**: Run `python3 -B -m unittest discover -s tests -v` and `python3 -B benchmarks/run_ablation.py`.
