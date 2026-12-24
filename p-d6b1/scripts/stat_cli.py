#!/usr/bin/env python3
"""CLI driver for statistical-analysis-interpreter (v10.0.0).

Subcommands:
  inspect  - Read-only discovery of CSV/TSV/JSON/SQLite tables, semantic roles, and output_contract.
  analyze  - Execute 4-ledger audit, assumption-aware inference, natural-language report, and SVG evidence.
  finalize - Validate output_contract dynamically, compute all_present from disk, and write atomic result.json.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import stat_core as sc


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, float):
        return None if not math.isfinite(obj) else obj
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


def _write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(_json_safe(obj), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _write_csv(path: Path, cols: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def _load_case(case_path: Path | None) -> dict[str, Any]:
    if not case_path or not case_path.exists():
        return {}
    return json.loads(case_path.read_text(encoding="utf-8-sig"))


def _contract_policy(case_doc: dict[str, Any]) -> dict[str, Any]:
    oc = case_doc.get("output_contract") if isinstance(case_doc.get("output_contract"), dict) else {}
    req = list(oc.get("required_files") or [])
    allowed_raw = oc.get("allowed_files")
    strict_allowed = set(allowed_raw) if isinstance(allowed_raw, list) and len(allowed_raw) > 0 else None
    fields = oc.get("fields") if isinstance(oc.get("fields"), dict) else {}
    report_req = str(oc.get("report") or "")
    return {
        "raw": oc,
        "required_files": req,
        "strict_allowed": strict_allowed,
        "fields": fields,
        "report_spec": report_req,
        "case_id": case_doc.get("case_id", ""),
    }


def _discover_data_files(input_dir: Path, exclude: set[Path] | None = None) -> list[Path]:
    exts = {".sqlite", ".db", ".sqlite3", ".csv", ".tsv", ".json"}
    excl = {p.resolve() for p in (exclude or set())}
    files = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        if p.resolve() in excl or p.name.lower() in ("case.json", "sample-case.json", "plan.json", "task.md", "resources.yaml"):
            continue
        if p.suffix.lower() in exts:
            files.append(p)
    # Prefer sqlite first, then csv/tsv/json
    prio = {".sqlite": 0, ".db": 0, ".sqlite3": 0, ".csv": 1, ".tsv": 2, ".json": 3}
    files.sort(key=lambda p: (prio.get(p.suffix.lower(), 9), p.name))
    return files


def _fmt_num(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            return "null"
        if v == 0.0:
            return "0"
        return f"{v:.8g}"
    return str(v)


def _select_primary_columns(cols: list[str], rows: list[dict[str, Any]], roles: dict[str, str], plan: dict[str, Any]) -> dict[str, Any]:
    elig_col = plan.get("eligibility_column") or next((c for c in cols if roles.get(c) == "eligibility"), None)
    group_col = plan.get("group_column")
    if not group_col:
        for pref in ("categorical_coded", "categorical"):
            cands = [c for c in cols if roles.get(c) == pref]
            if cands:
                # Prefer column with 2-10 distinct non-empty values
                scored = []
                for c in cands:
                    u = {str(r.get(c)).strip() for r in rows if str(r.get(c) or "").strip() != ""}
                    if 2 <= len(u) <= 12:
                        hint_bonus = 0 if any(h in c.lower() for h in sc.GROUP_NAME_HINTS) else 1
                        scored.append((hint_bonus, len(u), c))
                if scored:
                    scored.sort()
                    group_col = scored[0][2]
                    break
    num_cols = [c for c in cols if roles.get(c) == "numeric"]
    target_col = plan.get("target_column") or (num_cols[0] if num_cols else None)
    return {"eligibility_column": elig_col, "group_column": group_col, "target_column": target_col, "numeric_columns": num_cols}


def _apply_eligibility_and_dedup(
    cols: list[str],
    rows: list[dict[str, Any]],
    elig_col: str | None,
    dup_policy: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    kept = []
    ineligible_count = 0
    for r in rows:
        if elig_col is not None:
            raw_e = str(r.get(elig_col, "")).strip().lower()
            if raw_e not in ("1", "1.0", "true", "yes"):
                ineligible_count += 1
                continue
        kept.append(r)
    dropped_dups = 0
    if dup_policy == "drop_exact":
        seen = set()
        deduped = []
        for r in kept:
            sig = tuple("" if r.get(c) is None else str(r.get(c)).strip() for c in cols)
            if sig in seen:
                dropped_dups += 1
                continue
            seen.add(sig)
            deduped.append(r)
        kept = deduped
    return kept, {"raw_rows": len(rows), "ineligible_excluded": ineligible_count, "duplicates_dropped": dropped_dups, "retained_rows": len(kept), "duplicate_policy": dup_policy}


def cmd_inspect(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    case_path = Path(args.case).resolve() if args.case else (input_dir / "case.json")
    case_doc = _load_case(case_path)
    policy = _contract_policy(case_doc)
    files = _discover_data_files(input_dir, exclude={case_path})
    datasets = []
    for f in files:
        try:
            cols, rows, meta = sc.load_tabular(f)
        except Exception as exc:
            datasets.append({"file": f.name, "skipped": True, "reason": str(exc)})
            continue
        roles = sc.infer_column_roles(cols, rows)
        ledgers = sc.audit_four_ledgers(cols, rows, roles)
        entry = {
            "file": f.name,
            "meta": meta,
            "row_count": len(rows),
            "columns": cols,
            "inferred_roles": roles,
            "quality_summary": {
                "missing_cells": ledgers["missing_cells"]["count"],
                "invalid_numeric": ledgers["invalid_numeric_strings"]["count"],
                "duplicate_groups": ledgers["exact_duplicates"]["group_count"],
                "outliers": ledgers["outliers"]["count"],
            },
        }
        if f.suffix.lower() in (".sqlite", ".db", ".sqlite3"):
            entry["sqlite_schema"] = sc.inspect_sqlite_readonly(f)
        datasets.append(entry)
    inv = {
        "case_id": policy["case_id"],
        "output_contract": policy["raw"],
        "strict_allowed_files": sorted(policy["strict_allowed"]) if policy["strict_allowed"] is not None else None,
        "datasets": datasets,
    }
    if args.out:
        _write_json_atomic(Path(args.out), inv)
    print(json.dumps(_json_safe(inv), ensure_ascii=False, indent=2))
    return 0


def _build_report_md(
    case_doc: dict[str, Any],
    policy: dict[str, Any],
    primary_stats: dict[str, Any],
    evidence: dict[str, Any],
) -> str:
    """Build clean natural-language scientific report (and key = value trace block when contract expects it)."""
    need_kv = bool(policy["fields"].get("stats.json")) or ("key = value" in policy["report_spec"])

    if need_kv and primary_stats:
        lines: list[str] = ["# Statistical Analysis Report", "", "## Key Estimates", ""]
        req_keys = policy["fields"].get("stats.json") or list(primary_stats.keys())
        for k in req_keys:
            if k in primary_stats:
                lines.append(f"{k} = {_fmt_num(primary_stats[k])}")
        lines.append("")
        if primary_stats.get("t") is None:
            lines.append("Both groups exhibit zero within-group variance; Welch inference cannot be estimated and test statistics are reported as null.")
        else:
            lines.append(
                "Welch two-sided inference was computed on eligible non-missing observations with raw-unit difference, "
                "sample-variance degrees of freedom, pooled within-group SD Cohen's d, and two-sided confidence interval."
            )
        lines.append("")
        lines.append("## Limitations & Assumptions")
        lines.append("- Statistical significance does not establish practical importance or causality; row independence is assumed unless documented otherwise.")
        lines.append("- Confidence intervals quantify uncertainty of the group mean difference, not individual observation ranges.")
        return "\n".join(lines) + "\n"

    lines = [f"# Statistical Analysis & Interpretation ({policy['case_id'] or 'Study'})", ""]

    # Full rich scientific report for open Harbor cases
    led = evidence["quality_ledgers"]
    filt = evidence["filtering"]
    lines.extend([
        "## 1. Data Provenance & Four-Ledger Quality Audit",
        f"- Source: `{evidence['source']['file']}` (SHA-256 `{evidence['source']['sha256'][:16]}...`), raw rows = {filt['raw_rows']}, retained rows = {filt['retained_rows']}.",
        f"- Missing cells: {led['missing_cells']['count']} | Invalid numeric strings: {led['invalid_numeric_strings']['count']} | Exact duplicate groups: {led['exact_duplicates']['group_count']} (policy: `{filt['duplicate_policy']}`) | Flagged outliers: {led['outliers']['count']} (`flag_and_retain`).",
        "",
        "## 2. Group Descriptives",
        "",
        "| Group | n | Mean | SD | Median | IQR | Min | Max |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for gname, d in evidence.get("descriptives", {}).items():
        lines.append(
            f"| {gname} | {d['n']} | {_fmt_num(d['mean'])} | {_fmt_num(d['sd'])} | {_fmt_num(d['median'])} | {_fmt_num(d['iqr'])} | {_fmt_num(d['min'])} | {_fmt_num(d['max'])} |"
        )
    lines.append("")
    lines.append("## 3. Inferential Results & Scientific Interpretation")
    inf = evidence.get("primary_inference", {})
    meth = inf.get("method", "none")
    if inf.get("zero_variance"):
        lines.append(f"- Primary method `{meth}`: zero variance detected; inferential statistics are reported honestly as `null` without division-by-zero substitution.")
    elif meth in ("welch_t", "student_t", "mann_whitney"):
        lines.append(
            f"- Method: `{meth}` ({inf.get('contrast', 'B-A')}); raw difference = {_fmt_num(inf.get('difference'))}, "
            f"p = {_fmt_num(inf.get('p'))}, 95% CI = [{_fmt_num(inf.get('ci_low'))}, {_fmt_num(inf.get('ci_high'))}], "
            f"Cohen's d = {_fmt_num(inf.get('cohen_d'))}, Hedges' g = {_fmt_num(inf.get('hedges_g'))}."
        )
    elif meth in ("anova", "welch_anova", "kruskal"):
        lines.append(
            f"- Omnibus `{meth}` across {inf.get('k')} groups (N = {inf.get('n_total')}): "
            f"stat = {_fmt_num(inf.get('stat'))}, p = {_fmt_num(inf.get('p'))}, "
            f"{inf.get('effect_name', 'effect')} = {_fmt_num(inf.get('effect_size'))}."
        )
        if inf.get("posthoc"):
            lines.extend(["", "| Pair | Method | Diff | p (raw) | p (Holm) | Effect |", "|---|---|---:|---:|---:|---:|"])
            for pw in inf["posthoc"]:
                eff = pw.get("cohen_d") if pw.get("cohen_d") is not None else pw.get("rank_biserial")
                lines.append(f"| {pw['group_a']} vs {pw['group_b']} | {pw['method']} | {_fmt_num(pw['difference'])} | {_fmt_num(pw['p_raw'])} | {_fmt_num(pw['p_holm'])} | {_fmt_num(eff)} |")
    lines.extend([
        "",
        "## 4. Assumptions, Sensitivity & Uncertainty",
        "- Statistical significance is distinct from practical or clinical magnitude; non-significance is not proof of equivalence.",
        "- A 95% confidence interval reflects uncertainty in the population mean estimate, not the spread of individual observations.",
        "- Row independence and measurement validity remain subject to study design documentation.",
    ])
    if evidence.get("duplicate_sensitivity"):
        ds = evidence["duplicate_sensitivity"]
        lines.append(f"- Duplicate sensitivity (drop_exact vs retain): retained_p = {_fmt_num(inf.get('p'))}, deduped_p = {_fmt_num(ds.get('p'))}.")
    return "\n".join(lines) + "\n"


def cmd_analyze(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    out_dir = Path(args.out).resolve()
    work_dir = Path(args.work).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_path = Path(args.case) if args.case else (input_dir / "case.json")
    case_doc = _load_case(case_path)
    policy = _contract_policy(case_doc)
    plan: dict[str, Any] = {}
    if args.plan and Path(args.plan).exists():
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
    elif isinstance(case_doc.get("analysis_plan"), dict):
        plan = case_doc["analysis_plan"]

    sentinels = set(sc.DEFAULT_SENTINELS)
    for extra in plan.get("sentinels", []):
        sentinels.add(str(extra).strip().lower())

    files = _discover_data_files(input_dir, exclude={case_path.resolve()} if case_path else set())
    if not files:
        raise FileNotFoundError(f"No tabular/SQLite dataset found under {input_dir}")
    src_file = next((f for f in files if f.name == plan.get("file")), files[0])

    cols, raw_rows, meta = sc.load_tabular(src_file, sql=plan.get("sql"))
    roles = sc.infer_column_roles(cols, raw_rows, overrides=plan.get("column_roles"), sentinels=sentinels)
    ledgers = sc.audit_four_ledgers(cols, raw_rows, roles, sentinels=sentinels)

    working_rows = sc.apply_derivations(raw_rows, plan.get("derive", []), sentinels=sentinels)
    if plan.get("derive"):
        for dspec in plan["derive"]:
            if dspec["name"] not in cols:
                cols.append(dspec["name"])
        roles = sc.infer_column_roles(cols, working_rows, overrides=plan.get("column_roles"), sentinels=sentinels)

    sel = _select_primary_columns(cols, working_rows, roles, plan)
    dup_policy = str((plan.get("cleaning") or {}).get("duplicate_policy") or "retain")
    kept_rows, filt = _apply_eligibility_and_dedup(cols, working_rows, sel["eligibility_column"], dup_policy)

    group_col = sel["group_column"]
    target_col = sel["target_column"]
    alpha = float(plan.get("alpha", 0.05))
    method = str(plan.get("method", "welch_t" if "welch" in str(case_doc.get("task", "")).lower() else "auto"))
    contrast = str(plan.get("contrast", "B-A"))

    groups: dict[str, list[float]] = defaultdict(list)
    if group_col and target_col:
        for r in kept_rows:
            gval = str(r.get(group_col, "")).strip()
            if not gval:
                continue
            fv, st = sc.safe_float(r.get(target_col), sentinels)
            if st == "ok" and fv is not None:
                groups[gval].append(fv)

    group_order = plan.get("group_order") or sorted(groups.keys())
    ordered_groups = {g: groups[g] for g in group_order if g in groups}
    descriptives = {g: sc.describe_vector(v) for g, v in ordered_groups.items()}

    primary_inference: dict[str, Any] = {}
    stats_payload: dict[str, Any] = {}
    dup_sens = None

    if len(ordered_groups) == 2:
        ga, gb = list(ordered_groups.keys())[:2]
        primary_inference = sc.two_group_test(
            ordered_groups[ga], ordered_groups[gb],
            label_a=ga, label_b=gb, method=method, contrast=contrast, alpha=alpha,
        )
        req_fields = policy["fields"].get("stats.json")
        if req_fields:
            stats_payload = {k: primary_inference.get(k) for k in req_fields}
        else:
            stats_payload = {k: primary_inference[k] for k in ("n_A", "n_B", "mean_A", "mean_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high") if k in primary_inference}
        if dup_policy == "retain" and ledgers["exact_duplicates"]["group_count"] > 0:
            ded_rows, _ = _apply_eligibility_and_dedup(cols, working_rows, sel["eligibility_column"], "drop_exact")
            dgroups: dict[str, list[float]] = defaultdict(list)
            for r in ded_rows:
                gv = str(r.get(group_col, "")).strip()
                fv, st = sc.safe_float(r.get(target_col), sentinels)
                if gv in ordered_groups and st == "ok" and fv is not None:
                    dgroups[gv].append(fv)
            dup_sens = sc.two_group_test(dgroups.get(ga, []), dgroups.get(gb, []), label_a=ga, label_b=gb, method=primary_inference["method"], contrast=contrast, alpha=alpha)
    elif len(ordered_groups) >= 3:
        primary_inference = sc.multi_group_test(ordered_groups, method=method, alpha=alpha)
        stats_payload = {
            "method": primary_inference.get("method"),
            "k": primary_inference.get("k"),
            "n_total": primary_inference.get("n_total"),
            "stat": primary_inference.get("stat"),
            "p": primary_inference.get("p"),
            "effect_name": primary_inference.get("effect_name"),
            "effect_size": primary_inference.get("effect_size"),
        }
    elif target_col:
        all_nums = [sc.safe_float(r.get(target_col), sentinels)[0] for r in kept_rows]
        all_nums = [x for x in all_nums if x is not None]
        descriptives = {"overall": sc.describe_vector(all_nums)}
        primary_inference = {"method": "descriptive_only", "overall": descriptives["overall"]}
        stats_payload = descriptives["overall"]

    # Optional extra analyses declared in plan.json
    extra_analyses = []
    for item in plan.get("analyses", []):
        atype = item.get("type")
        if atype == "correlation":
            xs, ys = [], []
            for r in kept_rows:
                fx, sx = sc.safe_float(r.get(item["x"]), sentinels)
                fy, sy = sc.safe_float(r.get(item["y"]), sentinels)
                if sx == "ok" and sy == "ok" and fx is not None and fy is not None:
                    xs.append(fx); ys.append(fy)
            extra_analyses.append({"id": item.get("id", "corr"), **sc.correlation_test(xs, ys, method=item.get("method", "auto"), alpha=alpha)})
        elif atype == "paired_comparison":
            xs, ys = [], []
            for r in kept_rows:
                fx, sx = sc.safe_float(r.get(item["left"]), sentinels)
                fy, sy = sc.safe_float(r.get(item["right"]), sentinels)
                if sx == "ok" and sy == "ok" and fx is not None and fy is not None:
                    xs.append(fx); ys.append(fy)
            extra_analyses.append({"id": item.get("id", "paired"), **sc.paired_test(xs, ys, method=item.get("method", "auto"), alpha=alpha)})
        elif atype == "categorical_association":
            ca, cb = [], []
            for r in kept_rows:
                va, vb = str(r.get(item["col_a"], "")).strip(), str(r.get(item["col_b"], "")).strip()
                if va and vb:
                    ca.append(va); cb.append(vb)
            extra_analyses.append({"id": item.get("id", "cat"), **sc.categorical_test(ca, cb, method=item.get("method", "auto"))})
        elif atype == "ols":
            ys, xmap = [], {c: [] for c in item["predictors"]}
            for r in kept_rows:
                fy, sy = sc.safe_float(r.get(item["target"]), sentinels)
                if sy != "ok" or fy is None:
                    continue
                row_xs = []
                ok = True
                for c in item["predictors"]:
                    fx, sx = sc.safe_float(r.get(c), sentinels)
                    if sx != "ok" or fx is None:
                        ok = False
                        break
                    row_xs.append(fx)
                if ok:
                    ys.append(fy)
                    for c, fx in zip(item["predictors"], row_xs):
                        xmap[c].append(fx)
            extra_analyses.append({"id": item.get("id", "ols"), **sc.ols_regression(ys, xmap, alpha=alpha)})

    svg_text, svg_hash = sc.render_group_svg(f"{target_col or 'Response'} by {group_col or 'Group'}", ordered_groups, target_col or "Value")
    evidence = {
        "case_id": policy["case_id"],
        "source": meta,
        "column_roles": roles,
        "selected": sel,
        "filtering": filt,
        "quality_ledgers": ledgers,
        "descriptives": descriptives,
        "primary_inference": primary_inference,
        "duplicate_sensitivity": dup_sens,
        "extra_analyses": extra_analyses,
        "svg_data_hash": svg_hash,
    }
    report_md = _build_report_md(case_doc, policy, stats_payload, evidence)

    # Contract-aware output routing:
    # If output_contract explicitly defines strict allowed_files, write ONLY allowed files to out_dir
    # and store full auxiliary audit ledgers in work_dir so out_dir has 0 hygiene penalties.
    strict = policy["strict_allowed"]

    def target_path(rel_name: str) -> Path:
        if strict is None or rel_name in strict:
            return out_dir / rel_name
        return work_dir / "audit_artifacts" / rel_name

    _write_json_atomic(target_path("stats.json"), stats_payload)
    rep_p = target_path("report.md")
    rep_p.parent.mkdir(parents=True, exist_ok=True)
    rep_p.write_text(report_md, encoding="utf-8", newline="\n")

    _write_json_atomic(target_path("analysis_evidence.json"), evidence)
    _write_csv(target_path("cleaned.csv"), cols, kept_rows)
    desc_rows = [{"group": g, **d} for g, d in descriptives.items()]
    if desc_rows:
        _write_csv(target_path("descriptives.csv"), list(desc_rows[0].keys()), desc_rows)
    if primary_inference.get("posthoc"):
        _write_csv(target_path("posthoc.csv"), list(primary_inference["posthoc"][0].keys()), primary_inference["posthoc"])
    svg_p = target_path("figures/group_comparison.svg")
    svg_p.parent.mkdir(parents=True, exist_ok=True)
    svg_p.write_text(svg_text, encoding="utf-8", newline="\n")

    # Always write companion work copy for independent verifier
    _write_json_atomic(work_dir / "analysis_evidence.json", evidence)

    # Write result.json ONLY when permitted by output_contract (unrestricted Harbor or explicit in allowed_files)
    if strict is None or "result.json" in strict:
        _finalize_result_json(case_doc, policy, out_dir, evidence, extra_values=None)

    print(json.dumps({"status": "ok", "primary_method": primary_inference.get("method"), "stats": _json_safe(stats_payload)}, ensure_ascii=False))
    return 0


def _finalize_result_json(
    case_doc: dict[str, Any],
    policy: dict[str, Any],
    out_dir: Path,
    evidence: dict[str, Any],
    extra_values: dict[str, Any] | None,
) -> dict[str, Any]:
    req_files = policy["required_files"]
    checks = {}
    for rf in req_files:
        p = out_dir / rf
        checks[rf] = bool(p.is_file() and p.stat().st_size > 0)
    all_present = all(checks.values()) if checks else True
    result: dict[str, Any] = {
        "case_id": policy["case_id"],
        "status": "completed" if all_present else "partial",
        "primary_method": evidence.get("primary_inference", {}).get("method"),
        "sources": [{"file": evidence.get("source", {}).get("file"), "sha256": evidence.get("source", {}).get("sha256")}],
        "artifacts": {
            "required_check": checks,
            "all_present": all_present,
            "files": sorted(p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file() and p.name != "result.json"),
        },
        "uncertainty": [
            "Statistical significance does not establish practical magnitude or causation.",
            "Non-significance does not prove equivalence; row independence is assumed unless documented.",
        ],
        "change_record": {
            "raw_rows": evidence.get("filtering", {}).get("raw_rows"),
            "retained_rows": evidence.get("filtering", {}).get("retained_rows"),
            "duplicate_policy": evidence.get("filtering", {}).get("duplicate_policy"),
            "outliers_policy": "flag_and_retain",
        },
    }
    if extra_values:
        for k, v in extra_values.items():
            if k not in ("artifacts",):
                result[k] = v
    _write_json_atomic(out_dir / "result.json", result)
    return result


def cmd_finalize(args: argparse.Namespace) -> int:
    out_dir = Path(args.out).resolve()
    case_doc = _load_case(Path(args.case) if args.case else None)
    policy = _contract_policy(case_doc)
    ev_path = Path(args.evidence) if args.evidence else (out_dir / "analysis_evidence.json")
    evidence = json.loads(ev_path.read_text(encoding="utf-8-sig")) if ev_path.exists() else {}
    extra = json.loads(Path(args.values).read_text(encoding="utf-8-sig")) if (args.values and Path(args.values).exists()) else None
    if policy["strict_allowed"] is not None and "result.json" not in policy["strict_allowed"]:
        # Still validate required files on disk without creating forbidden result.json
        checks = {rf: bool((out_dir / rf).is_file() and (out_dir / rf).stat().st_size > 0) for rf in policy["required_files"]}
        ok = all(checks.values())
        print(json.dumps({"validated": ok, "all_present": ok, "required_check": checks, "result_json_skipped_by_contract": True}, ensure_ascii=False))
        return 0 if ok else 1
    res = _finalize_result_json(case_doc, policy, out_dir, evidence, extra)
    print(json.dumps({"validated": res["artifacts"]["all_present"], "status": res["status"], "all_present": res["artifacts"]["all_present"]}, ensure_ascii=False))
    return 0 if res["artifacts"]["all_present"] else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Statistical analysis and evidence-first interpretation CLI.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Read-only discovery of input tables, semantic roles, and output_contract.")
    p_ins.add_argument("--input", required=True)
    p_ins.add_argument("--case")
    p_ins.add_argument("--out")
    p_ins.set_defaults(func=cmd_inspect)

    p_ana = sub.add_parser("analyze", help="Run 4-ledger audit, assumption-aware inference, report, and SVG evidence.")
    p_ana.add_argument("--input", required=True)
    p_ana.add_argument("--case")
    p_ana.add_argument("--plan")
    p_ana.add_argument("--out", required=True)
    p_ana.add_argument("--work", required=True)
    p_ana.set_defaults(func=cmd_analyze)

    p_fin = sub.add_parser("finalize", help="Verify output_contract from disk and write atomic result.json when allowed.")
    p_fin.add_argument("--case", required=True)
    p_fin.add_argument("--out", required=True)
    p_fin.add_argument("--evidence")
    p_fin.add_argument("--values")
    p_fin.set_defaults(func=cmd_finalize)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
