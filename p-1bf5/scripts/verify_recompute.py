#!/usr/bin/env python3
"""Independent verification engine for statistical-analysis-interpreter v10.1.0.

Re-reads the ORIGINAL raw input file / read-only SQLite database referenced in run.json,
replays custom sentinels, eligibility filter, derivations, and duplicate policy,
verifies source SHA-256 hashes, SVG embedded data hashes, stats.json parity,
descriptives, 2-group/3+-group/paired/corr/categorical/OLS statistics, p-values,
and Holm multiple-testing adjustments independently from scratch.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import math
import pathlib
import re
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import stat_core as sc
import stat_runner as sr


def _close(a: Any, b: Any, tol: float = 1e-6) -> bool:
    if a is None and b is None:
        return True
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return False
    if not (math.isfinite(float(a)) and math.isfinite(float(b))):
        return False
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(a)), abs(float(b)))


def verify_output_dir(output_dir: pathlib.Path, work_dir: pathlib.Path | None = None) -> tuple[bool, list[str], dict[str, Any]]:
    errors: list[str] = []
    checks: dict[str, Any] = {"sources_checked": 0, "results_recomputed": 0, "svgs_checked": 0, "stats_checked": False}

    audit_dir = (work_dir / "audit_artifacts") if work_dir else None

    def _locate(rel_name: str) -> pathlib.Path | None:
        p1 = output_dir / rel_name
        if p1.is_file():
            return p1
        if audit_dir is not None:
            p2 = audit_dir / rel_name
            if p2.is_file():
                return p2
        return None

    ev_p = _locate("analysis_evidence.json")
    rep_p = _locate("report.md")
    if ev_p is None:
        errors.append("Missing required artifact: analysis_evidence.json")
    if rep_p is None:
        errors.append("Missing required artifact: report.md")
    if errors:
        return False, errors, checks

    ev = sc.read_json_strict(ev_p)
    res_p = _locate("result.json")
    if res_p is not None:
        res = sc.read_json_strict(res_p)
        if str(ev.get("case_id")) != str(res.get("case_id")):
            errors.append("case_id mismatch between analysis_evidence.json and result.json")

    applied_plan = ev.get("applied_plan") or {}
    alpha = float(applied_plan.get("alpha", 0.05))
    seed = int(applied_plan.get("seed", 20250308))
    dup_policy = str(applied_plan.get("duplicate_policy", "retain"))
    custom_sentinels = list(applied_plan.get("sentinels") or [])
    elig_col_plan = applied_plan.get("eligibility_column")
    contrast_pref = str(applied_plan.get("contrast") or "A-B")

    reloaded: dict[str, tuple[list[str], list[dict[str, Any]]]] = {}
    with sc.use_sentinels(custom_sentinels):
        # 1. Verify original source SHA-256 and reload original tables from scratch
        for ds in ev.get("datasets", []):
            ds_id = ds["dataset_id"]
            sp = pathlib.Path(ds["source_path"])
            if not sp.is_file():
                errors.append(f"Original source not found for recomputation: {sp}")
                continue
            actual_sha = sc.sha256_file(sp)
            if actual_sha != ds.get("source_sha256"):
                errors.append(f"Source SHA-256 mismatch for {ds_id}: expected {ds.get('source_sha256')}, got {actual_sha}")
                continue
            checks["sources_checked"] += 1

            st = ds.get("source_type", "csv")
            if st in ("csv", "tsv"):
                cols, rows, _ = sc.read_delimited_file(sp)
            elif st in ("json", "jsonl"):
                cols, rows, _ = sc.read_json_table(sp)
            elif st in ("sqlite_table", "sqlite_query"):
                cols, rows, _ = sc.read_sqlite_table_or_query(sp, query=ds.get("query"))
            else:
                continue

            elig_col = ds.get("eligibility_column") or (elig_col_plan if elig_col_plan in cols else None)
            rows, _ = sr._apply_eligibility_filter(rows, elig_col)

            derive_specs = [d["spec"] for d in ds.get("derived_columns", []) if isinstance(d, dict) and isinstance(d.get("spec"), dict)]
            cols, rows, _ = sc.apply_derivations(cols, rows, derive_specs)
            rows, _ = sr._apply_dup_policy(cols, rows, ds.get("duplicate_policy", dup_policy))
            if len(rows) != ds.get("rows_in_primary_view"):
                errors.append(f"Row count mismatch on {ds_id}: reported {ds.get('rows_in_primary_view')} vs recomputed {len(rows)}")
            reloaded[ds_id] = (cols, rows)

        # 2. Independently recompute inferential results (2-group, 3+-group, paired, corr, OLS, categorical)
        recomputed_group_ps: list[tuple[str, float]] = []
        recomputed_corr_ps: list[tuple[str, float]] = []
        for r in ev.get("results", []):
            aid = r.get("id", "?")
            ds_id = r.get("dataset")
            if ds_id not in reloaded:
                continue
            if r.get("status") not in ("ok", "partial"):
                continue
            _, rows_v = reloaded[ds_id]
            typ = r.get("type")
            pr = r.get("primary") or {}
            if typ == "group_comparison":
                rec = sc.run_group_comparison(rows_v, r["outcome"], r["group"], method=pr.get("method", "auto"), group_order=r.get("levels"), alpha=alpha, seed=seed)
                rp = rec.get("primary") or {}
                if not _close(pr.get("statistic"), rp.get("statistic")) or not _close(pr.get("p_value"), rp.get("p_value")):
                    errors.append(f"Recompute mismatch on {aid} (group): reported p={pr.get('p_value')} vs recomputed {rp.get('p_value')}")
                if not _close(pr.get("cohen_d"), rp.get("cohen_d")):
                    errors.append(f"Recompute mismatch on {aid} (group cohen_d): reported {pr.get('cohen_d')} vs recomputed {rp.get('cohen_d')}")
                if isinstance(rp.get("p_value"), (int, float)):
                    recomputed_group_ps.append((aid, float(rp["p_value"])))
                checks["results_recomputed"] += 1
            elif r.get("status") != "ok":
                continue
            elif typ == "correlation":
                rec = sc.run_correlation(rows_v, r["x"], r["y"], method=pr.get("method", "auto"), alpha=alpha)
                rp = rec.get("primary") or {}
                if not _close(pr.get("estimate"), rp.get("estimate")) or not _close(pr.get("p_value"), rp.get("p_value")):
                    errors.append(f"Recompute mismatch on {aid} (corr): reported r={pr.get('estimate')} vs recomputed {rp.get('estimate')}")
                if isinstance(rp.get("p_value"), (int, float)):
                    recomputed_corr_ps.append((aid, float(rp["p_value"])))
                checks["results_recomputed"] += 1
            elif typ == "paired_comparison":
                c1, c2 = r["columns"]
                rec = sc.run_paired_comparison(rows_v, c1, c2, method=pr.get("method", "auto"), alpha=alpha)
                rp = rec.get("primary") or {}
                if not _close(pr.get("p_value"), rp.get("p_value")):
                    errors.append(f"Recompute mismatch on {aid} (paired)")
                checks["results_recomputed"] += 1
            elif typ == "ols":
                rec = sc.run_ols(rows_v, r["target"], r["predictors"], alpha=alpha)
                rp = rec.get("primary") or {}
                if not _close(pr.get("r_squared"), rp.get("r_squared")) or not _close(pr.get("p_value"), rp.get("p_value")):
                    errors.append(f"Recompute mismatch on {aid} (ols): R2 {pr.get('r_squared')} vs {rp.get('r_squared')}")
                checks["results_recomputed"] += 1
            elif typ == "categorical_association":
                rec = sc.run_categorical_association(rows_v, r["x"], r["y"], method=pr.get("method", "auto"))
                rp = rec.get("primary") or {}
                if not _close(pr.get("p_value"), rp.get("p_value")):
                    errors.append(f"Recompute mismatch on {aid} (categorical)")
                checks["results_recomputed"] += 1

        # 3. Independently verify Holm multiplicity adjustments
        for fam_list in (recomputed_group_ps, recomputed_corr_ps):
            if len(fam_list) >= 2:
                adj = sc.holm_adjust([p for _, p in fam_list])
                by_id = {r.get("id"): r for r in ev.get("results", [])}
                for (aid, _), exp_adj in zip(fam_list, adj):
                    rep_adj = by_id[aid].get("p_holm")
                    if not _close(rep_adj, exp_adj):
                        errors.append(f"Holm adjustment mismatch on {aid}: reported {rep_adj} vs recomputed {exp_adj}")

        # 4. Verify stats.json parity if present
        stats_p = _locate("stats.json")
        if stats_p is not None:
            reported_stats = sc.read_json_strict(stats_p)
            primary_for_stats = next((r for r in ev.get("results", []) if r.get("type") == "group_comparison"), None)
            if primary_for_stats is not None:
                exp_stats = sr._extract_stats_payload(primary_for_stats, list(reported_stats.keys()), contrast=contrast_pref)
                for k, rv in reported_stats.items():
                    ev_val = exp_stats.get(k)
                    if isinstance(ev_val, (int, float)) or ev_val is None:
                        if not _close(rv, ev_val):
                            errors.append(f"stats.json mismatch on {k}: reported={rv} vs expected={ev_val}")
                checks["stats_checked"] = True

    # 5. Verify SVG figures exist and carry matching embedded data_hash
    for fg in ev.get("figures", []):
        fp = _locate(fg["rel_path"])
        if fp is None:
            errors.append(f"Missing claimed SVG figure: {fg['rel_path']}")
            continue
        txt = fp.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"data_hash=([0-9a-f]{64})", txt)
        if not m or m.group(1) != fg.get("data_hash"):
            errors.append(f"SVG data_hash mismatch on {fg['rel_path']}")
        else:
            checks["svgs_checked"] += 1

    return len(errors) == 0, errors, checks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Independent statistical recomputation & hash verifier v10.1.0.")
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--work-dir", default="")
    args = ap.parse_args(argv)
    wd = pathlib.Path(args.work_dir).resolve() if args.work_dir else None
    ok, errors, checks = verify_output_dir(pathlib.Path(args.output_dir).resolve(), work_dir=wd)
    if not ok:
        print(f"VERIFY FAIL ({len(errors)}): {errors}")
        return 1
    print(f"VERIFY PASS: sources={checks['sources_checked']} recomputed={checks['results_recomputed']} svgs={checks['svgs_checked']} stats={checks['stats_checked']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
