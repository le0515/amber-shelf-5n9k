#!/usr/bin/env python3
"""Main 4-command CLI for statistical-analysis-interpreter v10.1.0:
  - inspect         Read-only discovery of CSV/TSV/JSON/SQLite tables, units, and output_contract
  - analyze         Execute explicit plan (from --plan or case.json analysis_plan + derive) OR disclosed
                    auto_exploratory screen, writing canonical evidence, cleaned table, audit ledgers,
                    SVGs, report.md, run.json, reproduce.py, and contract-mapped result.json/stats.json
                    with strict allowed_files dual-mode routing
  - finalize        Atomically overlay contract_values.json onto result.json & validate contract
  - validate-output Verify case_id, all required output_contract fields, and referenced artifact files
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import csv
from datetime import datetime, timezone
import json
import math
import os
import pathlib
import platform
import re
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import stat_core as sc

META_CONTRACT_KEYS = {
    "required_files", "required_fields", "properties", "type", "required",
    "additionalProperties", "notes", "description", "format", "title",
    "schema", "result_schema", "json_schema", "output_schema", "output_file", "instructions",
}
STRICT_CONTRACT_META_KEYS = {
    "allowed_files", "fields", "report", "artifacts", "optional_audit",
    "absolute_tolerance", "relative_tolerance",
}


def _contract_policy(case_obj: dict[str, Any]) -> dict[str, Any]:
    oc = case_obj.get("output_contract") if isinstance(case_obj.get("output_contract"), dict) else {}
    req_raw = oc.get("required_files") if isinstance(oc.get("required_files"), list) else []
    req_files = [
        str(x.get("path") if isinstance(x, dict) else x).strip()
        for x in req_raw
        if not (isinstance(x, dict) and x.get("required") is False)
        and str(x.get("path") if isinstance(x, dict) else (x or "")).strip()
    ]
    allowed_raw = oc.get("allowed_files")
    strict_allowed = {str(x).strip() for x in allowed_raw if str(x).strip()} if isinstance(allowed_raw, list) and len(allowed_raw) > 0 else None
    fields_map = oc.get("fields") if isinstance(oc.get("fields"), dict) else {}
    report_spec = str(oc.get("report") or "")
    return {
        "raw": oc,
        "required_files": req_files,
        "strict_allowed": strict_allowed,
        "fields": fields_map,
        "report_spec": report_spec,
        "case_id": str(case_obj.get("case_id", "")),
    }


def _fmt_stat_val(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            return "null"
        if v == 0.0:
            return "0"
        return f"{v:.8g}"
    return str(v)


def _apply_eligibility_filter(rows: list[dict[str, Any]], elig_col: str | None) -> tuple[list[dict[str, Any]], int]:
    if not elig_col:
        return list(rows), 0
    kept = []
    excluded = 0
    for r in rows:
        raw_e = str(r.get(elig_col, "")).strip().lower()
        if raw_e in ("1", "1.0", "true", "yes"):
            kept.append(r)
        else:
            excluded += 1
    return kept, excluded


def _extract_stats_payload(
    primary_res: dict[str, Any] | None,
    req_stats_fields: list[str] | None,
    contrast: str = "A-B",
) -> dict[str, Any]:
    if not primary_res:
        return {}
    typ = primary_res.get("type")
    pr = primary_res.get("primary") or {}
    if typ == "group_comparison" and len(primary_res.get("levels") or []) == 2:
        lv_a, lv_b = primary_res["levels"][0], primary_res["levels"][1]
        gs = primary_res.get("group_summaries") or {}
        sa, sb = gs.get(lv_a) or {}, gs.get(lv_b) or {}
        sign = -1.0 if str(contrast).replace(" ", "").upper() == "B-A" else 1.0
        est = pr.get("estimate")
        if est is None and pr.get("mean_diff") is not None:
            est = pr.get("mean_diff")
        t_val = pr.get("statistic") if pr.get("method") in ("welch_t", "student_t") else pr.get("statistic")
        ci = pr.get("ci") if isinstance(pr.get("ci"), list) and len(pr.get("ci")) == 2 else [None, None]
        if sign < 0 and all(isinstance(x, (int, float)) for x in ci):
            ci_low, ci_high = -float(ci[1]), -float(ci[0])
        else:
            ci_low, ci_high = ci[0], ci[1]
        cd = pr.get("cohen_d")
        if cd is None and isinstance(pr.get("effect_size"), dict):
            cd = pr["effect_size"].get("estimate")
        diff_out = (sign * float(est)) if isinstance(est, (int, float)) else None
        t_out = (sign * float(t_val)) if isinstance(t_val, (int, float)) else None
        cd_out = (sign * float(cd)) if isinstance(cd, (int, float)) else None
        if diff_out == 0.0:
            diff_out = 0.0
        if t_out == 0.0:
            t_out = 0.0
        if cd_out == 0.0:
            cd_out = 0.0
        full = {
            "n_A": sa.get("n"),
            "n_B": sb.get("n"),
            "mean_A": sa.get("mean"),
            "mean_B": sb.get("mean"),
            "difference": diff_out,
            "t": t_out,
            "df": pr.get("df"),
            "p": pr.get("p_value"),
            "cohen_d": cd_out,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "method": pr.get("method"),
            "contrast": str(contrast).replace(" ", "") if str(contrast).strip() else f"{lv_a}-{lv_b}",
        }
        if req_stats_fields:
            return {k: full.get(k) for k in req_stats_fields}
        return {k: full[k] for k in ("n_A", "n_B", "mean_A", "mean_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high")}
    if typ == "group_comparison":
        eff = pr.get("effect_size") or {}
        full = {
            "method": pr.get("method"),
            "k": len(primary_res.get("levels") or []),
            "n_total": primary_res.get("n_used"),
            "stat": pr.get("statistic"),
            "p": pr.get("p_value"),
            "effect_name": eff.get("name"),
            "effect_size": eff.get("estimate"),
        }
        return {k: full.get(k) for k in req_stats_fields} if req_stats_fields else full
    return {k: pr.get(k) for k in (req_stats_fields or [])} if req_stats_fields else dict(pr)


def _build_strict_kv_report(stats_payload: dict[str, Any], req_fields: list[str] | None, primary_res: dict[str, Any] | None) -> str:
    """Zero-stray-number key = value report for strict numeric-provenance contracts."""
    lines: list[str] = ["# Statistical Analysis Report", "", "## Key Estimates", ""]
    keys = req_fields or list(stats_payload.keys())
    for k in keys:
        if k in stats_payload:
            lines.append(f"{k} = {_fmt_stat_val(stats_payload[k])}")
    lines.append("")
    pr = (primary_res or {}).get("primary") or {}
    if pr.get("zero_variance") or (stats_payload and "t" in stats_payload and stats_payload.get("t") is None):
        lines.append("Both groups exhibit zero within-group variance; inferential test statistics cannot be estimated and are reported as null.")
    else:
        lines.append("Inference was computed on eligible non-missing observations with raw-unit difference, degrees of freedom, effect size, and two-sided confidence interval.")
    lines.append("")
    lines.append("## Limitations")
    lines.append("- Statistical significance does not establish practical magnitude or causality; row independence is assumed unless documented.")
    lines.append("- Confidence intervals quantify uncertainty of the group mean estimate rather than individual observation ranges.")
    return "\n".join(lines) + "\n"


def extract_contract_requirements(case_obj: dict[str, Any]) -> dict[str, Any]:
    oc = case_obj.get("output_contract")
    if not isinstance(oc, dict):
        return {"required_keys": [], "required_files": [], "raw_contract": {}}
    schema_inner: dict[str, Any] = {}
    for sk in ("schema", "result_schema", "json_schema", "output_schema"):
        if isinstance(oc.get(sk), dict):
            schema_inner = oc[sk]
            break
    merged = {**oc, **schema_inner}
    req_keys: list[str] = []
    if isinstance(merged.get("required"), list):
        req_keys.extend(str(k) for k in merged["required"])
    if isinstance(merged.get("required_fields"), list):
        req_keys.extend(str(k) for k in merged["required_fields"])
    if isinstance(merged.get("properties"), dict):
        for k in merged["properties"].keys():
            if str(k) not in req_keys:
                req_keys.append(str(k))
    is_strict_mode = isinstance(oc.get("allowed_files"), list) and len(oc.get("allowed_files")) > 0
    skip_keys = (META_CONTRACT_KEYS | STRICT_CONTRACT_META_KEYS) if is_strict_mode else META_CONTRACT_KEYS
    for k, v in oc.items():
        if k in skip_keys:
            continue
        if isinstance(v, dict) and v.get("required") is False:
            continue
        if str(k) not in req_keys:
            req_keys.append(str(k))

    req_files: list[str] = []
    if isinstance(merged.get("required_files"), list):
        for entry in merged["required_files"]:
            if isinstance(entry, dict) and entry.get("required") is False:
                continue
            p = entry.get("path") if isinstance(entry, dict) else entry
            if isinstance(p, str) and p.strip():
                req_files.append(p.strip())
    for k, v in oc.items():
        if isinstance(v, dict) and v.get("type") == "path" and isinstance(v.get("value"), str):
            if v["value"] not in req_files:
                req_files.append(v["value"])
    # Dedupe preserving order
    uniq_keys = list(dict.fromkeys(req_keys))
    return {"required_keys": uniq_keys, "required_files": req_files, "raw_contract": oc}


def discover_inputs(input_dir: pathlib.Path, case_obj: dict[str, Any]) -> dict[str, Any]:
    tabular_files: list[dict[str, Any]] = []
    sqlite_dbs: list[dict[str, Any]] = []
    sql_files: list[dict[str, Any]] = []
    other_files: list[str] = []

    skip_names = {"case.json", "task.md", "resources.yaml", "capability_scope.json"}
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir).as_posix()
        ext = p.suffix.lower()
        if p.name in skip_names or rel.startswith("environment/"):
            continue
        if ext in (".csv", ".tsv"):
            cols, rows, meta = sc.read_delimited_file(p)
            tabular_files.append({
                "dataset_id": p.stem,
                "source_type": ext.lstrip("."),
                "path": str(p),
                "rel_path": rel,
                "sha256": meta["sha256"],
                "encoding": meta["encoding"],
                "delimiter": meta["delimiter"],
                "n_rows": len(rows),
                "columns": cols,
            })
        elif ext in (".json", ".jsonl"):
            try:
                cols, rows, meta = sc.read_json_table(p)
                if cols and rows:
                    tabular_files.append({
                        "dataset_id": p.stem,
                        "source_type": ext.lstrip("."),
                        "path": str(p),
                        "rel_path": rel,
                        "sha256": meta["sha256"],
                        "n_rows": len(rows),
                        "columns": cols,
                    })
                else:
                    other_files.append(rel)
            except Exception:
                other_files.append(rel)
        elif ext in (".db", ".sqlite", ".sqlite3"):
            try:
                sqlite_dbs.append(sc.inspect_sqlite_db(p))
            except Exception as exc:
                sqlite_dbs.append({"path": str(p), "error": str(exc), "tables": []})
        elif ext == ".sql":
            sql_files.append({"path": str(p), "rel_path": rel, "query": p.read_text(encoding="utf-8", errors="replace").strip()})
        else:
            other_files.append(rel)

    return {
        "input_dir": str(input_dir),
        "case_id": case_obj.get("case_id", "STAT_CASE"),
        "tabular_files": tabular_files,
        "sqlite_databases": sqlite_dbs,
        "sql_files": sql_files,
        "other_files": other_files,
        "output_contract": extract_contract_requirements(case_obj),
    }


def _load_all_datasets(inv: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    datasets: list[dict[str, Any]] = []
    sql_override = plan.get("sql")
    for tf in inv["tabular_files"]:
        p = pathlib.Path(tf["path"])
        if tf["source_type"] in ("csv", "tsv"):
            cols, rows, meta = sc.read_delimited_file(p)
        else:
            cols, rows, meta = sc.read_json_table(p)
        datasets.append({
            "dataset_id": tf["dataset_id"],
            "source_path": str(p),
            "source_type": tf["source_type"],
            "source_sha256": meta["sha256"],
            "query": None,
            "columns": cols,
            "rows": rows,
        })
    for db in inv["sqlite_databases"]:
        if db.get("error"):
            continue
        db_p = pathlib.Path(db["path"])
        if sql_override:
            cols, rows, q = sc.read_sqlite_table_or_query(db_p, query=str(sql_override))
            datasets.append({
                "dataset_id": f"{db_p.stem}__query",
                "source_path": str(db_p),
                "source_type": "sqlite_query",
                "source_sha256": db["sha256"],
                "query": q,
                "columns": cols,
                "rows": rows,
            })
        elif inv["sql_files"]:
            for sf in inv["sql_files"]:
                try:
                    cols, rows, q = sc.read_sqlite_table_or_query(db_p, query=sf["query"])
                    datasets.append({
                        "dataset_id": f"{db_p.stem}__{pathlib.Path(sf['path']).stem}",
                        "source_path": str(db_p),
                        "source_type": "sqlite_query",
                        "source_sha256": db["sha256"],
                        "query": q,
                        "columns": cols,
                        "rows": rows,
                    })
                except Exception:
                    pass
        for tb in db.get("tables", []):
            cols, rows, q = sc.read_sqlite_table_or_query(db_p, table=tb["name"])
            datasets.append({
                "dataset_id": tb["name"],
                "source_path": str(db_p),
                "source_type": "sqlite_table",
                "source_sha256": db["sha256"],
                "query": q,
                "table_schema": tb["columns"],
                "columns": cols,
                "rows": rows,
            })
        # When no explicit SQL was given and >=2 tables share a single join key (e.g. sid/id),
        # synthesize a read-only INNER JOIN dataset ahead of raw single tables for unified analysis.
        tbs = db.get("tables", [])
        if not sql_override and not inv["sql_files"] and len(tbs) >= 2:
            t1, t2 = tbs[0], tbs[1]
            c1 = [c["name"] for c in t1.get("columns", [])]
            c2 = [c["name"] for c in t2.get("columns", [])]
            shared = [c for c in c1 if c in c2]
            key_pref = next((c for c in shared if c.lower() in ("sid", "id", "subject_id", "sample_id", "patient_id", "record_id")), shared[0] if len(shared) == 1 else None)
            if key_pref:
                sel_parts = [f'a."{c}" AS "{c}"' for c in c1] + [f'b."{c}" AS "{c}"' for c in c2 if c != key_pref]
                join_q = f'SELECT {", ".join(sel_parts)} FROM "{t1["name"]}" a INNER JOIN "{t2["name"]}" b ON a."{key_pref}" = b."{key_pref}"'
                try:
                    jcols, jrows, jq = sc.read_sqlite_table_or_query(db_p, query=join_q)
                    if jcols and jrows:
                        datasets.insert(0, {
                            "dataset_id": f"{t1['name']}_join_{t2['name']}",
                            "source_path": str(db_p),
                            "source_type": "sqlite_query",
                            "source_sha256": db["sha256"],
                            "query": jq,
                            "columns": jcols,
                            "rows": jrows,
                        })
                except Exception:
                    pass
    return datasets


def _write_csv(path: pathlib.Path, cols: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow(["" if r.get(c) is None else r.get(c) for c in cols])


def _apply_dup_policy(cols: list[str], rows: list[dict[str, Any]], policy: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if policy not in ("drop_exact", "exclude_exact_rows"):
        return list(rows), []
    seen = set()
    kept = []
    dropped = []
    for idx, r in enumerate(rows, 1):
        sig = tuple("" if sc.is_missing(r.get(c)) else str(r.get(c)).strip() for c in cols)
        if sig in seen:
            dropped.append({"row_index": idx, "reason": policy})
        else:
            seen.add(sig)
            kept.append(r)
    return kept, dropped


def _resolve_col(cols: list[str], wanted: str) -> str:
    if wanted in cols:
        return wanted
    low = wanted.strip().lower()
    for c in cols:
        if c.strip().lower() == low:
            return c
    compact = re.sub(r"[^a-z0-9]", "", low)
    for c in cols:
        if re.sub(r"[^a-z0-9]", "", c.lower()) == compact:
            return c
    raise KeyError(f"Column {wanted!r} not found in {cols}")


def _compile_case_plan(case_obj: dict[str, Any], explicit_plan: dict[str, Any] | None) -> tuple[dict[str, Any], str]:
    if explicit_plan is not None:
        return explicit_plan, "explicit_plan_file"
    raw = case_obj.get("analysis_plan") or case_obj.get("analysisPlan")
    if not raw and isinstance(case_obj.get("plan"), dict):
        raw = case_obj["plan"]
    if isinstance(raw, dict):
        return raw, "case_json_analysis_plan"
    if isinstance(raw, list):
        return {"analyses": raw}, "case_json_analysis_plan"
    return {}, "auto_exploratory"


def _normalize_ops(plan: dict[str, Any]) -> list[dict[str, Any]]:
    raw_ops = plan.get("analyses") or plan.get("questions") or plan.get("operations") or []
    out = []
    method_aliases = {"welch_t", "student_t", "mann_whitney", "anova", "welch_anova", "kruskal", "paired_t", "wilcoxon", "pearson", "spearman", "chi_square", "fisher", "ols", "ols_simple"}
    for i, op in enumerate(raw_ops, 1):
        if not isinstance(op, dict):
            continue
        item = dict(op)
        item.setdefault("id", f"A{i:02d}")
        t = str(item.get("type") or item.get("kind") or item.get("test") or "").strip().lower()
        if t in ("group_compare", "group_comparison", "groups", "compare"):
            item["type"] = "group_comparison"
        elif t in ("welch_t", "student_t", "mann_whitney", "anova", "welch_anova", "kruskal"):
            item["type"] = "group_comparison"
            item.setdefault("method", t)
        elif t in ("paired", "paired_comparison", "paired_t", "wilcoxon"):
            item["type"] = "paired_comparison"
            if t in ("paired_t", "wilcoxon"):
                item.setdefault("method", t)
        elif t in ("correlation", "corr", "pearson", "spearman"):
            item["type"] = "correlation"
            if t in ("pearson", "spearman"):
                item.setdefault("method", t)
        elif t in ("categorical", "categorical_association", "contingency", "chi_square", "fisher"):
            item["type"] = "categorical_association"
            if t in ("chi_square", "fisher"):
                item.setdefault("method", t)
        elif t in ("ols", "ols_simple", "regression", "linear_regression"):
            item["type"] = "ols"
        elif t in ("describe", "descriptive"):
            item["type"] = "describe"
        else:
            item["type"] = t or "describe"
        out.append(item)
    return out


def _pick_dataset(datasets: list[dict[str, Any]], spec_ds: str | None) -> dict[str, Any]:
    if not datasets:
        raise ValueError("No datasets discovered")
    if not spec_ds:
        if len(datasets) == 1:
            return datasets[0]
        # Prefer first non-empty primary table
        return datasets[0]
    wanted = str(spec_ds).strip().lower()
    for ds in datasets:
        if ds["dataset_id"].lower() == wanted or pathlib.Path(ds["source_path"]).name.lower() == wanted:
            return ds
    raise ValueError(f"Requested dataset {spec_ds!r} not found among {[d['dataset_id'] for d in datasets]}")


def _auto_exploratory_ops(ds: dict[str, Any], profiles: dict[str, dict[str, Any]], preferred_2g_method: str = "auto") -> list[dict[str, Any]]:
    cols = ds["columns"]
    skip_id_elig = {"eligible", "included", "is_eligible", "sid", "id", "subject_id", "sample_id", "patient_id", "record_id"}
    cat_cols = [c for c in cols if c.lower() not in skip_id_elig and profiles[c]["role"] in ("categorical", "categorical_coded") and 2 <= profiles[c]["n_unique"] <= 10]
    num_cols = [
        c for c in cols
        if c.lower() not in skip_id_elig
        and profiles[c]["role"] == "numeric"
        and profiles[c]["n_numeric_parsed"] >= 4
        and profiles[c]["n_unique"] >= 2
    ]
    # Also allow constant numeric outcomes ONLY if no non-constant numeric column exists (e.g. zero-variance test)
    if not num_cols:
        num_cols = [c for c in cols if c.lower() not in skip_id_elig and profiles[c]["role"] == "numeric" and profiles[c]["n_numeric_parsed"] >= 4]
    # Prioritize outcome-like columns first
    num_cols.sort(key=lambda c: (0 if any(h in c.lower() for h in ("response", "outcome", "yield", "score", "strength", "value", "rate", "target")) else 1, cols.index(c)))
    ops: list[dict[str, Any]] = []
    idx = 1
    # 1. Group comparisons (categorical x top numeric outcomes, capped cleanly)
    for gc in cat_cols[:2]:
        for oc in num_cols[:6]:
            ops.append({"id": f"G{idx:02d}", "type": "group_comparison", "dataset": ds["dataset_id"], "group": gc, "outcome": oc, "method": preferred_2g_method})
            idx += 1
    # 2. Target-like OLS & correlations
    target_col = None
    for nc in reversed(num_cols):
        if any(k in nc.lower() for k in ("strength", "target", "outcome", "score", "yield", "response", "conc", "compressive", "value", "rate", "y")):
            target_col = nc
            break
    if target_col is None and len(num_cols) >= 2 and not cat_cols:
        target_col = num_cols[-1]
    if target_col is not None:
        preds = [c for c in num_cols if c != target_col][:8]
        if preds:
            ops.append({"id": f"M{idx:02d}", "type": "ols", "dataset": ds["dataset_id"], "target": target_col, "predictors": preds})
            idx += 1
        for pc in preds[:6]:
            ops.append({"id": f"C{idx:02d}", "type": "correlation", "dataset": ds["dataset_id"], "x": pc, "y": target_col, "method": "auto"})
            idx += 1
    elif len(num_cols) >= 2:
        # Top numeric pairs
        pairs_added = 0
        for i in range(min(4, len(num_cols))):
            for j in range(i + 1, min(4, len(num_cols))):
                ops.append({"id": f"C{idx:02d}", "type": "correlation", "dataset": ds["dataset_id"], "x": num_cols[i], "y": num_cols[j], "method": "auto"})
                idx += 1
                pairs_added += 1
                if pairs_added >= 6:
                    break
            if pairs_added >= 6:
                break
    # 3. Categorical association if >=2 categorical cols
    if len(cat_cols) >= 2:
        ops.append({"id": f"X{idx:02d}", "type": "categorical_association", "dataset": ds["dataset_id"], "x": cat_cols[0], "y": cat_cols[1], "method": "auto"})
    return ops


def _build_report_md(cid: str, mode: str, ds_reports: list[dict[str, Any]], results: list[dict[str, Any]], figures: list[dict[str, Any]], warnings: list[str]) -> str:
    lines = [
        f"# Statistical Analysis & Interpretation Report — `{cid}`",
        "",
        f"- **Analysis Mode**: `{mode}` (`auto_exploratory` findings are exploratory; confirmatory claims require predeclared plans)",
        f"- **Engine**: `statistical-analysis-interpreter v{sc.ENGINE_VERSION}`",
        "",
        "## 1. Executive Summary & Guarded Interpretation",
        "",
    ]
    if not results:
        lines.append("- No inferential comparisons were executed (descriptive audit only).")
    else:
        for res in results:
            aid = res.get("id", "")
            typ = res.get("type", "")
            pr = res.get("primary") or {}
            p_val = pr.get("p_value")
            p_adj = res.get("p_holm")
            p_str = f"{p_val:.4g}" if isinstance(p_val, (int, float)) else "NA"
            padj_str = f", p_holm={p_adj:.4g}" if isinstance(p_adj, (int, float)) else ""
            if typ == "group_comparison":
                eff = pr.get("effect_size") or {}
                if pr.get("zero_variance"):
                    lines.append(f"- **{aid}** (`{res.get('outcome')} ~ {res.get('group')}`, method=`{pr.get('method')}`, n={res.get('n_used')}): zero within-group variance; inferential statistics reported as `null` (diff={pr.get('estimate')}).")
                else:
                    lines.append(
                        f"- **{aid}** (`{res.get('outcome')} ~ {res.get('group')}`, method=`{pr.get('method')}`, n={res.get('n_used')}, excluded={res.get('n_excluded')}): "
                        f"stat={pr.get('statistic')}, p={p_str}{padj_str}, {eff.get('name')}={eff.get('estimate')}, est={pr.get('estimate')}, CI={pr.get('ci')}."
                    )
            elif typ == "ols":
                lines.append(
                    f"- **{aid}** (OLS `{res.get('target')} ~ {', '.join(res.get('predictors', []))}`, n={res.get('n_used')}): "
                    f"R²={pr.get('r_squared')}, adj-R²={pr.get('adj_r_squared')}, F={pr.get('f_statistic')}, p={p_str}; "
                    f"Cook's D > 4/n flagged={(res.get('diagnostics') or {}).get('influential_count')}, RESET-2 p={(res.get('diagnostics') or {}).get('ramsey_reset2_p')}."
                )
            elif typ == "correlation":
                lines.append(
                    f"- **{aid}** (`{pr.get('method')}` `{res.get('x')}` vs `{res.get('y')}`, n={res.get('n_used')}): "
                    f"r/rho={pr.get('estimate')}, 95% CI={pr.get('ci')}, p={p_str}{padj_str} ({pr.get('meaning')})."
                )
            elif typ == "paired_comparison":
                lines.append(
                    f"- **{aid}** (`{pr.get('method')}` `{res.get('direction')}`, n_pairs={res.get('n_pairs')}): "
                    f"est={pr.get('estimate')}, CI={pr.get('ci')}, p={p_str}{padj_str}."
                )
            elif typ == "categorical_association":
                lines.append(
                    f"- **{aid}** (`{pr.get('method')}` `{res.get('x')} x {res.get('y')}`, n={res.get('n_used')}): p={p_str}{padj_str}."
                )

    lines += [
        "",
        "> **Interpretation Boundaries**: Statistical significance (p < alpha) is evidence against the null model, NOT proof of causation or practical importance; non-significance is NOT proof of equivalence; a 95% CI for a mean is NOT a 95% prediction range for individuals; rank tests assess stochastic ordering, not automatically medians.",
        "",
        "## 2. Seven-Dimension Data Quality & Provenance Audit",
        "",
    ]
    for dr in ds_reports:
        aud = dr["audit"]
        lines += [
            f"### Dataset `{dr['dataset_id']}` (`{dr['source_type']}`, rows={aud['n_rows']}, cols={aud['n_cols']})",
            f"- **Source SHA-256**: `{dr['source_sha256']}`" + (f" | **Read-only SQL**: `{dr['query']}`" if dr.get("query") else ""),
            f"- **Missing cells**: `{aud['missing']['total_cells']}` (never filled with zero)",
            f"- **Invalid numeric strings**: `{aud['invalid_numeric']['total_cells']}`",
            f"- **Exact duplicate groups**: `{aud['exact_duplicates']['duplicate_group_count']}` (extra rows=`{aud['exact_duplicates']['extra_duplicate_rows']}`, policy=`{dr['duplicate_policy']}`)",
            f"- **Outlier flags (Tukey 1.5xIQR / Mod-Z >= 3.5, retained)**: `{sum(v.get('tukey_count', 0) for v in aud['outliers'].values())}` Tukey flags across numeric columns",
            "",
        ]
    if figures:
        lines += ["## 3. Reproducible Figures", ""]
        for fg in figures:
            lines.append(f"- `{fg['rel_path']}` (data_hash=`{fg['data_hash'][:16]}`)")
    if warnings:
        lines += ["", "## 4. Limitations & Uncertainty", ""] + [f"- {w}" for w in warnings]
    return "\n".join(lines) + "\n"


def _auto_map_contract_fields(canonical: dict[str, Any], req_keys: list[str], out_dir: pathlib.Path) -> tuple[dict[str, Any], list[str], list[str]]:
    primary_ds = canonical["datasets"][0] if canonical["datasets"] else {}
    primary_res = canonical["results"][0] if canonical["results"] else {}
    pr = primary_res.get("primary") or {}
    artifacts = canonical.get("artifacts") or {}

    auto_pool: dict[str, Any] = {
        "case_id": canonical["case_id"],
        "status": canonical["status"],
        "n_rows": primary_ds.get("rows_in_primary_view"),
        "row_count": primary_ds.get("rows_in_primary_view"),
        "variables": primary_ds.get("columns"),
        "columns": primary_ds.get("columns"),
        "descriptives": primary_ds.get("descriptives"),
        "summary_statistics": primary_ds.get("descriptives"),
        "audit": primary_ds.get("audit"),
        "data_quality": primary_ds.get("audit"),
        "assumptions": [r.get("assumptions") for r in canonical["results"] if r.get("assumptions")],
        "key_findings": canonical["primary_results"],
        "results": canonical["results"],
        "p_value": pr.get("p_value"),
        "primary_p_value": pr.get("p_value"),
        "effect_size": pr.get("effect_size"),
        "confidence_interval": pr.get("ci"),
        "cleaned_data": artifacts.get("cleaned_csv"),
        "cleaned_table": artifacts.get("cleaned_csv"),
        "report": artifacts.get("report_md"),
        "report_path": artifacts.get("report_md"),
        "figures": [f["rel_path"] for f in canonical.get("figures", [])],
        "outputs": artifacts,
        "artifacts": artifacts,
        "sources": canonical.get("sources"),
        "uncertainty": canonical.get("uncertainty"),
        "limitations": canonical.get("uncertainty"),
        "change_record": canonical.get("change_record"),
    }

    mapped: list[str] = []
    needs_agent: list[str] = []
    for k in req_keys:
        if k in canonical and canonical[k] is not None:
            continue
        if k in auto_pool and auto_pool[k] is not None:
            canonical[k] = auto_pool[k]
            mapped.append(k)
        else:
            needs_agent.append(k)
    return canonical, mapped, needs_agent


def cmd_inspect(args: argparse.Namespace) -> int:
    input_dir = pathlib.Path(args.input).resolve()
    case_p = pathlib.Path(args.case).resolve() if args.case else (input_dir / "case.json")
    case_obj = sc.read_json_strict(case_p) if case_p.is_file() else {}
    inv = discover_inputs(input_dir, case_obj)
    if args.out:
        sc.write_json_lf(pathlib.Path(args.out), inv)
    print(f"INSPECT OK: case_id={inv['case_id']} tabular={len(inv['tabular_files'])} sqlite={len(inv['sqlite_databases'])} sql={len(inv['sql_files'])}")
    for tf in inv["tabular_files"]:
        print(f"  table[{tf['dataset_id']}]: {tf['rel_path']} ({tf['n_rows']} rows, {len(tf['columns'])} cols: {tf['columns'][:8]})")
    for db in inv["sqlite_databases"]:
        print(f"  sqlite: {pathlib.Path(db['path']).name} tables={[t['name'] + '(' + str(t['row_count']) + ')' for t in db.get('tables', [])]}")
    print(f"  contract required_keys={inv['output_contract']['required_keys']} required_files={inv['output_contract']['required_files']}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    input_dir = pathlib.Path(args.input).resolve()
    out_dir = pathlib.Path(args.out).resolve()
    work_dir = pathlib.Path(args.work).resolve() if getattr(args, "work", "") else (out_dir.parent / "work").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_p = pathlib.Path(args.case).resolve() if args.case else (input_dir / "case.json")
    case_obj = sc.read_json_strict(case_p) if case_p.is_file() else {}
    cid = str(case_obj.get("case_id", "STAT_CASE"))

    explicit_plan = sc.read_json_strict(pathlib.Path(args.plan)) if args.plan else None
    plan, plan_source = _compile_case_plan(case_obj, explicit_plan)
    policy = _contract_policy(case_obj)
    strict_allowed = policy["strict_allowed"]
    audit_dir = work_dir / "audit_artifacts"

    def _route(rel_name: str) -> pathlib.Path:
        if strict_allowed is None or rel_name in strict_allowed:
            return out_dir / rel_name
        return audit_dir / rel_name

    alpha = float(plan.get("alpha", args.alpha))
    seed = int(plan.get("seed", args.seed))
    cleaning_cfg = plan.get("cleaning") if isinstance(plan.get("cleaning"), dict) else {}
    global_dup_policy = str(cleaning_cfg.get("duplicate_policy", "retain"))
    custom_sentinels = list(plan.get("sentinels") or cleaning_cfg.get("sentinels") or [])
    # Also auto-detect eligibility column when present and numeric/bool 0/1 flags exist
    elig_col_plan = plan.get("eligibility_column") or cleaning_cfg.get("eligibility_column")
    contrast_pref = str(plan.get("contrast") or "A-B")
    if case_obj.get("task") and not plan.get("contrast"):
        tl = str(case_obj["task"]).lower()
        if "b 减 a" in tl or "b-a" in tl or "b − a" in tl or "b minus a" in tl:
            contrast_pref = "B-A"
    if case_obj.get("task") and not plan.get("sentinels"):
        for tok in re.findall(r"-\d+(?:\.\d+)?", str(case_obj["task"])):
            if tok in ("-999", "-9999", "-99") and tok not in custom_sentinels:
                custom_sentinels.append(tok)

    inv = discover_inputs(input_dir, case_obj)
    datasets = _load_all_datasets(inv, plan)
    if not datasets:
        err_res = {
            "case_id": cid, "status": "insufficient_evidence",
            "sources": [], "uncertainty": ["No readable tabular CSV/TSV/JSON/SQLite datasets found under input_dir."],
            "change_record": [], "artifacts": {},
        }
        if strict_allowed is None or "result.json" in strict_allowed:
            sc.write_json_lf(out_dir / "result.json", err_res)
        else:
            sc.write_json_lf(audit_dir / "result.json", err_res)
        print("ANALYZE PARTIAL: no datasets found")
        return 0

    with sc.use_sentinels(custom_sentinels):
        ds_reports: list[dict[str, Any]] = []
        ds_runtime: dict[str, dict[str, Any]] = {}
        warnings: list[str] = []
        change_records: list[dict[str, Any]] = []
        all_desc_rows: list[dict[str, Any]] = []

        for idx, ds in enumerate(datasets):
            ds_id = ds["dataset_id"]
            cols, raw_rows = ds["columns"], ds["rows"]
            # Save unmodified raw snapshot of primary dataset
            if idx == 0:
                _write_csv(_route("raw_snapshot.csv"), cols, raw_rows)

            # Audit original raw table first so derived columns do not inflate raw missing/duplicate ledgers
            profiles_orig = sc.classify_columns(cols, raw_rows, plan.get("column_roles"))
            audit_raw, row_flags, _ = sc.audit_table(cols, raw_rows, profiles_orig, alpha=alpha)

            # Apply optional eligibility filter declared in plan
            elig_col = None
            if elig_col_plan and elig_col_plan in cols:
                elig_col = elig_col_plan
            elif not elig_col_plan and "eligible" in cols:
                e_vals = {str(r.get("eligible", "")).strip().lower() for r in raw_rows}
                if e_vals and e_vals <= {"0", "1", "0.0", "1.0", "true", "false", "yes", "no", ""}:
                    elig_col = "eligible"
            rows_elig, n_ineligible = _apply_eligibility_filter(raw_rows, elig_col)
            if n_ineligible:
                change_records.append({"dataset": ds_id, "action": "eligibility_filter", "column": elig_col, "excluded_count": n_ineligible})

            # Apply derive block if declared
            derive_specs = plan.get("derive") if isinstance(plan.get("derive"), list) else []
            cols_d, rows_d, derive_audit = sc.apply_derivations(cols, rows_elig, derive_specs)
            if derive_audit:
                change_records.append({"dataset": ds_id, "action": "derive", "columns": derive_audit})

            ds_override = (plan.get("datasets") or {}).get(ds_id, {}) if isinstance(plan.get("datasets"), dict) else {}
            dup_policy = str(ds_override.get("duplicate_policy", global_dup_policy))

            rows_view, dropped_dups = _apply_dup_policy(cols, rows_d, dup_policy)
            if dropped_dups:
                change_records.append({"dataset": ds_id, "action": dup_policy, "dropped_count": len(dropped_dups), "rows_sample": [d["row_index"] for d in dropped_dups[:25]]})
            profiles_view = sc.classify_columns(cols_d, rows_view, plan.get("column_roles"))
            _, _, desc_view = sc.audit_table(cols_d, rows_view, profiles_view, alpha=alpha)

            # Canonicalized cleaned table (numeric strings normalized, missing blank; never zero-filled!)
            cleaned_rows = []
            for r in rows_view:
                cr = {}
                for c in cols_d:
                    if profiles_view[c]["role"] == "numeric":
                        v, st = sc.parse_number(r.get(c))
                        cr[c] = v if st == "ok" else None
                    else:
                        cr[c] = None if sc.is_missing(r.get(c)) else str(r.get(c)).strip()
                cleaned_rows.append(cr)

            clean_name = "cleaned.csv" if idx == 0 else f"cleaned_{re.sub(r'[^A-Za-z0-9_]+', '_', ds_id)}.csv"
            rq_name = "row_quality.csv" if idx == 0 else f"row_quality_{re.sub(r'[^A-Za-z0-9_]+', '_', ds_id)}.csv"
            _write_csv(_route(clean_name), cols_d, cleaned_rows)
            _write_csv(
                _route(rq_name),
                ["row_index", "missing_cols", "invalid_numeric_cols", "is_exact_duplicate", "outlier_cols"],
                [
                    {
                        "row_index": rf["row_index"],
                        "missing_cols": ";".join(rf["missing_cols"]),
                        "invalid_numeric_cols": ";".join(rf["invalid_numeric_cols"]),
                        "is_exact_duplicate": rf["is_exact_duplicate"],
                        "outlier_cols": ";".join(rf["outlier_cols"]),
                    }
                    for rf in row_flags
                ],
            )

            for cname, dval in desc_view.items():
                if "mean" in dval:
                    all_desc_rows.append({
                        "dataset": ds_id, "column": cname, "n": dval["n"], "n_missing": dval.get("n_missing", 0),
                        "n_invalid": dval.get("n_invalid_numeric", 0), "mean": dval["mean"], "sd": dval["sd"],
                        "median": dval["median"], "q1": dval["q1"], "q3": dval["q3"], "iqr": dval["iqr"],
                        "ci_low": dval["mean_ci"][0], "ci_high": dval["mean_ci"][1],
                    })

            rec = {
                "dataset_id": ds_id,
                "source_path": ds["source_path"],
                "source_type": ds["source_type"],
                "source_sha256": ds["source_sha256"],
                "query": ds.get("query"),
                "columns": cols_d,
                "column_profiles": profiles_view,
                "rows_raw": len(raw_rows),
                "rows_in_primary_view": len(rows_view),
                "eligibility_column": elig_col,
                "ineligible_excluded": n_ineligible,
                "duplicate_policy": dup_policy,
                "derived_columns": derive_audit,
                "audit": audit_raw,
                "descriptives": desc_view,
                "cleaned_csv": clean_name,
                "row_quality_csv": rq_name,
            }
            ds_reports.append(rec)
            ds_runtime[ds_id] = {**ds, "columns": cols_d, "rows": rows_view, "rows_raw": rows_elig, "profiles": profiles_view, "audit": audit_raw}

        if all_desc_rows:
            _write_csv(_route("descriptives.csv"), list(all_desc_rows[0].keys()), all_desc_rows)

        # Compile operations
        ops = _normalize_ops(plan)
        if not ops:
            plan_source = "auto_exploratory"
            pref_m = "auto"
            task_txt = str(case_obj.get("task") or "").lower()
            if "welch" in task_txt:
                pref_m = "welch_t"
            elif "student" in task_txt:
                pref_m = "student_t"
            elif "mann-whitney" in task_txt or "mann whitney" in task_txt:
                pref_m = "mann_whitney"
            primary_ds_obj = ds_runtime[ds_reports[0]["dataset_id"]]
            # Only pass preferred 2-group method if primary grouping column has 2 levels
            _g_cand = [c for c in primary_ds_obj["columns"] if c.lower() not in ("eligible", "included", "is_eligible", "sid", "id") and primary_ds_obj["profiles"][c]["role"] in ("categorical", "categorical_coded")]
            if _g_cand and primary_ds_obj["profiles"][_g_cand[0]]["n_unique"] != 2:
                pref_m = "auto"
            ops = _auto_exploratory_ops(primary_ds_obj, primary_ds_obj["profiles"], preferred_2g_method=pref_m)

        results: list[dict[str, Any]] = []
        figures: list[dict[str, Any]] = []
        posthoc_rows: list[dict[str, Any]] = []
        assumptions_dump: list[dict[str, Any]] = []

        for op in ops:
            aid = op["id"]
            typ = op["type"]
            try:
                ds_obj = _pick_dataset(list(ds_runtime.values()), op.get("dataset"))
                cols_d = ds_obj["columns"]
                rows_v = ds_obj["rows"]
                has_dups = ds_obj["audit"]["exact_duplicates"]["extra_duplicate_rows"] > 0
                rows_dedup = None
                if has_dups and ds_obj["rows"] is not None:
                    rows_dedup, _ = _apply_dup_policy(cols_d, ds_obj["rows_raw"], "drop_exact")

                if typ == "group_comparison":
                    gc = _resolve_col(cols_d, str(op.get("group") or op.get("group_col") or ""))
                    oc = _resolve_col(cols_d, str(op.get("outcome") or op.get("value") or op.get("y") or ""))
                    res = sc.run_group_comparison(rows_v, oc, gc, method=str(op.get("method", "auto")), group_order=op.get("group_order") or plan.get("group_order"), alpha=alpha, seed=seed)
                    if has_dups and rows_dedup is not None and len(rows_dedup) != len(rows_v):
                        res_dd = sc.run_group_comparison(rows_dedup, oc, gc, method=res["method_selection"]["primary"], group_order=op.get("group_order"), alpha=alpha, seed=seed)
                        res["duplicate_sensitivity"] = {"n_used_dedup": res_dd.get("n_used"), "primary_dedup": res_dd.get("primary")}
                    if len(figures) < 4 and res.get("status") == "ok":
                        fg_name = f"group_{re.sub(r'[^A-Za-z0-9_]+', '_', aid)}_{re.sub(r'[^A-Za-z0-9_]+', '_', oc)}.svg"
                        fg_rel = f"figures/{fg_name}"
                        fg = sc.render_group_svg(_route(fg_rel), f"{oc} by {gc}", oc, gc, res["group_summaries"], res["levels"])
                        if fg.get("written"):
                            figures.append({"id": aid, "rel_path": fg_rel, "data_hash": fg["data_hash"]})
                    for ph in res.get("posthoc", []):
                        posthoc_rows.append({"analysis_id": aid, "outcome": oc, "group": gc, **ph})
                elif typ == "paired_comparison":
                    pair = op.get("columns") or [op.get("col1"), op.get("col2")]
                    c1, c2 = _resolve_col(cols_d, str(pair[0])), _resolve_col(cols_d, str(pair[1]))
                    res = sc.run_paired_comparison(rows_v, c1, c2, method=str(op.get("method", "auto")), alpha=alpha)
                elif typ == "correlation":
                    xc, yc = _resolve_col(cols_d, str(op.get("x") or "")), _resolve_col(cols_d, str(op.get("y") or ""))
                    res = sc.run_correlation(rows_v, xc, yc, method=str(op.get("method", "auto")), alpha=alpha)
                    if len(figures) < 4 and res.get("status") == "ok":
                        xs, ys = [], []
                        for r in rows_v:
                            vx, sx = sc.parse_number(r.get(xc))
                            vy, sy = sc.parse_number(r.get(yc))
                            if sx == "ok" and sy == "ok" and vx is not None and vy is not None:
                                xs.append(vx); ys.append(vy)
                        fg_name = f"scatter_{re.sub(r'[^A-Za-z0-9_]+', '_', aid)}.svg"
                        fg_rel = f"figures/{fg_name}"
                        fg = sc.render_scatter_svg(_route(fg_rel), f"{yc} vs {xc}", xc, yc, xs, ys)
                        if fg.get("written"):
                            figures.append({"id": aid, "rel_path": fg_rel, "data_hash": fg["data_hash"]})
                elif typ == "categorical_association":
                    xc, yc = _resolve_col(cols_d, str(op.get("x") or "")), _resolve_col(cols_d, str(op.get("y") or ""))
                    res = sc.run_categorical_association(rows_v, xc, yc, method=str(op.get("method", "auto")))
                elif typ == "ols":
                    tc = _resolve_col(cols_d, str(op.get("target") or op.get("y") or ""))
                    preds = [_resolve_col(cols_d, str(p)) for p in (op.get("predictors") or op.get("x") or [])]
                    res = sc.run_ols(rows_v, tc, preds, alpha=alpha)
                    if has_dups and rows_dedup is not None and len(rows_dedup) != len(rows_v):
                        res_dd = sc.run_ols(rows_dedup, tc, preds, alpha=alpha)
                        res["duplicate_sensitivity"] = {"n_used_dedup": res_dd.get("n_used"), "r_squared_dedup": (res_dd.get("primary") or {}).get("r_squared")}
                else:
                    res = {"type": "describe", "dataset": ds_obj["dataset_id"], "status": "ok"}

                res["id"] = aid
                res["dataset"] = ds_obj["dataset_id"]
                if op.get("question"):
                    res["question"] = op["question"]
                if res.get("assumptions"):
                    assumptions_dump.append({"id": aid, "type": typ, "assumptions": res["assumptions"]})
                results.append(res)
            except Exception as exc:
                warnings.append(f"Operation {aid} ({typ}) failed: {exc}")
                results.append({"id": aid, "type": typ, "status": "error", "error": str(exc)})

    # Family-wise Holm adjustment across group comparisons and across correlations separately
    for fam_type in ("group_comparison", "correlation"):
        fam_idx = [i for i, r in enumerate(results) if r.get("type") == fam_type and isinstance((r.get("primary") or {}).get("p_value"), (int, float))]
        if len(fam_idx) >= 2:
            raw_ps = [results[i]["primary"]["p_value"] for i in fam_idx]
            adj_ps = sc.holm_adjust(raw_ps)
            fam_name = f"{fam_type}_family (m={len(fam_idx)})"
            for i, pa in zip(fam_idx, adj_ps):
                results[i]["p_holm"] = pa
                results[i]["multiple_testing"] = {"method": "holm", "family": fam_name, "m": len(fam_idx), "p_raw": results[i]["primary"]["p_value"], "p_adjusted": pa}

    if posthoc_rows:
        _write_csv(_route("posthoc.csv"), ["analysis_id", "outcome", "group", "contrast", "direction", "method", "estimate", "p_raw", "p_holm", "family"], posthoc_rows)
    sc.write_json_lf(_route("assumptions.json"), assumptions_dump)

    # Compact primary results summary
    primary_results = []
    for r in results:
        pr = r.get("primary") or {}
        primary_results.append({
            "id": r.get("id"), "type": r.get("type"), "dataset": r.get("dataset"),
            "status": r.get("status"), "method": pr.get("method"),
            "estimate": pr.get("estimate", pr.get("r_squared")), "ci": pr.get("ci"),
            "p_value": pr.get("p_value"), "p_holm": r.get("p_holm"),
            "effect_size": pr.get("effect_size"),
        })

    # Optional strict stats.json emission (when required by output_contract or explicit fields)
    need_stats_json = (
        bool(policy["fields"].get("stats.json"))
        or "stats.json" in policy["required_files"]
        or (strict_allowed is not None and "stats.json" in strict_allowed)
    )
    need_kv_report = bool(policy["fields"].get("stats.json")) or ("key = value" in policy["report_spec"])
    stats_payload: dict[str, Any] = {}
    if need_stats_json or need_kv_report:
        req_sf = policy["fields"].get("stats.json") if isinstance(policy["fields"].get("stats.json"), list) else None
        primary_for_stats = next((r for r in results if r.get("type") == "group_comparison"), results[0] if results else None)
        stats_payload = _extract_stats_payload(primary_for_stats, req_sf, contrast=contrast_pref)
        sc.write_json_lf(_route("stats.json"), stats_payload)

    artifacts = {
        "result_json": "result.json",
        "analysis_evidence_json": "analysis_evidence.json",
        "report_md": "report.md",
        "cleaned_csv": ds_reports[0]["cleaned_csv"],
        "row_quality_csv": ds_reports[0]["row_quality_csv"],
        "raw_snapshot_csv": "raw_snapshot.csv",
        "descriptives_csv": "descriptives.csv" if all_desc_rows else None,
        "posthoc_csv": "posthoc.csv" if posthoc_rows else None,
        "assumptions_json": "assumptions.json",
        "run_json": "run.json",
        "reproduce_py": "reproduce.py",
        "stats_json": "stats.json" if need_stats_json else None,
        "figures": [f["rel_path"] for f in figures],
    }

    if need_kv_report:
        primary_for_stats = next((r for r in results if r.get("type") == "group_comparison"), results[0] if results else None)
        req_sf = policy["fields"].get("stats.json") if isinstance(policy["fields"].get("stats.json"), list) else None
        report_md = _build_strict_kv_report(stats_payload, req_sf, primary_for_stats)
    else:
        report_md = _build_report_md(cid, plan_source, ds_reports, results, figures, warnings)
    sc.write_text_lf(_route("report.md"), report_md)

    overall_status = "ok"
    if any(r.get("status") in ("error", "insufficient_evidence", "rejected_inapplicable", "partial") for r in results):
        overall_status = "partial"

    canonical: dict[str, Any] = {
        "case_id": cid,
        "status": overall_status,
        "engine_version": sc.ENGINE_VERSION,
        "analysis_mode": plan_source,
        "applied_plan": {
            "source": plan_source, "alpha": alpha, "seed": seed,
            "duplicate_policy": global_dup_policy, "sentinels": custom_sentinels,
            "eligibility_column": elig_col_plan, "contrast": contrast_pref, "operations": ops,
        },
        "sources": [{"dataset_id": d["dataset_id"], "path": d["source_path"], "sha256": d["source_sha256"], "query": d.get("query")} for d in ds_reports],
        "datasets": ds_reports,
        "primary_results": primary_results,
        "results": results,
        "stats": stats_payload if stats_payload else None,
        "figures": figures,
        "change_record": change_records,
        "uncertainty": warnings + ["Independence of rows cannot be guaranteed from tabular values alone; verify experimental unit and clustering."],
        "artifacts": artifacts,
    }

    req_keys = inv["output_contract"]["required_keys"]
    canonical, mapped_keys, needs_agent = _auto_map_contract_fields(canonical, req_keys, out_dir)
    canonical["output_contract"] = {
        "required_fields": req_keys,
        "required_files": inv["output_contract"]["required_files"],
        "strict_allowed_files": sorted(strict_allowed) if strict_allowed is not None else None,
        "auto_mapped_fields": mapped_keys,
        "needs_agent_mapping": needs_agent,
    }
    canonical["contract_validation"] = {
        "valid": len(needs_agent) == 0,
        "missing_required_fields": needs_agent,
    }

    # Always save audit copy in work_dir for independent verification under strict contracts
    sc.write_json_lf(audit_dir / "analysis_evidence.json", canonical)
    sc.write_json_lf(_route("analysis_evidence.json"), canonical)
    sc.write_json_lf(_route("result.json"), canonical)

    # Provenance run.json + standalone reproduce.py
    run_meta = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "engine_version": sc.ENGINE_VERSION,
        "python_version": platform.python_version(),
        "numpy_available": sc._np is not None,
        "scipy_available": sc._sp_stats is not None,
        "seed": seed,
        "alpha": alpha,
        "input_dir": str(input_dir),
        "case_path": str(case_p) if case_p.is_file() else None,
        "plan_source": plan_source,
        "plan_sha256": sc.sha256_bytes(json.dumps(sc.json_safe(plan), sort_keys=True).encode("utf-8")),
        "sources": canonical["sources"],
        "figures": figures,
        "strict_allowed_files": sorted(strict_allowed) if strict_allowed is not None else None,
    }
    sc.write_json_lf(audit_dir / "run.json", run_meta)
    sc.write_json_lf(_route("run.json"), run_meta)
    repro_src = (
        "#!/usr/bin/env python3\n"
        "\"\"\"Reproduce statistical analysis outputs.\"\"\"\n"
        "import subprocess, sys\n"
        f"cmd = [sys.executable, '-B', {str(SCRIPT_DIR / 'stat_runner.py')!r}, 'analyze', "
        f"'--input', {str(input_dir)!r}, '--out', {str(out_dir)!r}, '--work', {str(work_dir)!r}, '--seed', {str(seed)!r}]\n"
        + (f"cmd += ['--case', {str(case_p)!r}]\n" if case_p.is_file() else "")
        + (f"cmd += ['--plan', {str(pathlib.Path(args.plan).resolve())!r}]\n" if args.plan else "")
        + "raise SystemExit(subprocess.call(cmd))\n"
    )
    sc.write_text_lf(_route("reproduce.py"), repro_src)

    print(
        f"ANALYZE {overall_status.upper()}: case_id={cid} mode={plan_source} datasets={len(ds_reports)} "
        f"ops={len(results)} figures={len(figures)} strict_allowed={sorted(strict_allowed) if strict_allowed is not None else 'open'} "
        f"contract_valid={len(needs_agent)==0} needs_map={needs_agent}"
    )
    if results:
        r0 = results[0]
        ds_id = r0.get("dataset") or r0.get("dataset_id")
        ds0 = next((d for d in ds_reports if d["dataset_id"] == ds_id), {})
        q_info = ds0.get("query") or ds0.get("rel_path") or ds_id
        m_used = (r0.get("primary") or {}).get("method") or (r0.get("method_selection") or {}).get("selected") or r0.get("type")
        elig_used = ds0.get("eligibility_column") or elig_col_plan
        st_brief = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in (stats_payload or {}).items()}
        print(
            f"SUMMARY: dataset={ds_id} source={q_info} method={m_used} "
            f"contrast={contrast_pref} eligibility={elig_used} sentinels={custom_sentinels} stats={st_brief}"
        )
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    case_p = pathlib.Path(args.case).resolve() if args.case else None
    case_obj = sc.read_json_strict(case_p) if (case_p and case_p.is_file()) else {}
    req = extract_contract_requirements(case_obj)
    policy = _contract_policy(case_obj)
    out_p = pathlib.Path(args.out).resolve()
    out_dir = out_p.parent if out_p.suffix.lower() == ".json" else out_p

    # Strict allowed_files mode excluding result.json: verify required files without emitting forbidden result.json
    if policy["strict_allowed"] is not None and "result.json" not in policy["strict_allowed"]:
        missing_files = [f for f in policy["required_files"] if not (out_dir / f).is_file()]
        valid = len(missing_files) == 0
        print(f"FINALIZE {'PASS' if valid else 'PARTIAL'} (strict_allowed): missing_files={missing_files}")
        return 0 if valid else 1

    canonical = sc.read_json_strict(pathlib.Path(args.canonical))
    if args.values and pathlib.Path(args.values).is_file():
        overlay = sc.read_json_strict(pathlib.Path(args.values))
        if isinstance(overlay, dict) and "values" in overlay and isinstance(overlay["values"], dict) and len(overlay) == 1:
            overlay = overlay["values"]
        if not isinstance(overlay, dict):
            raise ValueError("--values must contain a JSON object")
        expected_cid = str(case_obj.get("case_id") or canonical.get("case_id") or "")
        if "case_id" in overlay and expected_cid and str(overlay["case_id"]) != expected_cid:
            raise ValueError(f"Refused mismatched case_id in --values: {overlay['case_id']!r} != {expected_cid!r}")
        for k, v in overlay.items():
            if k != "case_id":
                canonical[k] = v

    if case_obj.get("case_id"):
        canonical["case_id"] = case_obj["case_id"]

    missing = [k for k in req["required_keys"] if k not in canonical or (canonical.get("status") == "ok" and canonical.get(k) is None)]
    missing_files = [f for f in req["required_files"] if not (out_p.parent / f).is_file()]
    valid = (len(missing) == 0 and len(missing_files) == 0)
    canonical["contract_validation"] = {"valid": valid, "missing_required_fields": missing, "missing_required_files": missing_files}
    if not valid and canonical.get("status") == "ok":
        canonical["status"] = "partial"
    sc.write_json_lf(out_p, canonical)
    print(f"FINALIZE {'PASS' if valid else 'PARTIAL'}: case_id={canonical.get('case_id')} missing_fields={missing} missing_files={missing_files}")
    return 0 if valid else 1


def cmd_validate(args: argparse.Namespace) -> int:
    case_p = pathlib.Path(args.case).resolve() if args.case else None
    case_obj = sc.read_json_strict(case_p) if (case_p and case_p.is_file()) else {}
    req = extract_contract_requirements(case_obj)
    policy = _contract_policy(case_obj)
    res_p = pathlib.Path(args.result).resolve()
    out_dir = res_p.parent if res_p.suffix.lower() == ".json" else res_p
    errs = []
    if policy["strict_allowed"] is not None and "result.json" not in policy["strict_allowed"]:
        for f in policy["required_files"]:
            if not (out_dir / f).is_file():
                errs.append(f"missing required file: {f}")
        extra = sorted(
            p.relative_to(out_dir).as_posix()
            for p in out_dir.rglob("*")
            if p.is_file() and p.relative_to(out_dir).as_posix() not in policy["strict_allowed"]
        )
        if extra:
            errs.append(f"disallowed extra files in output dir: {extra}")
        if errs:
            print(f"VALIDATE FAIL ({len(errs)}): {errs}")
            return 1
        print(f"VALIDATE PASS (strict_allowed): files={sorted(policy['strict_allowed'])}")
        return 0
    res = sc.read_json_strict(res_p)
    if case_obj.get("case_id") and str(res.get("case_id")) != str(case_obj["case_id"]):
        errs.append(f"case_id mismatch: {res.get('case_id')!r} != {case_obj['case_id']!r}")
    for k in req["required_keys"]:
        if k not in res:
            errs.append(f"missing required field: {k}")
        elif res.get("status") == "ok" and res[k] is None:
            errs.append(f"null required field under ok status: {k}")
    for f in req["required_files"]:
        if not (res_p.parent / f).is_file():
            errs.append(f"missing required file: {f}")
    if errs:
        print(f"VALIDATE FAIL ({len(errs)}): {errs}")
        return 1
    print(f"VALIDATE PASS: case_id={res.get('case_id')} status={res.get('status')} required_keys={len(req['required_keys'])}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evidence-First Statistical Analysis & Interpretation CLI v10.1.0.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_i = sub.add_parser("inspect", help="Discover tabular CSV/TSV/JSON/SQLite inputs, schemas, and output_contract")
    p_i.add_argument("--input", required=True)
    p_i.add_argument("--case", default="")
    p_i.add_argument("--out", "--output", dest="out", default="")

    p_a = sub.add_parser("analyze", help="Run confirmatory plan (or auto_exploratory screen) and emit evidence bundle")
    p_a.add_argument("--input", required=True)
    p_a.add_argument("--case", default="")
    p_a.add_argument("--plan", default="")
    p_a.add_argument("--out", "--output", dest="out", required=True)
    p_a.add_argument("--work", default="")
    p_a.add_argument("--seed", type=int, default=20250308)
    p_a.add_argument("--alpha", type=float, default=0.05)

    p_f = sub.add_parser("finalize", help="Overlay verified contract_values.json onto result.json and validate")
    p_f.add_argument("--case", default="")
    p_f.add_argument("--canonical", default="")
    p_f.add_argument("--values", default="")
    p_f.add_argument("--out", "--output", dest="out", required=True)

    p_v = sub.add_parser("validate-output", help="Strict validation of result.json or strict allowed_files outputs")
    p_v.add_argument("--case", default="")
    p_v.add_argument("--result", required=True)

    args = ap.parse_args(argv)
    if args.cmd == "inspect":
        return cmd_inspect(args)
    if args.cmd == "analyze":
        return cmd_analyze(args)
    if args.cmd == "finalize":
        return cmd_finalize(args)
    return cmd_validate(args)


if __name__ == "__main__":
    raise SystemExit(main())
