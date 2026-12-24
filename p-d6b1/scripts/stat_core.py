#!/usr/bin/env python3
"""Core statistical engine for statistical-analysis-interpreter (v10.0.0).

Pure Python 3.9+ stdlib core with optional scipy/numpy acceleration.
Provides:
- Read-only CSV/TSV/JSON and SQLite ingestion (mode=ro, query_only=ON, authorizer).
- Four separate raw-column quality ledgers audited before any derivation:
  missing cells, invalid numeric strings, exact duplicates, and outliers.
- Semantic column typing that protects integer-coded grouping variables (e.g. Wine class 1/2/3).
- 12 assumption-aware statistical methods with raw-unit CIs, effect sizes, Holm correction,
  HC3/Cook's D/RESET-2 OLS diagnostics, and honest zero-variance null handling.
- Pure-SVG reproducible evidence charts with embedded SHA-256 data_hash.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

try:
    from scipy import stats as _sp_stats  # type: ignore
except Exception:  # pragma: no cover
    _sp_stats = None

DEFAULT_SENTINELS = {
    "", "na", "n/a", "nan", "none", "null", "missing", "nd", "<lod", ".", "-", "--",
    "-999", "-999.0", "-9999", "-9999.0", "9999",
}
GROUP_NAME_HINTS = (
    "arm", "group", "class", "cultivar", "species", "treatment", "treat",
    "cohort", "cluster", "category", "label", "condition", "stage", "type", "site", "sex",
)
ID_NAME_HINTS = ("id", "sid", "sample_id", "subject_id", "patient_id", "record_id", "mid", "uid")
ELIG_NAME_HINTS = ("eligible", "included", "valid", "keep", "is_eligible")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_float(val: Any, sentinels: set[str] | None = None) -> tuple[float | None, str]:
    """Parse val into finite float. Returns (float_or_None, status: ok|missing|invalid)."""
    sents = sentinels if sentinels is not None else DEFAULT_SENTINELS
    if val is None:
        return None, "missing"
    if isinstance(val, bool):
        return (1.0 if val else 0.0), "ok"
    if isinstance(val, (int, float)):
        f = float(val)
        if not math.isfinite(f):
            return None, "missing"
        if str(val) in sents or str(int(f) if f.is_integer() else f) in sents:
            return None, "missing"
        return f, "ok"
    s = str(val).strip()
    sl = s.lower()
    if sl in sents:
        return None, "missing"
    try:
        f = float(s)
    except ValueError:
        return None, "invalid"
    if not math.isfinite(f):
        return None, "missing"
    if sl in sents or (f.is_integer() and str(int(f)) in sents):
        return None, "missing"
    return f, "ok"


def decode_text(raw: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-16", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace"


# ---------------------------------------------------------------------------
# Read-only SQLite boundary & tabular loaders
# ---------------------------------------------------------------------------

_ALLOWED_PRAGMAS = {"table_info", "table_list", "index_list", "foreign_key_list", "database_list"}


def _sqlite_authorizer(action: int, arg1: Any, arg2: Any, db_name: Any, trigger: Any) -> int:
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA:
        p = str(arg1 or "").lower()
        return sqlite3.SQLITE_OK if p in _ALLOWED_PRAGMAS or p == "query_only" else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY


def validate_readonly_sql(sql: str) -> str:
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("Empty SQL query.")
    if ";" in cleaned:
        raise ValueError("Only a single read-only SELECT/WITH/PRAGMA statement is allowed.")
    head = cleaned.split(None, 1)[0].lower()
    if head not in ("select", "with", "pragma"):
        raise ValueError(f"Disallowed SQL statement head: {head!r}")
    if head == "pragma":
        m = re.match(r"^pragma\s+([a-zA-Z0-9_]+)", cleaned, re.I)
        if not m or m.group(1).lower() not in _ALLOWED_PRAGMAS:
            raise ValueError("Only allow-listed schema PRAGMA queries are permitted.")
    return cleaned


def query_sqlite_readonly(db_path: Path, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
    stmt = validate_readonly_sql(sql)
    uri = db_path.resolve().as_uri() + "?mode=ro&immutable=1"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
        con.execute("PRAGMA query_only=ON")
        con.set_authorizer(_sqlite_authorizer)
        cur = con.execute(stmt)
        cols = [d[0] for d in (cur.description or [])]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    return cols, rows


def inspect_sqlite_readonly(db_path: Path) -> dict[str, Any]:
    uri = db_path.resolve().as_uri() + "?mode=ro&immutable=1"
    tables: dict[str, Any] = {}
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
        con.execute("PRAGMA query_only=ON")
        con.set_authorizer(_sqlite_authorizer)
        names = [
            r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        for t in names:
            safe_t = t.replace('"', '""')
            info = con.execute(f'PRAGMA table_info("{safe_t}")').fetchall()
            cnt = con.execute(f'SELECT COUNT(*) FROM "{safe_t}"').fetchone()[0]
            tables[t] = {
                "rows": int(cnt),
                "columns": [{"name": r[1], "type": r[2], "pk": bool(r[5])} for r in info],
            }
    return {"path": str(db_path), "sha256": sha256_file(db_path), "tables": tables}


def load_tabular(path: Path, sql: str | None = None) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    suf = path.suffix.lower()
    meta: dict[str, Any] = {"file": path.name, "sha256": sha256_file(path), "format": suf.lstrip(".")}
    if suf in (".sqlite", ".db", ".sqlite3"):
        schema = inspect_sqlite_readonly(path)
        meta["sqlite_tables"] = list(schema["tables"].keys())
        if sql:
            cols, rows = query_sqlite_readonly(path, sql)
            meta["sql"] = validate_readonly_sql(sql)
            return cols, rows, meta
        # Auto-join if two tables share a single primary-key column, else load largest table
        tnames = list(schema["tables"].keys())
        if len(tnames) == 2:
            t1, t2 = tnames
            c1 = [c["name"] for c in schema["tables"][t1]["columns"]]
            c2 = [c["name"] for c in schema["tables"][t2]["columns"]]
            shared = [c for c in c1 if c in c2]
            if len(shared) == 1:
                key = shared[0]
                sel = [f'a."{c}"' for c in c1] + [f'b."{c}"' for c in c2 if c != key]
                auto_sql = f'SELECT {", ".join(sel)} FROM "{t1}" a INNER JOIN "{t2}" b ON a."{key}" = b."{key}"'
                cols, rows = query_sqlite_readonly(path, auto_sql)
                meta["sql"] = auto_sql
                meta["auto_join_key"] = key
                return cols, rows, meta
        if not tnames:
            return [], [], meta
        best = max(tnames, key=lambda t: schema["tables"][t]["rows"])
        auto_sql = f'SELECT * FROM "{best}"'
        cols, rows = query_sqlite_readonly(path, auto_sql)
        meta["sql"] = auto_sql
        return cols, rows, meta

    raw = path.read_bytes()
    txt, enc = decode_text(raw)
    meta["encoding"] = enc
    if suf == ".json":
        obj = json.loads(txt)
        if isinstance(obj, dict):
            for k in ("rows", "data", "records", "items"):
                if isinstance(obj.get(k), list):
                    obj = obj[k]
                    break
        if not isinstance(obj, list):
            raise ValueError(f"JSON table must be a list of records: {path.name}")
        cols = list(dict.fromkeys(k for r in obj if isinstance(r, dict) for k in r.keys()))
        return cols, [r for r in obj if isinstance(r, dict)], meta

    delim = "\t" if suf == ".tsv" else ","
    if suf not in (".tsv", ".csv"):
        try:
            dialect = csv.Sniffer().sniff(txt[:4096], delimiters=",\t;|")
            delim = dialect.delimiter
        except Exception:
            delim = ","
    reader = csv.DictReader(io.StringIO(txt), delimiter=delim)
    cols = [c.strip() for c in (reader.fieldnames or []) if c is not None]
    rows: list[dict[str, Any]] = []
    for raw_row in reader:
        row = {(k.strip() if k is not None else ""): v for k, v in raw_row.items() if k is not None}
        if any(str(v or "").strip() != "" for v in row.values()):
            rows.append(row)
    return cols, rows, meta


# ---------------------------------------------------------------------------
# Semantic column profiling & 4 separate raw-column quality ledgers
# ---------------------------------------------------------------------------

def infer_column_roles(
    cols: list[str],
    rows: list[dict[str, Any]],
    overrides: dict[str, str] | None = None,
    sentinels: set[str] | None = None,
) -> dict[str, str]:
    """Classify each column: identifier | eligibility | categorical_coded | categorical | numeric.

    Protects integer-coded grouping variables (e.g., UCI Wine class 1/2/3 or arm 0/1)
    from being misclassified as continuous numeric variables.
    """
    ov = overrides or {}
    roles: dict[str, str] = {}
    n_rows = len(rows)
    for col in cols:
        if col in ov:
            roles[col] = ov[col]
            continue
        cl = col.strip().lower()
        vals = [r.get(col) for r in rows]
        non_miss_str = []
        num_vals = []
        invalid_cnt = 0
        for v in vals:
            f, st = safe_float(v, sentinels)
            if st == "ok" and f is not None:
                num_vals.append(f)
                non_miss_str.append(str(v).strip())
            elif st == "invalid":
                invalid_cnt += 1
                non_miss_str.append(str(v).strip())
        uniq_str = set(non_miss_str)
        n_non = len(non_miss_str)
        if cl in ELIG_NAME_HINTS or cl.startswith("is_") or cl.endswith("_eligible"):
            if uniq_str <= {"0", "1", "true", "false", "True", "False", "yes", "no"}:
                roles[col] = "eligibility"
                continue
        if cl in ID_NAME_HINTS or (cl.endswith("_id") and n_non > 0 and len(uniq_str) == n_non):
            roles[col] = "identifier"
            continue
        if num_vals and invalid_cnt / max(1, n_non) <= 0.2:
            all_int = all(abs(x - round(x)) < 1e-12 for x in num_vals)
            uniq_int = {int(round(x)) for x in num_vals} if all_int else set()
            is_group_name = any(h == cl or cl.endswith("_" + h) or cl.startswith(h + "_") for h in GROUP_NAME_HINTS)
            if all_int and 2 <= len(uniq_int) <= 10 and (is_group_name or (n_rows >= 25 and len(uniq_int) <= 6 and min(uniq_int) >= 0 and max(uniq_int) <= 10)):
                roles[col] = "categorical_coded"
            else:
                roles[col] = "numeric"
        else:
            if n_non > 0 and len(uniq_str) == n_non and n_non >= 8 and not any(h in cl for h in GROUP_NAME_HINTS):
                roles[col] = "identifier"
            else:
                roles[col] = "categorical"
    return roles


def _quantile(sorted_vals: list[float], p: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        return math.nan
    if n == 1:
        return sorted_vals[0]
    pos = (n - 1) * p
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def audit_four_ledgers(
    cols: list[str],
    rows: list[dict[str, Any]],
    roles: dict[str, str],
    sentinels: set[str] | None = None,
) -> dict[str, Any]:
    """Audit raw table BEFORE any derivation into 4 independent quality ledgers."""
    missing_cells: list[dict[str, Any]] = []
    invalid_numeric: list[dict[str, Any]] = []
    outlier_flags: list[dict[str, Any]] = []

    numeric_cols = [c for c in cols if roles.get(c) == "numeric"]
    col_nums: dict[str, list[tuple[int, float]]] = defaultdict(list)

    for idx, row in enumerate(rows):
        for c in cols:
            raw = row.get(c)
            if c in numeric_cols:
                f, st = safe_float(raw, sentinels)
                if st == "missing":
                    missing_cells.append({"row_index": idx, "column": c, "raw_value": raw})
                elif st == "invalid":
                    invalid_numeric.append({"row_index": idx, "column": c, "raw_value": raw})
                elif f is not None:
                    col_nums[c].append((idx, f))
            else:
                s = "" if raw is None else str(raw).strip()
                if s == "" or s.lower() in {"na", "n/a", "nan", "null", "none"}:
                    missing_cells.append({"row_index": idx, "column": c, "raw_value": raw})

    # Exact duplicate groups
    sig_map: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for idx, row in enumerate(rows):
        sig = tuple("" if row.get(c) is None else str(row.get(c)).strip() for c in cols)
        sig_map[sig].append(idx)
    dup_groups = [
        {"row_indices": idxs, "count": len(idxs)}
        for idxs in sig_map.values()
        if len(idxs) > 1
    ]

    # Outliers: Tukey 1.5*IQR AND Modified Z-score |Mz| > 3.5 (flag_and_retain)
    for c, pairs in col_nums.items():
        if len(pairs) < 4:
            continue
        vals = sorted(v for _, v in pairs)
        q1 = _quantile(vals, 0.25)
        med = _quantile(vals, 0.50)
        q3 = _quantile(vals, 0.75)
        iqr = q3 - q1
        lo_tukey = q1 - 1.5 * iqr
        hi_tukey = q3 + 1.5 * iqr
        abs_devs = sorted(abs(v - med) for v in vals)
        mad = _quantile(abs_devs, 0.50)
        for idx, v in pairs:
            tukey_flag = iqr > 0 and (v < lo_tukey or v > hi_tukey)
            mz = 0.67448975 * (v - med) / mad if mad > 0 else 0.0
            mz_flag = mad > 0 and abs(mz) > 3.5
            if tukey_flag or mz_flag:
                outlier_flags.append({
                    "row_index": idx,
                    "column": c,
                    "value": v,
                    "tukey_iqr": tukey_flag,
                    "modified_z": round(mz, 4) if mad > 0 else None,
                    "policy": "flag_and_retain",
                })

    return {
        "row_count": len(rows),
        "column_count": len(cols),
        "missing_cells": {"count": len(missing_cells), "entries": missing_cells},
        "invalid_numeric_strings": {"count": len(invalid_numeric), "entries": invalid_numeric},
        "exact_duplicates": {
            "group_count": len(dup_groups),
            "extra_rows": sum(g["count"] - 1 for g in dup_groups),
            "groups": dup_groups,
            "default_policy": "retain",
        },
        "outliers": {"count": len(outlier_flags), "entries": outlier_flags, "policy": "flag_and_retain"},
    }


def apply_derivations(rows: list[dict[str, Any]], derivations: list[dict[str, Any]], sentinels: set[str] | None = None) -> list[dict[str, Any]]:
    out = [dict(r) for r in rows]
    for spec in derivations:
        name = spec["name"]
        kind = spec.get("type", "ratio")
        for r in out:
            if kind == "ratio":
                a, sa = safe_float(r.get(spec["numerator"]), sentinels)
                b, sb = safe_float(r.get(spec["denominator"]), sentinels)
                r[name] = (a / b) if (sa == "ok" and sb == "ok" and a is not None and b is not None and b != 0.0) else None
            elif kind == "diff":
                a, sa = safe_float(r.get(spec["left"]), sentinels)
                b, sb = safe_float(r.get(spec["right"]), sentinels)
                r[name] = (a - b) if (sa == "ok" and sb == "ok" and a is not None and b is not None) else None
            elif kind == "log10":
                a, sa = safe_float(r.get(spec["column"]), sentinels)
                r[name] = math.log10(a) if (sa == "ok" and a is not None and a > 0.0) else None
            elif kind == "bin":
                a, sa = safe_float(r.get(spec["column"]), sentinels)
                edges = spec["edges"]
                labels = spec["labels"]
                if sa != "ok" or a is None:
                    r[name] = None
                else:
                    assigned = None
                    for i in range(len(labels)):
                        lo, hi = edges[i], edges[i + 1]
                        if (a >= lo if i == 0 else a > lo) and a <= hi:
                            assigned = labels[i]
                            break
                    r[name] = assigned
    return out


# ---------------------------------------------------------------------------
# Pure-Python probability & distribution utilities (high-precision stdlib)
# ---------------------------------------------------------------------------

def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 200
    eps = 3e-14
    fpmin = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _reg_inc_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _t_sf_two_sided(t_val: float, df: float) -> float:
    if _sp_stats is not None:
        return float(2.0 * _sp_stats.t.sf(abs(t_val), df))
    x = df / (df + t_val * t_val)
    return min(1.0, max(0.0, _reg_inc_beta(0.5 * df, 0.5, x)))


def _t_ppf(q: float, df: float) -> float:
    if _sp_stats is not None:
        return float(_sp_stats.t.ppf(q, df))
    # Monotonic bisection on CDF for exactness without scipy
    target = 2.0 * (1.0 - q)
    lo, hi = 0.0, 1.0
    while _t_sf_two_sided(hi, df) > target and hi < 1e6:
        hi *= 2.0
    for _ in range(90):
        mid = 0.5 * (lo + hi)
        if _t_sf_two_sided(mid, df) > target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _f_sf(f_val: float, d1: float, d2: float) -> float:
    if f_val <= 0.0:
        return 1.0
    if _sp_stats is not None:
        return float(_sp_stats.f.sf(f_val, d1, d2))
    x = d2 / (d2 + d1 * f_val)
    return min(1.0, max(0.0, _reg_inc_beta(0.5 * d2, 0.5 * d1, x)))


def _chi2_sf(x: float, df: float) -> float:
    if x <= 0.0:
        return 1.0
    if _sp_stats is not None:
        return float(_sp_stats.chi2.sf(x, df))
    # Regularized upper incomplete gamma Q(a, z) with a=df/2, z=x/2
    a = 0.5 * df
    z = 0.5 * x
    if z < a + 1.0:
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(300):
            ap += 1.0
            term *= z / ap
            total += term
            if abs(term) < abs(total) * 1e-14:
                break
        p_lower = total * math.exp(-z + a * math.log(z) - math.lgamma(a))
        return min(1.0, max(0.0, 1.0 - p_lower))
    b = z + 1.0 - a
    c = 1e300
    d = 1.0 / b
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-300:
            d = 1e-300
        c = b + an / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return min(1.0, max(0.0, math.exp(-z + a * math.log(z) - math.lgamma(a)) * h))


def _ranks(vals: list[float]) -> list[float]:
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(vals):
        j = i
        while j + 1 < len(vals) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def holm_adjust(p_values: list[float | None]) -> list[float | None]:
    valid = [(i, p) for i, p in enumerate(p_values) if p is not None and math.isfinite(p)]
    out: list[float | None] = [None] * len(p_values)
    m = len(valid)
    if m == 0:
        return out
    valid.sort(key=lambda pair: pair[1])
    running_max = 0.0
    for rank_idx, (orig_idx, p) in enumerate(valid):
        adj = min(1.0, (m - rank_idx) * p)
        running_max = max(running_max, adj)
        out[orig_idx] = running_max
    return out


# ---------------------------------------------------------------------------
# Descriptives, assumptions, and 12 statistical tests
# ---------------------------------------------------------------------------

def describe_vector(vals: list[float]) -> dict[str, Any]:
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "median": None, "q1": None, "q3": None, "iqr": None, "min": None, "max": None}
    sv = sorted(vals)
    m = sum(sv) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in sv) / (n - 1)) if n > 1 else 0.0
    q1 = _quantile(sv, 0.25)
    med = _quantile(sv, 0.50)
    q3 = _quantile(sv, 0.75)
    return {
        "n": n, "mean": m, "sd": sd, "median": med,
        "q1": q1, "q3": q3, "iqr": q3 - q1, "min": sv[0], "max": sv[-1],
    }


def check_normality(vals: list[float]) -> dict[str, Any]:
    n = len(vals)
    if n < 3:
        return {"test": "insufficient_n", "n": n, "stat": None, "p": None, "normal": None}
    sd = statistics.stdev(vals)
    if sd == 0.0:
        return {"test": "constant_sample", "n": n, "stat": None, "p": None, "normal": False}
    if _sp_stats is not None and n <= 5000:
        stat, p = _sp_stats.shapiro(vals)
        return {"test": "shapiro_wilk", "n": n, "stat": float(stat), "p": float(p), "normal": bool(p >= 0.05)}
    m = statistics.mean(vals)
    m2 = sum((x - m) ** 2 for x in vals) / n
    m3 = sum((x - m) ** 3 for x in vals) / n
    m4 = sum((x - m) ** 4 for x in vals) / n
    skew = m3 / (m2 ** 1.5)
    kurt = m4 / (m2 ** 2) - 3.0
    jb = (n / 6.0) * (skew ** 2 + 0.25 * (kurt ** 2))
    p = _chi2_sf(jb, 2.0)
    return {"test": "jarque_bera", "n": n, "stat": jb, "p": p, "normal": bool(p >= 0.05)}


def brown_forsythe_levene(groups: list[list[float]]) -> dict[str, Any]:
    if len(groups) < 2 or any(len(g) < 2 for g in groups):
        return {"test": "brown_forsythe", "stat": None, "p": None, "equal_var": None}
    z_groups = []
    for g in groups:
        med = statistics.median(g)
        z_groups.append([abs(x - med) for x in g])
    all_z = [z for zg in z_groups for z in zg]
    if statistics.stdev(all_z) == 0.0:
        return {"test": "brown_forsythe", "stat": 0.0, "p": 1.0, "equal_var": True}
    grand = statistics.mean(all_z)
    k = len(z_groups)
    n_tot = len(all_z)
    ss_b = sum(len(zg) * (statistics.mean(zg) - grand) ** 2 for zg in z_groups)
    ss_w = sum(sum((z - statistics.mean(zg)) ** 2 for z in zg) for zg in z_groups)
    if ss_w == 0.0:
        return {"test": "brown_forsythe", "stat": None, "p": 0.0, "equal_var": False}
    f_val = (ss_b / (k - 1)) / (ss_w / (n_tot - k))
    p = _f_sf(f_val, k - 1, n_tot - k)
    return {"test": "brown_forsythe", "stat": f_val, "p": p, "equal_var": bool(p >= 0.05)}


def two_group_test(
    a: list[float],
    b: list[float],
    label_a: str = "A",
    label_b: str = "B",
    method: str = "welch_t",
    contrast: str = "B-A",
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Compare two independent groups. Default contrast is B - A."""
    na, nb = len(a), len(b)
    ma = statistics.mean(a) if na else None
    mb = statistics.mean(b) if nb else None
    diff = (mb - ma) if (ma is not None and mb is not None and contrast == "B-A") else (
        (ma - mb) if (ma is not None and mb is not None) else None
    )
    base: dict[str, Any] = {
        "method": method,
        "group_a": label_a, "group_b": label_b, "contrast": contrast,
        "n_A": na, "n_B": nb, "mean_A": ma, "mean_B": mb, "difference": diff,
        "t": None, "df": None, "p": None, "cohen_d": None, "hedges_g": None,
        "ci_low": None, "ci_high": None, "u_stat": None, "rank_biserial": None,
        "hodges_lehmann": None, "zero_variance": False, "note": "",
    }
    if na < 2 or nb < 2:
        base["note"] = "Insufficient sample size (n < 2 in at least one group); inferential statistics set to null."
        return base

    va = statistics.variance(a)
    vb = statistics.variance(b)
    if va == 0.0 and vb == 0.0:
        base["zero_variance"] = True
        base["note"] = "Both groups have zero variance; t, df, p, effect size, and CI are undefined (null)."
        return base

    if method == "auto":
        na_chk = check_normality(a)
        nb_chk = check_normality(b)
        bf_chk = brown_forsythe_levene([a, b])
        if (na_chk.get("normal") is False or nb_chk.get("normal") is False) and (na < 30 or nb < 30):
            method = "mann_whitney"
        elif bf_chk.get("equal_var") is True:
            method = "student_t"
        else:
            method = "welch_t"
        base["method"] = method

    sp2 = ((na - 1) * va + (nb - 1) * vb) / (na + nb - 2)
    sp = math.sqrt(sp2) if sp2 > 0 else 0.0
    if sp > 0 and diff is not None:
        d_val = diff / sp
        j_corr = 1.0 - 3.0 / (4.0 * (na + nb - 2) - 1.0) if (na + nb) > 3 else 1.0
        base["cohen_d"] = d_val
        base["hedges_g"] = d_val * j_corr

    if method in ("welch_t", "student_t"):
        if method == "welch_t":
            se2 = va / na + vb / nb
            se = math.sqrt(se2)
            num = se2 ** 2
            den = ((va / na) ** 2) / (na - 1) + ((vb / nb) ** 2) / (nb - 1)
            df = num / den if den > 0 else float(na + nb - 2)
        else:
            se = sp * math.sqrt(1.0 / na + 1.0 / nb)
            df = float(na + nb - 2)
        if se == 0.0 or diff is None:
            base["zero_variance"] = True
            base["note"] = "Zero standard error; inference undefined (null)."
            return base
        t_val = diff / se
        p_val = _t_sf_two_sided(t_val, df)
        t_crit = _t_ppf(1.0 - alpha / 2.0, df)
        base.update(t=t_val, df=df, p=p_val, ci_low=diff - t_crit * se, ci_high=diff + t_crit * se)
        return base

    # Mann-Whitney U (with tie correction and Hodges-Lehmann shift)
    first, second = (b, a) if contrast == "B-A" else (a, b)
    n1, n2 = len(first), len(second)
    combined = first + second
    rk = _ranks(combined)
    r1 = sum(rk[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    mu = n1 * n2 / 2.0
    tie_counts = Counter(combined)
    N = n1 + n2
    tie_term = sum(t ** 3 - t for t in tie_counts.values() if t > 1)
    var_u = (n1 * n2 / 12.0) * ((N + 1.0) - tie_term / (N * (N - 1.0))) if N > 1 else 0.0
    if var_u <= 0.0:
        base["zero_variance"] = True
        base["note"] = "All values identical across groups; Mann-Whitney U undefined."
        return base
    z = (u1 - mu) / math.sqrt(var_u)
    p_val = 2.0 * (1.0 - _norm_cdf(abs(z)))
    rb = (2.0 * u1) / (n1 * n2) - 1.0
    hl = None
    if n1 * n2 <= 250000:
        hl = statistics.median([x - y for x in first for y in second])
    base.update(u_stat=u1, p=p_val, rank_biserial=rb, hodges_lehmann=hl,
                note="Rank test assesses stochastic ordering, not automatically medians.")
    return base


def multi_group_test(groups: dict[str, list[float]], method: str = "auto", alpha: float = 0.05) -> dict[str, Any]:
    keys = [k for k, v in groups.items() if len(v) > 0]
    vecs = [groups[k] for k in keys]
    k = len(keys)
    n_tot = sum(len(v) for v in vecs)
    if k < 2 or any(len(v) < 2 for v in vecs):
        return {"method": method, "k": k, "n_total": n_tot, "stat": None, "p": None, "note": "Insufficient group sizes."}

    norms = {name: check_normality(groups[name]) for name in keys}
    bf = brown_forsythe_levene(vecs)
    if method == "auto":
        any_non = any(norms[name].get("normal") is False for name in keys)
        small = any(len(groups[name]) < 25 for name in keys)
        if any_non and small:
            method = "kruskal"
        elif bf.get("equal_var") is False:
            method = "welch_anova"
        else:
            method = "anova"

    all_vals = [x for v in vecs for x in v]
    grand = statistics.mean(all_vals)
    ss_total = sum((x - grand) ** 2 for x in all_vals)
    ss_between = sum(len(v) * (statistics.mean(v) - grand) ** 2 for v in vecs)
    ss_within = sum(sum((x - statistics.mean(v)) ** 2 for x in v) for v in vecs)

    res: dict[str, Any] = {
        "method": method, "groups": keys, "k": k, "n_total": n_tot,
        "assumptions": {"normality": norms, "homoscedasticity": bf},
        "descriptives": {name: describe_vector(groups[name]) for name in keys},
    }
    if ss_total == 0.0:
        res.update(stat=None, df1=k - 1, df2=n_tot - k, p=None, effect_size=None, posthoc=[],
                   note="Zero total variance across all groups; omnibus inference undefined (null).")
        return res

    if method == "anova":
        df1, df2 = k - 1, n_tot - k
        ms_b = ss_between / df1
        ms_w = ss_within / df2
        f_val = ms_b / ms_w if ms_w > 0 else None
        p_val = _f_sf(f_val, df1, df2) if f_val is not None else 0.0
        eta2 = ss_between / ss_total
        res.update(stat=f_val, df1=df1, df2=df2, p=p_val, effect_name="eta_squared", effect_size=eta2)
        pair_method = "student_t"
    elif method == "welch_anova":
        weights = []
        means = []
        for v in vecs:
            var_i = statistics.variance(v)
            if var_i == 0.0:
                return multi_group_test(groups, method="kruskal", alpha=alpha)
            weights.append(len(v) / var_i)
            means.append(statistics.mean(v))
        w_sum = sum(weights)
        w_mean = sum(w * m for w, m in zip(weights, means)) / w_sum
        f_num = sum(w * (m - w_mean) ** 2 for w, m in zip(weights, means)) / (k - 1)
        lam = sum(((1.0 - w / w_sum) ** 2) / (len(v) - 1) for w, v in zip(weights, vecs))
        f_den = 1.0 + (2.0 * (k - 2) / (k * k - 1.0)) * lam
        f_val = f_num / f_den
        df1 = float(k - 1)
        df2 = (k * k - 1.0) / (3.0 * lam) if lam > 0 else float(n_tot - k)
        p_val = _f_sf(f_val, df1, df2)
        eta2 = ss_between / ss_total
        res.update(stat=f_val, df1=df1, df2=df2, p=p_val, effect_name="eta_squared", effect_size=eta2)
        pair_method = "welch_t"
    else:
        rk = _ranks(all_vals)
        pos = 0
        h_sum = 0.0
        for v in vecs:
            ni = len(v)
            rbar = sum(rk[pos:pos + ni]) / ni
            h_sum += ni * (rbar - (n_tot + 1.0) / 2.0) ** 2
            pos += ni
        h_raw = (12.0 / (n_tot * (n_tot + 1.0))) * h_sum
        tie_counts = Counter(all_vals)
        tie_term = sum(t ** 3 - t for t in tie_counts.values() if t > 1)
        denom = 1.0 - tie_term / (n_tot ** 3 - n_tot) if n_tot > 1 else 1.0
        h_val = h_raw / denom if denom > 0 else 0.0
        p_val = _chi2_sf(h_val, k - 1)
        eps2 = max(0.0, (h_val - k + 1.0) / (n_tot - k)) if n_tot > k else 0.0
        res.update(stat=h_val, df1=k - 1, df2=None, p=p_val, effect_name="epsilon_squared", effect_size=eps2)
        pair_method = "mann_whitney"

    # Pairwise post-hocs with Holm adjustment
    pairs = []
    for i in range(k):
        for j in range(i + 1, k):
            g1, g2 = keys[i], keys[j]
            pw = two_group_test(groups[g1], groups[g2], label_a=g1, label_b=g2, method=pair_method, contrast="B-A", alpha=alpha)
            pairs.append({
                "group_a": g1, "group_b": g2, "method": pw["method"],
                "difference": pw["difference"], "p_raw": pw["p"],
                "cohen_d": pw["cohen_d"], "rank_biserial": pw["rank_biserial"],
                "ci_low": pw["ci_low"], "ci_high": pw["ci_high"],
            })
    p_adj = holm_adjust([p["p_raw"] for p in pairs])
    for pw, pa in zip(pairs, p_adj):
        pw["p_holm"] = pa
    res["posthoc"] = pairs
    return res


def paired_test(x: list[float], y: list[float], method: str = "auto", alpha: float = 0.05) -> dict[str, Any]:
    if len(x) != len(y) or len(x) < 2:
        return {"method": method, "n": min(len(x), len(y)), "p": None, "note": "Paired vectors must match and have n >= 2."}
    diffs = [a - b for a, b in zip(x, y)]
    n = len(diffs)
    md = statistics.mean(diffs)
    sd = statistics.stdev(diffs)
    if sd == 0.0:
        return {"method": method, "n": n, "mean_diff": md, "t": None, "df": n - 1, "p": None, "cohen_dz": None, "ci_low": None, "ci_high": None, "zero_variance": True}
    if method == "auto":
        chk = check_normality(diffs)
        method = "wilcoxon" if (chk.get("normal") is False and n < 30) else "paired_t"
    if method == "paired_t":
        se = sd / math.sqrt(n)
        t_val = md / se
        df = float(n - 1)
        p_val = _t_sf_two_sided(t_val, df)
        tc = _t_ppf(1.0 - alpha / 2.0, df)
        return {"method": "paired_t", "n": n, "mean_diff": md, "sd_diff": sd, "t": t_val, "df": df, "p": p_val, "cohen_dz": md / sd, "ci_low": md - tc * se, "ci_high": md + tc * se}
    nz = [d for d in diffs if d != 0.0]
    m = len(nz)
    if m == 0:
        return {"method": "wilcoxon", "n": n, "p": 1.0, "stat": 0.0, "matched_rank_biserial": 0.0}
    rk = _ranks([abs(d) for d in nz])
    w_plus = sum(r for d, r in zip(nz, rk) if d > 0)
    w_minus = sum(r for d, r in zip(nz, rk) if d < 0)
    mu = m * (m + 1) / 4.0
    sigma = math.sqrt(m * (m + 1) * (2 * m + 1) / 24.0)
    z = (w_plus - mu) / sigma if sigma > 0 else 0.0
    p_val = 2.0 * (1.0 - _norm_cdf(abs(z)))
    rb = (w_plus - w_minus) / (w_plus + w_minus)
    return {"method": "wilcoxon", "n": n, "n_nonzero": m, "median_diff": statistics.median(diffs), "stat": min(w_plus, w_minus), "p": p_val, "matched_rank_biserial": rb}


def correlation_test(x: list[float], y: list[float], method: str = "auto", alpha: float = 0.05) -> dict[str, Any]:
    n = min(len(x), len(y))
    if n < 3:
        return {"method": method, "n": n, "r": None, "p": None, "ci_low": None, "ci_high": None, "note": "n < 3."}
    if statistics.stdev(x) == 0.0 or statistics.stdev(y) == 0.0:
        return {"method": method, "n": n, "r": None, "p": None, "ci_low": None, "ci_high": None, "zero_variance": True}
    if method == "auto":
        nx, ny = check_normality(x), check_normality(y)
        method = "spearman" if (nx.get("normal") is False or ny.get("normal") is False) else "pearson"
    vx, vy = (_ranks(x), _ranks(y)) if method == "spearman" else (x, y)
    mx, my = statistics.mean(vx), statistics.mean(vy)
    num = sum((a - mx) * (b - my) for a, b in zip(vx, vy))
    den = math.sqrt(sum((a - mx) ** 2 for a in vx) * sum((b - my) ** 2 for b in vy))
    r = max(-1.0, min(1.0, num / den)) if den > 0 else 0.0
    if abs(r) >= 1.0 - 1e-15:
        p_val = 0.0
        ci_lo = ci_hi = r
    else:
        t_val = r * math.sqrt((n - 2.0) / (1.0 - r * r))
        p_val = _t_sf_two_sided(t_val, float(n - 2))
        if n > 3:
            fz = math.atanh(r)
            se = 1.0 / math.sqrt(n - 3.0)
            zc = 1.959963984540054
            ci_lo, ci_hi = math.tanh(fz - zc * se), math.tanh(fz + zc * se)
        else:
            ci_lo = ci_hi = None
    return {"method": method, "n": n, "r": r, "p": p_val, "ci_low": ci_lo, "ci_high": ci_hi, "note": "Association does not imply causation."}


def categorical_test(col_a: list[str], col_b: list[str], method: str = "auto") -> dict[str, Any]:
    rows_k = sorted(set(col_a))
    cols_k = sorted(set(col_b))
    r_cnt, c_cnt = len(rows_k), len(cols_k)
    if r_cnt < 2 or c_cnt < 2:
        return {"method": method, "p": None, "note": "Need at least 2x2 contingency table."}
    mat = [[0] * c_cnt for _ in range(r_cnt)]
    ri = {k: i for i, k in enumerate(rows_k)}
    ci = {k: j for j, k in enumerate(cols_k)}
    for a, b in zip(col_a, col_b):
        mat[ri[a]][ci[b]] += 1
    tot = sum(sum(row) for row in mat)
    r_sums = [sum(row) for row in mat]
    c_sums = [sum(mat[i][j] for i in range(r_cnt)) for j in range(c_cnt)]
    expected = [[r_sums[i] * c_sums[j] / tot for j in range(c_cnt)] for i in range(r_cnt)]
    min_exp = min(e for row in expected for e in row)
    if method == "auto":
        method = "fisher" if (r_cnt == 2 and c_cnt == 2 and min_exp < 5.0) else "chi_square"
    if method == "fisher":
        if r_cnt != 2 or c_cnt != 2:
            raise ValueError("Exact Fisher test only supports 2x2 contingency tables.")
        a11, a12 = mat[0][0], mat[0][1]
        a21, a22 = mat[1][0], mat[1][1]
        if _sp_stats is not None:
            oddr, p_val = _sp_stats.fisher_exact([[a11, a12], [a21, a22]])
            oddr, p_val = float(oddr), float(p_val)
        else:
            def _hg(x: int) -> float:
                return math.exp(
                    math.lgamma(r_sums[0] + 1) + math.lgamma(r_sums[1] + 1)
                    + math.lgamma(c_sums[0] + 1) + math.lgamma(c_sums[1] + 1)
                    - math.lgamma(tot + 1) - math.lgamma(x + 1) - math.lgamma(r_sums[0] - x + 1)
                    - math.lgamma(c_sums[0] - x + 1) - math.lgamma(r_sums[1] - c_sums[0] + x + 1)
                )
            p_obs = _hg(a11)
            lo = max(0, c_sums[0] - r_sums[1])
            hi = min(r_sums[0], c_sums[0])
            p_val = min(1.0, sum(_hg(x) for x in range(lo, hi + 1) if _hg(x) <= p_obs + 1e-12))
            oddr = (a11 * a22) / (a12 * a21) if (a12 * a21) > 0 else None
        # Woolf log-OR CI (with Haldane +0.5 if any zero cell)
        w11, w12, w21, w22 = (a11 + 0.5, a12 + 0.5, a21 + 0.5, a22 + 0.5) if 0 in (a11, a12, a21, a22) else (a11, a12, a21, a22)
        lor = math.log((w11 * w22) / (w12 * w21))
        se_lor = math.sqrt(1 / w11 + 1 / w12 + 1 / w21 + 1 / w22)
        return {"method": "fisher", "n": tot, "p": p_val, "odds_ratio": oddr, "or_ci_low": math.exp(lor - 1.96 * se_lor), "or_ci_high": math.exp(lor + 1.96 * se_lor), "min_expected": min_exp}
    chi2 = sum(((mat[i][j] - expected[i][j]) ** 2) / expected[i][j] for i in range(r_cnt) for j in range(c_cnt) if expected[i][j] > 0)
    df = (r_cnt - 1) * (c_cnt - 1)
    p_val = _chi2_sf(chi2, float(df))
    cramers_v = math.sqrt(chi2 / (tot * min(r_cnt - 1, c_cnt - 1))) if tot > 0 else 0.0
    return {"method": "chi_square", "n": tot, "stat": chi2, "df": df, "p": p_val, "cramers_v": cramers_v, "min_expected": min_exp}


def _invert_matrix(mat: list[list[float]]) -> list[list[float]]:
    n = len(mat)
    aug = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(mat)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            raise ValueError("Singular design matrix in OLS.")
        aug[col], aug[piv] = aug[piv], aug[col]
        div = aug[col][col]
        aug[col] = [v / div for v in aug[col]]
        for r in range(n):
            if r != col and aug[r][col] != 0.0:
                fac = aug[r][col]
                aug[r] = [aug[r][c] - fac * aug[col][c] for c in range(2 * n)]
    return [row[n:] for row in aug]


def ols_regression(y: list[float], X_cols: dict[str, list[float]], alpha: float = 0.05) -> dict[str, Any]:
    names = ["intercept"] + list(X_cols.keys())
    n = len(y)
    p = len(names)
    if n <= p + 1:
        return {"method": "ols", "n": n, "p_params": p, "note": "Insufficient rows for OLS."}
    X = [[1.0] + [X_cols[k][i] for k in X_cols] for i in range(n)]
    XtX = [[sum(X[i][a] * X[i][b] for i in range(n)) for b in range(p)] for a in range(p)]
    Xty = [sum(X[i][a] * y[i] for i in range(n)) for a in range(p)]
    XtX_inv = _invert_matrix(XtX)
    beta = [sum(XtX_inv[a][b] * Xty[b] for b in range(p)) for a in range(p)]
    yhat = [sum(X[i][j] * beta[j] for j in range(p)) for i in range(n)]
    resid = [y[i] - yhat[i] for i in range(n)]
    ym = statistics.mean(y)
    sst = sum((yi - ym) ** 2 for yi in y)
    sse = sum(e * e for e in resid)
    df_res = n - p
    mse = sse / df_res
    r2 = 1.0 - sse / sst if sst > 0 else 0.0
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / df_res if df_res > 0 else r2

    # Leverage h_ii, HC3 robust covariance, Cook's D
    h_vals = [sum(X[i][a] * XtX_inv[a][b] * X[i][b] for a in range(p) for b in range(p)) for i in range(n)]
    meat = [[0.0] * p for _ in range(p)]
    cooks = []
    for i in range(n):
        denom = max(1e-8, 1.0 - h_vals[i])
        w = (resid[i] / denom) ** 2
        for a in range(p):
            for b in range(p):
                meat[a][b] += w * X[i][a] * X[i][b]
        cd = ((resid[i] ** 2) / (p * mse)) * (h_vals[i] / (denom ** 2)) if mse > 0 else 0.0
        cooks.append(cd)
    tmp = [[sum(XtX_inv[a][k] * meat[k][b] for k in range(p)) for b in range(p)] for a in range(p)]
    hc3_cov = [[sum(tmp[a][k] * XtX_inv[k][b] for k in range(p)) for b in range(p)] for a in range(p)]

    t_crit = _t_ppf(1.0 - alpha / 2.0, float(df_res))
    coefs = []
    for j, nm in enumerate(names):
        se_ols = math.sqrt(max(0.0, mse * XtX_inv[j][j]))
        se_hc3 = math.sqrt(max(0.0, hc3_cov[j][j]))
        t_hc3 = beta[j] / se_hc3 if se_hc3 > 0 else None
        p_hc3 = _t_sf_two_sided(t_hc3, float(df_res)) if t_hc3 is not None else None
        coefs.append({
            "term": nm, "estimate": beta[j], "se_ols": se_ols, "se_hc3": se_hc3,
            "t_hc3": t_hc3, "p_hc3": p_hc3,
            "ci_low_hc3": beta[j] - t_crit * se_hc3, "ci_high_hc3": beta[j] + t_crit * se_hc3,
        })

    # Ramsey RESET-2 (add yhat^2)
    reset_p = None
    try:
        aug_cols = dict(X_cols)
        aug_cols["__yhat2__"] = [yh * yh for yh in yhat]
        X2 = [[1.0] + [aug_cols[k][i] for k in aug_cols] for i in range(n)]
        p2 = p + 1
        XtX2 = [[sum(X2[i][a] * X2[i][b] for i in range(n)) for b in range(p2)] for a in range(p2)]
        Xty2 = [sum(X2[i][a] * y[i] for i in range(n)) for a in range(p2)]
        b2 = [sum(_invert_matrix(XtX2)[a][b] * Xty2[b] for b in range(p2)) for a in range(p2)]
        sse2 = sum((y[i] - sum(X2[i][j] * b2[j] for j in range(p2))) ** 2 for i in range(n))
        if sse2 > 0 and n > p2:
            f_reset = max(0.0, ((sse - sse2) / 1.0) / (sse2 / (n - p2)))
            reset_p = _f_sf(f_reset, 1.0, float(n - p2))
    except Exception:
        reset_p = None

    high_cook = [i for i, cd in enumerate(cooks) if cd > 4.0 / n]
    return {
        "method": "ols", "n": n, "df_residual": df_res, "r2": r2, "adj_r2": adj_r2,
        "coefficients": coefs,
        "residual_normality": check_normality(resid),
        "cooks_d_high_indices": high_cook,
        "cooks_d_threshold": 4.0 / n,
        "reset2_p": reset_p,
    }


# ---------------------------------------------------------------------------
# Reproducible pure-SVG group-comparison evidence chart
# ---------------------------------------------------------------------------

def render_group_svg(title: str, groups: dict[str, list[float]], y_label: str) -> tuple[str, str]:
    """Generate clean pure-SVG mean + 95% CI + data points chart with embedded data_hash."""
    payload = json.dumps({"title": title, "y_label": y_label, "groups": groups}, sort_keys=True, ensure_ascii=False)
    data_hash = sha256_bytes(payload.encode("utf-8"))
    keys = [k for k in groups if groups[k]]
    all_v = [v for k in keys for v in groups[k]]
    if not keys or not all_v:
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="520" height="200" data-hash="{data_hash}"><text x="20" y="100" font-size="14">No numeric data to plot</text></svg>\n'
        return svg, data_hash
    W, H = 640, 380
    ml, mr, mt, mb = 74, 30, 52, 60
    pw, ph = W - ml - mr, H - mt - mb
    vmin, vmax = min(all_v), max(all_v)
    span = vmax - vmin if vmax > vmin else max(1.0, abs(vmin) * 0.2 or 1.0)
    ymin, ymax = vmin - 0.12 * span, vmax + 0.12 * span
    palette = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]

    def sy(v: float) -> float:
        return mt + ph * (1.0 - (v - ymin) / (ymax - ymin))

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" data-hash="{data_hash}">',
        f'<metadata>data_hash={data_hash}</metadata>',
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>',
        f'<text x="{W/2:.1f}" y="28" text-anchor="middle" font-family="sans-serif" font-size="15" font-weight="bold" fill="#1a1a1a">{esc(title)}</text>',
        f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt+ph}" stroke="#333333" stroke-width="1.5"/>',
        f'<line x1="{ml}" y1="{mt+ph}" x2="{ml+pw}" y2="{mt+ph}" stroke="#333333" stroke-width="1.5"/>',
        f'<text x="20" y="{mt+ph/2:.1f}" transform="rotate(-90 20 {mt+ph/2:.1f})" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#333333">{esc(y_label)}</text>',
    ]
    for t_i in range(5):
        yv = ymin + (ymax - ymin) * t_i / 4.0
        yy = sy(yv)
        parts.append(f'<line x1="{ml-5}" y1="{yy:.1f}" x2="{ml}" y2="{yy:.1f}" stroke="#333333"/>')
        parts.append(f'<text x="{ml-9}" y="{yy+4:.1f}" text-anchor="end" font-family="sans-serif" font-size="11" fill="#444444">{yv:.3g}</text>')

    step = pw / max(1, len(keys))
    for gi, gk in enumerate(keys):
        vals = groups[gk]
        cx = ml + step * (gi + 0.5)
        col = palette[gi % len(palette)]
        m = statistics.mean(vals)
        sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
        ci = (_t_ppf(0.975, len(vals) - 1) * sd / math.sqrt(len(vals))) if (len(vals) > 1 and sd > 0) else 0.0
        for pi, v in enumerate(vals[:200]):
            jx = cx + (((pi % 7) - 3) * 4.5)
            parts.append(f'<circle cx="{jx:.1f}" cy="{sy(v):.1f}" r="3.2" fill="{col}" fill-opacity="0.45"/>')
        y_lo, y_hi, y_m = sy(m - ci), sy(m + ci), sy(m)
        parts.append(f'<line x1="{cx:.1f}" y1="{y_lo:.1f}" x2="{cx:.1f}" y2="{y_hi:.1f}" stroke="#111111" stroke-width="2"/>')
        parts.append(f'<line x1="{cx-10:.1f}" y1="{y_lo:.1f}" x2="{cx+10:.1f}" y2="{y_lo:.1f}" stroke="#111111" stroke-width="1.8"/>')
        parts.append(f'<line x1="{cx-10:.1f}" y1="{y_hi:.1f}" x2="{cx+10:.1f}" y2="{y_hi:.1f}" stroke="#111111" stroke-width="1.8"/>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{y_m:.1f}" r="5.5" fill="{col}" stroke="#111111" stroke-width="1.5"/>')
        parts.append(f'<text x="{cx:.1f}" y="{mt+ph+22}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#222222">{esc(str(gk))} (n={len(vals)})</text>')
    parts.append("</svg>\n")
    return "\n".join(parts), data_hash
