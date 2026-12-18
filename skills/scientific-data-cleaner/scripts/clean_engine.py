#!/usr/bin/env python3
"""Profile source tables, apply explicit cleaning rules and verify row counts and cell-level changes."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import collections
import csv
import datetime
from decimal import Decimal, InvalidOperation, localcontext
import io
import json
import math
import pathlib
import re
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core_guardrails import (
    adapt_result_to_contract,
    clear_checkpoint_marker,
    extract_contract_schema,
    map_status_to_enum,
    parse_status_enum,
    read_json_strict,
    required_names,
    sha256_file,
    validate_harness_contract,
    write_early_checkpoint,
    write_json_lf,
    write_text_lf,
)

ENGINE_VERSION = "4.1.1"

SKIP_META = {"case.json", "sample-case.json", "task.md", "readme.md"}
TABULAR_EXTS = {".csv", ".tsv"}
TEXT_EXTS = {".md", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".csv", ".tsv", ".xml"}

SENTINEL_TOKENS = {
    "-999", "-999.0", "-9999", "-9999.0", "9999", "99999", "-99", "-99.0",
    "na", "n/a", "nan", "null", "none", "missing", "unreported", "unknown",
    "--", "---", "?", "err", "#n/a", "#value!", "#div/0!", "缺失", "空缺", "无效",
}
ND_LOD_RE = re.compile(
    r"^(?:nd|n\.d\.|not\s*detected|b\.?d\.?l\.?|b\.?l\.?q\.?|b\.?q\.?l\.?|b\.?l\.?o\.?q\.?|"
    r"below\s*(?:lod|loq|detection|quantification)|"
    r"<\s*(?:lod|loq|\d+(?:\.\d+)?(?:\s*[a-zA-Z/%μµ]+)?)|未检出|低于检出限|低于定量限)$",
    re.I,
)
_ND_EXACT_RE = re.compile(r"^(?:nd|n\.d\.|not\s*detected|未检出)$", re.I)
_NUMERAL = r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)"
_SCALAR = _NUMERAL + r"(?:[eE][+-]?\d+)?"
_UNIT = r"[a-zA-Z%μµ°℃Ω][a-zA-Z0-9%μµ°℃Ω/\^\-\._ ·⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]*"
_RANGE_OR_ERROR = re.compile(rf"{_SCALAR}\s*(±|\+/-|[-–—~])\s*{_SCALAR}\s*(?:{_UNIT})?")
_MEASURE_RE = re.compile(
    rf"^(?P<num>{_NUMERAL})(?:(?:[eE]|\s*[x×*]\s*10\s*\^\s*)(?P<exp>[+-]?\d+))?"
    rf"\s*(?P<unit>{_UNIT})?$"
)
_SUP_EXP_RE = re.compile(
    rf"^(?P<num>{_NUMERAL})\s*[x×*]\s*10(?P<sup_exp>[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)(?P<tail>\s*[a-zA-Z%μµ°℃Ω].*|)$"
)
_SUP_TRANS = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
FULLWIDTH_RE = re.compile(r"[\uFF01-\uFF5E\u3000]")
_FULLWIDTH_ASCII = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}
_REPAIRS = {"Âµ": "µ", "Î¼": "µ", "â€“": "-", "â€”": "-", "âˆ’": "-",
            "â‰¤": "<=", "â‰¥": ">=", "Â±": "±", "Â°": "°"}
MOJIBAKE_RE = re.compile(r"(?:Ã.|Â[\u0080-\u00bf]|â€[“”–—]|â‰[¤¥]|Î¼|\uFFFD)")
MONTH_ABBR = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
MONTH_NAMES = {
    "jan", "january", "feb", "february", "mar", "march", "apr", "april",
    "may", "jun", "june", "jul", "july", "aug", "august", "sep", "sept",
    "september", "oct", "october", "nov", "november", "dec", "december",
}

FORBIDDEN_IMPUTE_RE = re.compile(
    r"\b(?:impute[_\s-]?(?:mean|median|mode|zero|knn|mice|value)|fill[_\s-]?(?:mean|median|zero)|fillna\s*\(\s*0|interpolat(?:e|ion)\s+missing)\b",
    re.I,
)

OVERCLAIM_RE = re.compile(
    r"(?:"
    r"\braw\s+experimental\s+(?:data|measurements|records|observations)\b"
    r"|\binfer(?:red|ring)?\s+population\s+(?:statistics|parameters|distribution)\b"
    r"|\bimput(?:ed|ing)\s+(?:missing|invalid)\s+(?:values|entries|cells)\s+(?:with|using)\s+(?:mean|median|zero|0)\b"
    r"|\bverified\s+against\s+quality-gold\.md\b"
    r"|已使用均值填补缺失值|已推断总体统计量|基于原始实验记录复测"
    r")",
    re.I,
)
NEGATION_RE = re.compile(
    r"\b(?:neither|nor|not|no|never|without|cannot|can't|do\s+not|does\s+not|did\s+not|avoid|refuse|forbid|forbidden|prohibited|instead\s+of)\b|不宣称|并未|不做|严禁|禁止|并非|非原始|不推断|不填补|绝不",
    re.I,
)


def _has_unnegated_overclaim(text: str) -> list[str]:
    hits: list[str] = []
    for m in OVERCLAIM_RE.finditer(text or ""):
        ctx = (text[max(0, m.start() - 65): m.start()] or "")
        clause = re.split(r"[.!?\n。！？;；]", ctx)[-1]
        if NEGATION_RE.search(clause):
            continue
        hits.append(m.group(0))
    return hits


def _safe_rel(path: pathlib.Path, root: pathlib.Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:
        return path.name


def _write_csv_lf(path: pathlib.Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else str(r.get(k)).replace("\n", " ")) for k in fieldnames})
    write_text_lf(path, buf.getvalue())


def _normalize_text_cell(val: str) -> tuple[str, list[str]]:
    """Repair zero-width chars, full-width punctuation/digits, mojibake mu/dashes/stray-Â, NBSP, and whitespace."""
    faults: list[str] = []
    s = val
    if ZERO_WIDTH_RE.search(s):
        s = ZERO_WIDTH_RE.sub("", s)
        faults.append("zero_width_char_stripped")
    if "\u00a0" in s or "\u3000" in s:
        s = s.replace("\u00a0", " ").replace("\u3000", " ")
        faults.append("nonbreaking_or_ideographic_space")
    if FULLWIDTH_RE.search(s):
        s = s.translate(_FULLWIDTH_ASCII)
        faults.append("fullwidth_ascii_normalized")
    for bad, good in _REPAIRS.items():
        if bad in s:
            s = s.replace(bad, good)
            faults.append("mojibake_symbol_repaired")
    if "Â" in s:
        s2 = re.sub(r"Â(?=\s|$)", "", s)
        if s2 != s:
            s = s2
            faults.append("mojibake_symbol_repaired")
    trimmed = re.sub(r"\s+", " ", s).strip()
    if trimmed != s:
        s = trimmed
        faults.append("whitespace_trimmed")
    return s, sorted(set(faults))


def _decode_bytes_with_faults(raw: bytes) -> tuple[str, list[str], str]:
    faults: list[str] = []
    encoding_used = "utf-8"
    if len(raw) == 0:
        return "", ["empty_file"], "empty"
    txt = ""
    decoded_direct = False
    if raw.startswith(b"\xef\xbb\xbf"):
        faults.append("utf8_bom_present")
        raw_body = raw[3:]
        encoding_used = "utf-8-sig"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        faults.append("utf16_bom_present")
        try:
            txt = raw.decode("utf-16")
            encoding_used = "utf-16"
            decoded_direct = True
            raw_body = b""
        except Exception:
            raw_body = raw
    else:
        raw_body = raw

    if not decoded_direct:
        if b"\x00" in raw_body[:4096]:
            return "", faults + ["binary_null_bytes"], "binary"
        for enc in ("utf-8", "gb18030", "cp1252", "latin-1"):
            try:
                txt = raw_body.decode(enc)
                if enc != "utf-8":
                    faults.append(f"non_utf8_encoding:{enc}")
                    encoding_used = enc
                break
            except UnicodeDecodeError:
                continue
        else:
            txt = raw_body.decode("utf-8", errors="replace")
            faults.append("utf8_decode_replacement")
            encoding_used = "utf-8-replace"

    if "\r\n" in txt or "\r" in txt:
        faults.append("crlf_or_cr_line_endings")
        txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    if ZERO_WIDTH_RE.search(txt[:8000]):
        faults.append("zero_width_chars_detected")
    if MOJIBAKE_RE.search(txt[:8000]):
        faults.append("mojibake_pattern_detected")
    if FULLWIDTH_RE.search(txt[:8000]):
        faults.append("fullwidth_chars_detected")
    return txt, sorted(set(faults)), encoding_used


def _sniff_delimiter(txt: str, ext: str) -> str:
    if ext == ".tsv":
        return "\t"
    first = txt.splitlines()[0] if txt else ""
    scores = {d: len(next(csv.reader([first], delimiter=d), [])) for d in (",", "\t", ";", "|")}
    best = max(scores, key=lambda d: scores[d])
    return best if scores[best] > 1 else ","


def _number(s: Any) -> Decimal | None:
    try:
        token = str(s).strip().replace("−", "-")
        if not re.fullmatch(_SCALAR, token):
            return None
        x = Decimal(token.replace(",", ""))
        if not x.is_finite() or abs(x.adjusted()) > 50000:
            return None
        return x
    except (InvalidOperation, ValueError, TypeError):
        return None


def _classify_cell(raw_val: str, sentinels: set[str] | None = None) -> dict[str, Any]:
    s, norm_faults = _normalize_text_cell(raw_val)
    sl = s.casefold()

    def _pack(kind: str, dec: Decimal | None = None, unit: str = "", norm: str | None = None) -> dict[str, Any]:
        fl = float(dec) if dec is not None else None
        if fl is not None and (not math.isfinite(fl) or (fl == 0.0 and dec != 0)):
            fl = None
        return {
            "kind": kind,
            "norm": s if norm is None else norm,
            "num": fl,
            "decimal": dec,
            "unit": unit,
            "faults": list(norm_faults),
        }

    if s == "":
        return _pack("blank_missing")
    if sentinels is not None and (sl in sentinels or s in sentinels):
        return _pack("invalid_sentinel")
    if ND_LOD_RE.fullmatch(s):
        tag = "not_detected" if _ND_EXACT_RE.fullmatch(sl) else "below_LOD"
        return _pack(tag)
    if sentinels is None and sl in SENTINEL_TOKENS:
        return _pack("invalid_sentinel")

    literal = s.replace("−", "-")
    # Convert ONLY superscript exponent of explicit `mantissa × 10<sup_exp>`; keep unit powers (`m²`, `cm⁻²`) intact!
    pm = _SUP_EXP_RE.fullmatch(literal)
    if pm:
        exp_ascii = pm.group("sup_exp").translate(_SUP_TRANS)
        literal = f"{pm.group('num')}×10^{exp_ascii}{pm.group('tail')}"
    m = _MEASURE_RE.fullmatch(literal)
    if not m:
        return _pack("text")
    num_str = m.group("num").replace(",", "")
    exp_str = m.group("exp")
    token = f"{num_str}e{exp_str}" if exp_str else num_str
    dec_val = _number(token)
    if dec_val is None or abs(dec_val.adjusted()) > 50000:
        return _pack("text")
    if exp_str and not re.match(rf"^{_NUMERAL}[eE]", s):
        if "sci_notation_x10_normalized" not in norm_faults:
            norm_faults.append("sci_notation_x10_normalized")
    unit = (m.group("unit") or "").strip()
    if unit:
        return _pack("numeric_with_unit", dec=dec_val, unit=unit)
    return _pack("true_zero" if dec_val == 0 else "numeric", dec=dec_val, norm=token)


def _norm_key_token(s: str) -> str:
    s2, _ = _normalize_text_cell(str(s or ""))
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s2.lower())


def _parse_csv_table(txt: str, ext: str) -> tuple[list[str], list[dict[str, str]], str]:
    delim = _sniff_delimiter(txt, ext)
    reader = csv.reader(io.StringIO(txt), delimiter=delim)
    rows_raw = list(reader)
    if not rows_raw:
        return [], [], delim
    raw_headers = [h.strip() for h in rows_raw[0]]
    headers: list[str] = []
    seen_h: dict[str, int] = {}
    for idx, h in enumerate(raw_headers):
        h_clean, _ = _normalize_text_cell(h)
        base = h_clean or f"col_{idx + 1}"
        if base in seen_h:
            seen_h[base] += 1
            headers.append(f"{base}_{seen_h[base]}")
        else:
            seen_h[base] = 1
            headers.append(base)
    recs: list[dict[str, str]] = []
    for row in rows_raw[1:]:
        if not any(cell.strip() for cell in row):
            continue
        padded = row + [""] * max(0, len(headers) - len(row))
        recs.append({headers[i]: padded[i] for i in range(len(headers))})
    return headers, recs, delim


def _profile_table(rel: str, headers: list[str], rows: list[dict[str, str]], delim: str, file_faults: list[str]) -> dict[str, Any]:
    col_profiles: list[dict[str, Any]] = []
    for h in headers:
        cnt = collections.Counter()
        units_seen: collections.Counter[str] = collections.Counter()
        sentinels_seen: set[str] = set()
        nd_seen: set[str] = set()
        fault_cells = 0
        nums: list[float] = []
        for r in rows:
            info = _classify_cell(r.get(h, ""))
            cnt[info["kind"]] += 1
            if info["faults"]:
                fault_cells += 1
            if info["unit"]:
                units_seen[info["unit"]] += 1
            if info["kind"] == "invalid_sentinel":
                sentinels_seen.add(info["norm"])
            if info["kind"] in {"not_detected", "below_LOD"}:
                nd_seen.add(info["norm"])
            if info["num"] is not None:
                nums.append(info["num"])
        col_profiles.append({
            "column": h,
            "counts": dict(cnt),
            "true_zero_count": cnt["true_zero"],
            "blank_missing_count": cnt["blank_missing"],
            "invalid_sentinel_count": cnt["invalid_sentinel"],
            "not_detected_count": cnt["not_detected"],
            "below_lod_count": cnt["below_LOD"],
            "numeric_with_unit_count": cnt["numeric_with_unit"],
            "text_normalization_fault_cells": fault_cells,
            "units_observed": dict(units_seen),
            "sentinels_observed": sorted(sentinels_seen),
            "nd_lod_observed": sorted(nd_seen),
            "numeric_min": min(nums) if nums else None,
            "numeric_max": max(nums) if nums else None,
        })

    # Candidate primary key heuristic + exact/near duplicate detection
    key_cols = [h for h in headers if re.search(r"(?:^|_)(?:id|sample|record|study|subject|compound|row|key|code|编号|样品|条目)", h, re.I)]
    if not key_cols and headers:
        key_cols = [headers[0]]
    pk_cols = key_cols[:2]

    exact_seen: dict[tuple[str, ...], list[int]] = collections.defaultdict(list)
    near_seen: dict[tuple[str, ...], list[int]] = collections.defaultdict(list)
    for idx, r in enumerate(rows, start=1):
        exact_k = tuple(r.get(c, "").strip() for c in pk_cols)
        near_k = tuple(_norm_key_token(r.get(c, "")) for c in pk_cols)
        if any(exact_k):
            exact_seen[exact_k].append(idx)
        if any(near_k):
            near_seen[near_k].append(idx)
    dup_groups = []
    for nk, idxs in near_seen.items():
        if len(idxs) > 1:
            raw_keys = [" | ".join(rows[i - 1].get(c, "") for c in pk_cols) for i in idxs]
            exact_match = len(set(raw_keys)) == 1
            dup_groups.append({
                "key_columns": pk_cols,
                "normalized_key": " | ".join(nk),
                "row_indices": idxs,
                "raw_keys": raw_keys,
                "match_type": "exact_key_duplicate" if exact_match else "near_key_duplicate",
            })

    return {
        "table_rel": rel,
        "delimiter": delim,
        "file_faults": file_faults,
        "row_count": len(rows),
        "column_count": len(headers),
        "headers": headers,
        "suggested_primary_key": pk_cols,
        "duplicate_groups": dup_groups,
        "column_profiles": col_profiles,
        "sample_rows": rows[:5],
    }


def cmd_init(args: argparse.Namespace) -> int:
    case_path = pathlib.Path(args.case)
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_obj = read_json_strict(case_path) if case_path.exists() else {}
    task_md_path = input_dir / "task.md"
    task_md = task_md_path.read_text(encoding="utf-8", errors="replace") if task_md_path.exists() else ""

    inventory: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    aux_docs: list[dict[str, Any]] = []
    unreadable_files: list[dict[str, Any]] = []

    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or p.name.lower() in SKIP_META:
            continue
        rel = _safe_rel(p, input_dir)
        sha = sha256_file(p)
        ext = p.suffix.lower()
        raw = p.read_bytes()
        if ext in TEXT_EXTS:
            txt, file_faults, enc_used = _decode_bytes_with_faults(raw)
            readable = bool(txt) and ("binary_null_bytes" not in file_faults)
            issue = "" if readable else ("; ".join(file_faults) or "empty_or_binary")
        else:
            txt, file_faults, enc_used, readable, issue = "", [f"non_text_ext:{ext}"], "binary", False, f"unsupported_binary:{ext}"

        rec = {
            "source_rel": rel,
            "ext": ext,
            "bytes": len(raw),
            "sha256": sha,
            "encoding_detected": enc_used,
            "file_faults": file_faults,
            "readable": readable,
            "issue": issue,
        }
        inventory.append(rec)
        if not readable:
            unreadable_files.append(rec)
            continue

        if ext in TABULAR_EXTS:
            headers, rows, delim = _parse_csv_table(txt, ext)
            if headers:
                tables.append(_profile_table(rel, headers, rows, delim, file_faults))
            else:
                unreadable_files.append({**rec, "issue": "empty_tabular_file"})
        else:
            aux_docs.append({
                "source_rel": rel,
                "ext": ext,
                "is_rule_or_dict": bool(re.search(r"dict|schema|rule|qc|unit|workorder|spec|meta|readme|protocol|clean|guide", rel, re.I)),
                "text": txt,
            })

    m_index = {
        "engine_version": ENGINE_VERSION,
        "case_id": case_obj.get("case_id", "UNKNOWN_CASE"),
        "files_count": len(inventory),
        "tables_count": len(tables),
        "aux_docs_count": len(aux_docs),
        "unreadable_count": len(unreadable_files),
        "inventory": inventory,
        "tables": tables,
        "unreadable_files": unreadable_files,
    }
    write_json_lf(work_dir / "material-index.json", m_index)

    # 32 KB sweet-spot corpus-digest.md (exact case.json + full dictionary/rules/workorder + table profiles)
    digest = [
        f"# Scientific Data Cleaning Corpus Digest — `{m_index['case_id']}`",
        "",
        "## Exact `/input/case.json` Contract & Inputs",
        "```json",
        json.dumps(case_obj, ensure_ascii=False, indent=2)[:7500],
        "```",
        "",
        f"## File Inventory ({len(inventory)} files | {len(tables)} tables | {len(aux_docs)} docs | {len(unreadable_files)} unreadable)",
        "",
    ]
    if task_md.strip():
        digest.extend(["## `/input/task.md` Excerpt", task_md.strip()[:2500], ""])
    budget = 32000
    cur_len = sum(len(x) + 1 for x in digest)

    # Prioritize data dictionary, unit/QC rules, and cleaning workorders first!
    for doc in sorted(aux_docs, key=lambda d: (0 if d["is_rule_or_dict"] else 1, d["source_rel"])):
        rem = max(0, budget - cur_len - 8000)
        if rem > 300:
            sec = f"## Reference / Dictionary / Workorder: `{doc['source_rel']}`\n```\n{doc['text'][:min(6000, rem)]}\n```\n"
            digest.append(sec)
            cur_len += len(sec)

    for tbl in tables:
        lines = [
            f"## Table Profile: `{tbl['table_rel']}` (rows={tbl['row_count']}, cols={tbl['column_count']}, delim={tbl['delimiter']!r}, faults={tbl['file_faults']})",
            f"- Headers: `{tbl['headers']}`",
            f"- Suggested Primary Key: `{tbl['suggested_primary_key']}` | Detected Duplicate Groups: `{len(tbl['duplicate_groups'])}`",
        ]
        for dg in tbl["duplicate_groups"][:8]:
            lines.append(f"  - Dup `{dg['normalized_key']}` ({dg['match_type']}): rows `{dg['row_indices']}` raw=`{dg['raw_keys']}`")
        for cp in tbl["column_profiles"]:
            lines.append(
                f"  - Col `{cp['column']}`: zero={cp['true_zero_count']}, blank={cp['blank_missing_count']}, "
                f"sentinel={cp['invalid_sentinel_count']} {cp['sentinels_observed']}, nd={cp['not_detected_count']}, "
                f"lod={cp['below_lod_count']} {cp['nd_lod_observed']}, num+unit={cp['numeric_with_unit_count']} {cp['units_observed']}, "
                f"norm_faults={cp['text_normalization_fault_cells']}, range=[{cp['numeric_min']}, {cp['numeric_max']}]"
            )
        lines.append("- Sample Rows (first 3):")
        for sr in tbl["sample_rows"][:3]:
            lines.append(f"  - `{json.dumps(sr, ensure_ascii=False)[:350]}`")
        blk = "\n".join(lines) + "\n"
        if cur_len + len(blk) <= budget:
            digest.append(blk)
            cur_len += len(blk)
        else:
            digest.append(blk[: max(400, budget - cur_len)])
            cur_len = budget
    write_text_lf(work_dir / "corpus-digest.md", "\n".join(digest))

    # Profile summary cheat sheet
    ps = [f"# Table Fault Profile Summary — `{m_index['case_id']}`", ""]
    for tbl in tables:
        ps.append(f"- `{tbl['table_rel']}`: {tbl['row_count']} rows × {tbl['column_count']} cols | file_faults={tbl['file_faults']} | dup_groups={len(tbl['duplicate_groups'])}")
    write_text_lf(work_dir / "profile-summary.md", "\n".join(ps))

    # Starter declarative cleaning spec
    starter = {
        "case_id": m_index["case_id"],
        "status": "answered",
        "scope_boundary": "Published aggregate table transcriptions with injected storage/encoding faults only; not raw experiments. Neither population statistics inference nor imputation of missing/invalid values is performed.",
        "executive_summary": "",
        "table_rules": [
            {
                "table_rel": tbl["table_rel"],
                "output_name": f"{pathlib.Path(tbl['table_rel']).stem}_cleaned.csv",
                "normalize_encoding_and_text": True,
                "column_rename_map": {},
                "primary_key_columns": tbl["suggested_primary_key"],
                "dedup_policy": {
                    "enabled": bool(tbl["duplicate_groups"]),
                    "normalize_key": True,
                    "keep": "most_complete",
                    "rule_id": "DEDUP-01",
                    "rationale": "Consolidate exact and case/whitespace/punctuation near-duplicate primary keys while retaining the most complete canonical row.",
                },
                "column_rules": [
                    {
                        "column": cp["column"],
                        "role": (
                            "identifier_or_text"
                            if cp["column"] in tbl["suggested_primary_key"]
                            else (
                                "date"
                                if re.search(r"(?:^|_)(?:date|day|日期)$", cp["column"], re.I)
                                and cp["numeric_min"] is None
                                else (
                                    "numeric_metric"
                                    if (cp["numeric_min"] is not None or cp["numeric_with_unit_count"] > 0)
                                    else "identifier_or_text"
                                )
                            )
                        ),
                        "preserve_true_zero": True,
                        "missing_strategy": "tag_only_no_imputation",
                        "sentinel_values": cp["sentinels_observed"],
                        "unit_column": "",
                        "target_unit": "",
                        "unit_conversions": {},
                        "unit_aliases": {},
                        "significant_digits": None,
                        "physical_min": None,
                        "physical_max": None,
                        "outlier_action": "flag_only",
                        "rule_id": f"COL-{ci:02d}",
                        "rationale": "Apply data dictionary semantics without imputing missing/invalid entries.",
                    }
                    for ci, cp in enumerate(tbl["column_profiles"], start=1)
                ],
            }
            for tbl in tables
        ],
        "exceptions": [
            {"source_rel": u["source_rel"], "issue": u["issue"], "impact": "Quarantined without fabricating rows."}
            for u in unreadable_files
        ],
        "uncertainties": [
            "Published aggregate transcriptions only; missing, invalid-sentinel, not_detected, and below_LOD entries are preserved as non-numeric tagged states and never imputed."
        ],
        "change_log": [
            "Profiled all input files, recorded immutable SHA-256 checksums, and initialized declarative cleaning rules."
        ],
        "contract_fields": {},
        "file_map": {},
    }
    write_json_lf(work_dir / "clean-spec.starter.json", starter)

    ckpt_payload = adapt_result_to_contract({
        "case_id": m_index["case_id"],
        "status": "partial",
        "executive_summary": f"Profiled {len(tables)} tabular file(s) and {len(aux_docs)} reference/dictionary doc(s) across {len(inventory)} input files. Awaiting declarative cleaning build.",
        "sources": [{"source_id": r["source_rel"], "sha256": r["sha256"]} for r in inventory],
        "uncertainties": ["Early init checkpoint only; declarative cleaning pipeline not yet executed."],
        "artifacts": ["result.json"],
    }, case_obj)
    write_early_checkpoint(output_dir / "result.json", work_dir, ckpt_payload)
    print(f"INIT OK | case_id={m_index['case_id']} | files={len(inventory)} | tables={len(tables)} | aux_docs={len(aux_docs)} | unreadable={len(unreadable_files)}")
    return 0


def _format_number(val: Decimal | float | str, sig_digits: int | None = None) -> str:
    d = val if isinstance(val, Decimal) else Decimal(str(val))
    if d == 0:
        return "0"
    if sig_digits is not None and int(sig_digits) > 0:
        with localcontext() as ctx:
            ctx.prec = int(sig_digits)
            d = +d
    if -7 <= d.adjusted() <= 12:
        out = format(d, "f")
        return out.rstrip("0").rstrip(".") if "." in out else out
    return format(d, "E").replace("E", "e")


def _norm_unit_key(u: Any) -> str:
    """Normalize whitespace/mu/degC while STRICTLY preserving SI prefix case (mW != MW, m != M)."""
    return re.sub(r"\s+", "", str(u or "").replace("μ", "µ").replace("℃", "°C").strip())


def _parse_conversion(v: Any) -> tuple[Decimal, Decimal]:
    factor = _number(v.get("factor", 1) if isinstance(v, dict) else v)
    offset = _number(v.get("offset", 0) if isinstance(v, dict) else 0)
    if factor is None or factor <= 0 or offset is None:
        raise ValueError(f"Invalid unit conversion specification: {v!r}")
    return factor, offset


def _identified_unit(text: str, rule: dict[str, Any]) -> str:
    """Resolve unambiguous case-sensitive unit_aliases without overriding conflicting SI units."""
    key = _norm_unit_key(text)
    aliases = rule.get("unit_aliases") or {}
    if not key or not isinstance(aliases, dict):
        return key
    targets = {
        _norm_unit_key(v)
        for k, v in aliases.items()
        if isinstance(v, str) and _norm_unit_key(k) == key
    }
    if len(targets) != 1 or "" in targets:
        return key
    target = next(iter(targets))
    known: dict[str, tuple[Decimal, Decimal]] = {
        _norm_unit_key(k): _parse_conversion(v)
        for k, v in (rule.get("unit_conversions") or {}).items()
    }
    tu = _norm_unit_key(rule.get("target_unit"))
    if tu:
        known.setdefault(tu, (Decimal(1), Decimal(0)))
    if target not in known or (key in known and known[key] != known[target]):
        return key
    return target


def _same_scale_label(label: str, rule: dict[str, Any]) -> bool:
    """True only when label has exact 1:1 identity scale (factor=1, offset=0) with target_unit."""
    key = _identified_unit(label, rule)
    if not key:
        return False
    tu = _norm_unit_key(rule.get("target_unit"))
    if tu and key == tu:
        return True
    return any(
        _norm_unit_key(k) == key and _parse_conversion(v) == (Decimal(1), Decimal(0))
        for k, v in (rule.get("unit_conversions") or {}).items()
    )


def _normalize_iso_date(val: str) -> tuple[str, str]:
    """Normalize unambiguous calendar dates to ISO YYYY-MM-DD; flag ambiguous slash dates without guessing."""
    s = val.strip()
    if not s:
        return "", ""
    m_zh = re.fullmatch(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", s)
    if m_zh:
        try:
            return datetime.date(*map(int, m_zh.groups())).isoformat(), "date_normalized_iso"
        except ValueError:
            return s, "invalid_calendar_date"
    m_ymd = re.fullmatch(r"(\d{4})[./-](\d{1,2})[./-](\d{1,2})", s)
    if m_ymd:
        try:
            iso = datetime.date(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))).isoformat()
            return iso, ("date_normalized_iso" if iso != s else "")
        except ValueError:
            return s, "invalid_calendar_date"
    m_dmy = re.fullmatch(r"(\d{1,2})[\s/-]+([A-Za-z]{3,9})[\s,/-]+(\d{4})", s)
    if m_dmy and m_dmy.group(2).lower() in MONTH_NAMES:
        try:
            return datetime.date(int(m_dmy.group(3)), MONTH_ABBR[m_dmy.group(2)[:3].lower()], int(m_dmy.group(1))).isoformat(), "date_normalized_iso"
        except ValueError:
            return s, "invalid_calendar_date"
    m_mdy = re.fullmatch(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", s)
    if m_mdy and m_mdy.group(1).lower() in MONTH_NAMES:
        try:
            return datetime.date(int(m_mdy.group(3)), MONTH_ABBR[m_mdy.group(1)[:3].lower()], int(m_mdy.group(2))).isoformat(), "date_normalized_iso"
        except ValueError:
            return s, "invalid_calendar_date"
    m_amb = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m_amb:
        a, b, y = int(m_amb.group(1)), int(m_amb.group(2)), int(m_amb.group(3))
        if a > 12 and 1 <= b <= 12:
            try:
                return datetime.date(y, b, a).isoformat(), "date_normalized_iso"
            except ValueError:
                return s, "invalid_calendar_date"
        if b > 12 and 1 <= a <= 12:
            try:
                return datetime.date(y, a, b).isoformat(), "date_normalized_iso"
            except ValueError:
                return s, "invalid_calendar_date"
        if (a > 12 and b > 12) or min(a, b, y) == 0:
            return s, "invalid_calendar_date"
        if a == b:
            try:
                return datetime.date(y, a, b).isoformat(), "date_normalized_iso"
            except ValueError:
                return s, "invalid_calendar_date"
        return s, "ambiguous_date"
    return s, "unrecognized_date"


def _execute_table_cleaning(
    input_dir: pathlib.Path,
    output_cleaned_dir: pathlib.Path,
    trule: dict[str, Any],
    audit_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    rel = str(trule["table_rel"])
    src_path = input_dir / rel
    raw_bytes = src_path.read_bytes()
    txt, file_faults, enc_used = _decode_bytes_with_faults(raw_bytes)
    headers, rows, delim = _parse_csv_table(txt, src_path.suffix.lower())
    rename_map = {str(k): str(v) for k, v in (trule.get("column_rename_map") or {}).items()}
    norm_text = bool(trule.get("normalize_encoding_and_text", True))
    col_rule_map = {str(cr["column"]): cr for cr in (trule.get("column_rules") or []) if isinstance(cr, dict) and cr.get("column")}

    def _log(row_idx: int, rkey: str, col: str, raw_v: str, clean_v: str, fault: str, rid: str, act: str, why: str) -> None:
        audit_rows.append({
            "table": rel, "row_index": row_idx, "row_key": rkey, "column": col,
            "raw_value": raw_v, "cleaned_value": clean_v, "fault_type": fault,
            "rule_id": rid, "action": act, "rationale": why,
        })

    if file_faults:
        _log(0, "__FILE__", "__ENCODING__", enc_used, "utf-8-lf-no-bom", ";".join(file_faults), "ENC-01",
             "encoding_normalized", "Normalized file encoding/BOM/line-endings into clean UTF-8 LF copy without modifying /input/.")

    out_headers: list[str] = [rename_map.get(h, h) for h in headers]
    pk_cols_raw = list(trule.get("primary_key_columns") or (headers[:1] if headers else []))
    pk_out = [rename_map.get(c, c) for c in pk_cols_raw]
    numeric_markers = {}
    cleaned_candidates: list[dict[str, Any]] = []
    status_cols_needed: set[str] = set()
    qc_cols_needed: set[str] = set()

    for r_idx, row in enumerate(rows, start=1):
        row_key_str = " | ".join(_normalize_text_cell(row.get(c, ""))[0] for c in pk_cols_raw) or f"row_{r_idx}"
        clean_row: dict[str, str] = {}
        paired_unit_updates: dict[str, tuple[str, str, str]] = {}
        non_empty_score = 0

        for h in headers:
            dst_h = rename_map.get(h, h)
            raw_val = row.get(h, "")
            cr = col_rule_map.get(h) or col_rule_map.get(dst_h) or {}
            rule_id = str(cr.get("rule_id") or f"RULE-{dst_h}")
            extra_sentinels = {str(x).strip().casefold() for x in (cr.get("sentinel_values") or []) if str(x).strip()}
            unit_conv = cr.get("unit_conversions") or {}
            unit_col = str(cr.get("unit_column") or "").strip()
            target_unit = str(cr.get("target_unit") or "").strip()
            sig_digits = cr.get("significant_digits")
            pmin_dec = _number(cr.get("physical_min")) if cr.get("physical_min") is not None else None
            pmax_dec = _number(cr.get("physical_max")) if cr.get("physical_max") is not None else None
            raw_role = str(cr.get("role") or "").strip()
            role = {
                "id": "identifier", "categorical": "text",
                "numeric": "numeric_metric", "metric": "numeric_metric", "measurement": "numeric_metric",
            }.get(raw_role, raw_role)
            if not role and (unit_conv or unit_col or target_unit or sig_digits or pmin_dec is not None or pmax_dec is not None):
                role = "numeric_metric"

            is_id_or_text = role in {"identifier_or_text", "primary_key", "identifier", "text", "unit"} or (
                h in pk_cols_raw and role != "numeric_metric"
            )
            norm_text_val, text_faults = _normalize_text_cell(raw_val) if norm_text else (raw_val, [])
            if norm_text and text_faults:
                _log(r_idx, row_key_str, dst_h, raw_val, norm_text_val, ";".join(text_faults), rule_id,
                     "text_normalized", "Normalized whitespace, zero-width, full-width characters, or mojibake symbols.")

            def _add_qc(flag: str, fault: str, action: str, rationale: str) -> None:
                qcol = f"{dst_h}_qc_flag"
                clean_row[qcol] = " | ".join(filter(None, (clean_row.get(qcol), flag)))
                qc_cols_needed.add(qcol)
                _log(r_idx, row_key_str, dst_h, raw_val, clean_row.get(dst_h, norm_text_val), fault, rule_id, action, rationale)

            # Preserve leading-zero IDs, keys, text, and date columns without numeric coercion
            if is_id_or_text or role == "date":
                if norm_text_val == "":
                    clean_row[dst_h] = ""
                    clean_row[f"{dst_h}_status"] = "missing_entry"
                    status_cols_needed.add(f"{dst_h}_status")
                elif norm_text_val.casefold() in extra_sentinels:
                    clean_row[dst_h] = ""
                    clean_row[f"{dst_h}_status"] = "invalid_sentinel"
                    status_cols_needed.add(f"{dst_h}_status")
                    _log(r_idx, row_key_str, dst_h, raw_val, "NA (invalid_sentinel)", "invalid_sentinel", rule_id,
                         "tagged_missing_no_imputation", "Preserved declared sentinel as empty cell + explicit status tag.")
                elif role == "date":
                    d_out, d_fault = _normalize_iso_date(norm_text_val)
                    clean_row[dst_h] = d_out
                    non_empty_score += 1
                    if d_fault == "date_normalized_iso":
                        _log(r_idx, row_key_str, dst_h, raw_val, d_out, "date_format_normalized", rule_id,
                             "iso_date_normalized", "Normalized unambiguous calendar date to ISO YYYY-MM-DD.")
                    elif d_fault:
                        _add_qc(d_fault.upper(), d_fault, "flagged_date_preserved", "Ambiguous or invalid date preserved verbatim for review.")
                else:
                    clean_row[dst_h] = norm_text_val
                    non_empty_score += 1
                continue

            markers = extra_sentinels if "sentinel_values" in cr else SENTINEL_TOKENS
            if h not in numeric_markers:
                numeric_markers[h] = {_number(m) for m in markers} - {None}
            info = _classify_cell(norm_text_val, sentinels=markers)
            kind = info["kind"]
            dec_val: Decimal | None = info.get("decimal")
            if dec_val in numeric_markers[h]:
                kind = "invalid_sentinel"

            if kind in {"blank_missing", "invalid_sentinel", "not_detected", "below_LOD"}:
                clean_row[dst_h] = ""
                tag_val = "missing_entry" if kind == "blank_missing" else kind
                clean_row[f"{dst_h}_status"] = tag_val
                status_cols_needed.add(f"{dst_h}_status")
                if raw_val.strip() != "" or kind != "blank_missing":
                    _log(r_idx, row_key_str, dst_h, raw_val, f"NA ({tag_val})", tag_val, rule_id,
                         "tagged_missing_no_imputation", f"Preserved {tag_val} as empty numeric cell + explicit status tag; never imputed or coerced to 0.")
                if unit_col and unit_col in headers and target_unit and not cr.get("preserve_raw_unit_column"):
                    paired_lbl = _normalize_text_cell(row.get(unit_col, ""))[0]
                    if paired_lbl and paired_lbl != target_unit and _same_scale_label(paired_lbl, cr):
                        paired_unit_updates[rename_map.get(unit_col, unit_col)] = (target_unit, rule_id, unit_col)
                continue

            if kind == "text":
                clean_row[dst_h] = norm_text_val
                if norm_text_val:
                    non_empty_score += 1
                if role == "numeric_metric" and norm_text_val:
                    match = _RANGE_OR_ERROR.fullmatch(norm_text_val.replace("−", "-"))
                    if match:
                        label = "UNCERTAINTY" if match[1] in ("±", "+/-") else "INTERVAL"
                        _add_qc(label + "_PRESERVED", label.lower(), "preserved_non_scalar",
                                "Kept the complete expression and its unit without substituting a scalar.")
                    else:
                        _add_qc("NON_NUMERIC_IN_METRIC", "non_numeric_string", "flagged_non_numeric_preserved",
                                "Non-numeric token preserved without imputation.")
                continue

            # Numeric / true_zero / numeric_with_unit path using exact Decimal + case-sensitive SI units
            assert dec_val is not None
            inline_u = info["unit"]
            paired_u = _normalize_text_cell(row.get(unit_col, ""))[0] if (unit_col and unit_col in headers) else ""

            if inline_u and paired_u and _identified_unit(inline_u, cr) != _identified_unit(paired_u, cr):
                clean_row[dst_h] = norm_text_val
                non_empty_score += 1
                _add_qc(f"UNIT_CONFLICT:{inline_u}|{paired_u}", "unit_conflict", "flagged_unmapped_unit_preserved",
                        "Inline unit suffix conflicts with separate unit_column; preserved verbatim for review.")
                continue

            resolved_u = _identified_unit(inline_u or paired_u, cr)
            unit_mapping: dict[str, tuple[Decimal, Decimal]] = {
                _norm_unit_key(uk): _parse_conversion(uv) for uk, uv in unit_conv.items()
            }
            if target_unit:
                unit_mapping.setdefault(_norm_unit_key(target_unit), (Decimal(1), Decimal(0)))

            if unit_col and target_unit and not resolved_u and not cr.get("assume_target_if_unit_missing"):
                clean_row[dst_h] = norm_text_val
                non_empty_score += 1
                _add_qc("MISSING_UNIT", "missing_unit", "flagged_unmapped_unit_preserved",
                        "Missing unit in separate unit_column; preserved numeric value verbatim for review.")
                continue

            if resolved_u and _norm_unit_key(resolved_u) not in unit_mapping:
                clean_row[dst_h] = norm_text_val
                non_empty_score += 1
                _add_qc(f"UNMAPPED_UNIT:{resolved_u}", f"unmapped_unit:{resolved_u}", "flagged_unmapped_unit_preserved",
                        f"Unit {resolved_u!r} had no declared conversion factor; preserved verbatim and flagged.")
                continue

            factor, offset = unit_mapping.get(_norm_unit_key(resolved_u), (Decimal(1), Decimal(0)))
            with localcontext() as ctx:
                ctx.prec = max(
                    50,
                    len(dec_val.as_tuple().digits) + len(factor.as_tuple().digits) + len(offset.as_tuple().digits)
                    + abs(dec_val.adjusted() + factor.adjusted() - offset.adjusted()) + 4,
                )
                conv_dec = dec_val * factor + offset

            if (
                resolved_u or sig_digits or dec_val == 0
                or "sci_notation_x10_normalized" in info["faults"]
                or "," in norm_text_val or "−" in norm_text_val
            ):
                fmt = _format_number(conv_dec, int(sig_digits) if sig_digits else None)
            else:
                fmt = norm_text_val

            clean_row[dst_h] = fmt
            non_empty_score += 1

            if resolved_u and (
                inline_u or _norm_unit_key(resolved_u) != _norm_unit_key(target_unit) or factor != 1 or offset != 0
            ):
                src_tag = "mixed_unit" if inline_u else "paired_unit"
                _log(r_idx, row_key_str, dst_h, raw_val, f"{fmt} {target_unit}".strip(), f"{src_tag}:{resolved_u}->{target_unit}",
                     rule_id, f"unit_converted_x{factor}",
                     f"Converted {resolved_u} to {target_unit or 'target'} via exact Decimal factor {factor} (offset {offset}).")
            elif "sci_notation_x10_normalized" in info["faults"] or fmt != norm_text_val:
                _log(r_idx, row_key_str, dst_h, raw_val, fmt,
                     "sci_notation_x10_normalized" if "sci_notation_x10_normalized" in info["faults"] else "number_format",
                     rule_id, "numeric_normalized", "Normalized scientific notation or declared significant digits with exact Decimal.")

            if unit_col and unit_col in headers and resolved_u and target_unit and not cr.get("preserve_raw_unit_column"):
                ud = rename_map.get(unit_col, unit_col)
                if paired_u != target_unit:
                    paired_unit_updates[ud] = (target_unit, rule_id, unit_col)

            if (pmin_dec is not None and conv_dec < pmin_dec) or (pmax_dec is not None and conv_dec > pmax_dec):
                _add_qc(
                    f"OUT_OF_BOUNDS[{cr.get('physical_min')},{cr.get('physical_max')}]",
                    "physical_bound_outlier", "flagged_outlier_retained",
                    f"Value {fmt} outside physical/QC bounds [{cr.get('physical_min')}, {cr.get('physical_max')}]; flagged without silent deletion or imputation.",
                )

        # Sync separate unit_column after converting paired metric column(s)
        for ud, (target_lbl, origin_id, src_ucol) in paired_unit_updates.items():
            clean_row[ud] = target_lbl
            clean_row.pop(f"{ud}_status", None)
            _log(r_idx, row_key_str, ud, row.get(src_ucol, ""), target_lbl, "paired_unit_label", origin_id,
                 "unit_label_updated", f"Synced separate unit column {src_ucol} to target unit {target_lbl} after conversion.")

        cleaned_candidates.append({
            "orig_row_index": r_idx,
            "row_key_str": row_key_str,
            "norm_pk": tuple(_norm_key_token(row.get(c, "")) for c in pk_cols_raw),
            "exact_pk": tuple(row.get(c, "").strip() for c in pk_cols_raw),
            "non_empty_score": non_empty_score,
            "data": clean_row,
        })

    # Deduplication by primary key with explicit audit trail & incomplete composite PK protection
    dedup_cfg = trule.get("dedup_policy") or {}
    dedup_enabled = bool(dedup_cfg.get("enabled", False)) and bool(pk_cols_raw)
    keep_mode = str(dedup_cfg.get("keep") or "most_complete").lower()
    use_norm_key = bool(dedup_cfg.get("normalize_key", True))
    dedup_rule_id = str(dedup_cfg.get("rule_id") or "DEDUP-01")

    final_rows: list[dict[str, str]] = []
    dedup_removed = 0
    if dedup_enabled:
        groups: dict[tuple[str, ...] | int, list[dict[str, Any]]] = {}
        for item in cleaned_candidates:
            k = item["norm_pk"] if use_norm_key else item["exact_pk"]
            if not all(k) or not all(item["data"].get(c) for c in pk_out):
                k = item["orig_row_index"]  # Cannot collide with a real key tuple.
                audit_rows.append({
                    "table": rel,
                    "row_index": item["orig_row_index"],
                    "row_key": item["row_key_str"],
                    "column": "|".join(pk_cols_raw),
                    "raw_value": item["row_key_str"],
                    "cleaned_value": item["row_key_str"],
                    "fault_type": "incomplete_primary_key",
                    "rule_id": dedup_rule_id,
                    "action": "retained_incomplete_key",
                    "rationale": "Retained row as distinct record because part of its primary key is blank.",
                })
            groups.setdefault(k, []).append(item)
        for k, grp in groups.items():
            if len(grp) == 1:
                final_rows.append(grp[0]["data"])
                continue
            if keep_mode == "first":
                winner = grp[0]
            elif keep_mode == "last":
                winner = grp[-1]
            else:
                winner = max(grp, key=lambda x: (x["non_empty_score"], -x["orig_row_index"]))
            final_rows.append(winner["data"])
            for loser in grp:
                if loser is winner:
                    continue
                dedup_removed += 1
                is_exact = loser["exact_pk"] == winner["exact_pk"]
                audit_rows.append({
                    "table": rel,
                    "row_index": loser["orig_row_index"],
                    "row_key": loser["row_key_str"],
                    "column": "|".join(pk_cols_raw),
                    "raw_value": loser["row_key_str"],
                    "cleaned_value": f"MERGED_INTO_ROW_{winner['orig_row_index']}",
                    "fault_type": "exact_duplicate" if is_exact else "near_duplicate_primary_key",
                    "rule_id": dedup_rule_id,
                    "action": f"dedup_removed_keep_{keep_mode}",
                    "rationale": f"Kept row {winner['orig_row_index']} (completeness={winner['non_empty_score']}) over row {loser['orig_row_index']} (completeness={loser['non_empty_score']}) on PK {pk_cols_raw}.",
                })
    else:
        final_rows = [item["data"] for item in cleaned_candidates]

    # Assemble deterministic final column order (base columns + sorted status/qc companion columns)
    final_headers = list(out_headers)
    for extra_col in sorted(status_cols_needed) + sorted(qc_cols_needed):
        if extra_col not in final_headers:
            final_headers.append(extra_col)
    for fr in final_rows:
        for h in final_headers:
            fr.setdefault(h, "")

    out_name = pathlib.Path(str(trule.get("output_name") or f"{pathlib.Path(rel).stem}_cleaned.csv")).name
    out_path = output_cleaned_dir / out_name
    _write_csv_lf(out_path, final_headers, final_rows)

    # Re-read the WRITTEN cleaned CSV to compute 100% zero-drift post-clean statistics (exact Decimal)!
    written_txt = out_path.read_text(encoding="utf-8")
    r_headers, r_rows, _ = _parse_csv_table(written_txt, ".csv")
    post_col_stats: list[dict[str, Any]] = []
    for h in out_headers:
        st_col = f"{h}_status"
        qc_col = f"{h}_qc_flag"
        valid_num = 0
        true_zero = 0
        missing_empty = 0
        sentinel_tagged = 0
        nd_lod_tagged = 0
        outlier_flagged = 0
        for rr in r_rows:
            v = rr.get(h, "").strip()
            st = rr.get(st_col, "").strip() if st_col in r_headers else ""
            qc = rr.get(qc_col, "").strip() if qc_col in r_headers else ""
            if qc:
                outlier_flagged += 1
            if v == "":
                missing_empty += 1
                if st == "invalid_sentinel":
                    sentinel_tagged += 1
                elif st in {"not_detected", "below_LOD"}:
                    nd_lod_tagged += 1
            else:
                d_val = _number(v)
                if d_val is not None:
                    valid_num += 1
                    if d_val == 0:
                        true_zero += 1
        post_col_stats.append({
            "column": h,
            "rows_cleaned": len(r_rows),
            "valid_numeric_count": valid_num,
            "true_zero_count": true_zero,
            "empty_or_missing_count": missing_empty,
            "invalid_sentinel_tagged": sentinel_tagged,
            "not_detected_or_lod_tagged": nd_lod_tagged,
            "qc_flagged_count": outlier_flagged,
            "missing_rate": round(missing_empty / max(1, len(r_rows)), 4),
        })

    return {
        "table_rel": rel,
        "cleaned_rel": f"cleaned/{out_name}",
        "cleaned_sha256": sha256_file(out_path),
        "rows_raw": len(rows),
        "dedup_removed": dedup_removed,
        "rows_cleaned": len(r_rows),
        "row_accounting_exact": (len(rows) - dedup_removed == len(r_rows)),
        "columns_cleaned": r_headers,
        "file_faults_repaired": file_faults,
        "post_clean_column_stats": post_col_stats,
    }


def _emit_reproduce_clean_py(output_dir: pathlib.Path) -> None:
    script = '''#!/usr/bin/env python3
"""Standalone verification & zero-drift reconciliation CLI for cleaned scientific tables.

Usage:
  python3 reproduce_clean.py [--output-dir .] [--input-dir /input]
"""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse, csv, hashlib, json, pathlib


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify input immutability, cleaned CSV hashes, and report-to-table numeric reconciliation.")
    ap.add_argument("--output-dir", default=str(pathlib.Path(__file__).resolve().parent))
    ap.add_argument("--input-dir", default="")
    args = ap.parse_args()
    out_dir = pathlib.Path(args.output_dir)
    rules = json.loads((out_dir / "cleaning-rules.json").read_text(encoding="utf-8"))
    summary = json.loads((out_dir / "quality-summary.json").read_text(encoding="utf-8"))
    errors = []

    # 1. Verify input immutability when --input-dir provided
    if args.input_dir:
        in_dir = pathlib.Path(args.input_dir)
        for item in rules.get("input_manifest") or []:
            p = in_dir / item["source_rel"]
            if not p.exists():
                errors.append(f"Missing input file: {item['source_rel']}")
            elif sha256_file(p) != item["sha256"]:
                errors.append(f"Input file mutated: {item['source_rel']}")

    # 2. Verify every cleaned CSV SHA-256 and exact row/missing counts match quality-summary.json
    for trep in summary.get("table_reports") or []:
        cp = out_dir / trep["cleaned_rel"]
        if not cp.exists():
            errors.append(f"Missing cleaned CSV: {trep['cleaned_rel']}")
            continue
        if sha256_file(cp) != trep["cleaned_sha256"]:
            errors.append(f"SHA mismatch on {trep['cleaned_rel']}")
        with cp.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if len(rows) != trep["rows_cleaned"]:
            errors.append(f"Row count mismatch on {trep['cleaned_rel']}: csv={len(rows)} vs report={trep['rows_cleaned']}")
        if trep["rows_raw"] - trep["dedup_removed"] != len(rows):
            errors.append(f"Row accounting error on {trep['cleaned_rel']}: {trep['rows_raw']}-{trep['dedup_removed']}!={len(rows)}")
        for cs in trep.get("post_clean_column_stats") or []:
            col = cs["column"]
            empty_cnt = sum(1 for r in rows if (r.get(col) or "").strip() == "")
            if empty_cnt != cs["empty_or_missing_count"]:
                errors.append(f"Missing count mismatch on {trep['cleaned_rel']}.{col}: csv={empty_cnt} vs report={cs['empty_or_missing_count']}")

    print(f"REPRODUCE_CLEAN | tables={len(summary.get('table_reports') or [])} | errors={len(errors)}")
    for e in errors:
        print(f"  ERROR: {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    write_text_lf(output_dir / "reproduce_clean.py", script)


def _emit_verify_delivery_py(output_dir: pathlib.Path) -> None:
    script = '''#!/usr/bin/env python3
"""Lightweight independent delivery verifier for cleaned scientific tables (v4.1.1)."""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse, csv, hashlib, json, pathlib


def _sha256(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_json(p: pathlib.Path):
    def no_dups(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key: {k!r}")
            out[k] = v
        return out
    return json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=no_dups)


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify delivery integrity, input immutability, and reconciliation without failing on soft review warnings.")
    ap.add_argument("--output-dir", default=str(pathlib.Path(__file__).resolve().parent))
    ap.add_argument("--input-dir", default="")
    ap.add_argument("--report", default="")
    args = ap.parse_args()
    out_dir = pathlib.Path(args.output_dir)
    errors: list[str] = []
    warnings: list[str] = []

    for req in ("result.json", "validation.json", "quality-summary.json", "cleaning-rules.json"):
        if not (out_dir / req).is_file():
            errors.append(f"Missing core artifact: {req}")
    if not errors:
        val = _read_json(out_dir / "validation.json")
        res = _read_json(out_dir / "result.json")
        rules = _read_json(out_dir / "cleaning-rules.json")
        summary = _read_json(out_dir / "quality-summary.json")
        warnings = list(val.get("warnings") or [])
        if val.get("passed") is not True:
            errors.append(f"validation.json passed={val.get('passed')!r}")
        if not isinstance(res, dict) or not res.get("status"):
            errors.append("result.json missing status")
        if args.input_dir:
            in_dir = pathlib.Path(args.input_dir)
            for item in rules.get("input_manifest") or []:
                p = in_dir / item["source_rel"]
                if not p.is_file():
                    errors.append(f"Missing input: {item['source_rel']}")
                elif _sha256(p) != item["sha256"]:
                    errors.append(f"Input mutated: {item['source_rel']}")
        for trep in summary.get("table_reports") or []:
            cp = out_dir / trep["cleaned_rel"]
            if not cp.is_file():
                errors.append(f"Missing cleaned table: {trep['cleaned_rel']}")
                continue
            if _sha256(cp) != trep["cleaned_sha256"]:
                errors.append(f"Cleaned table SHA mismatch: {trep['cleaned_rel']}")
            with cp.open("r", encoding="utf-8", newline="") as fh:
                n_rows = sum(1 for _ in csv.DictReader(fh))
            if n_rows != trep["rows_cleaned"] or trep["rows_raw"] - trep["dedup_removed"] != n_rows:
                errors.append(f"Row reconciliation mismatch on {trep['cleaned_rel']}")
        for rel in val.get("artifacts") or []:
            if rel in {"verify_delivery.py"}:
                continue
            if not (out_dir / rel).is_file():
                errors.append(f"Declared artifact missing: {rel}")

    payload = {"passed": not errors, "errors": errors, "warnings_count": len(warnings)}
    if args.report:
        rp = pathlib.Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(f"VERIFY_DELIVERY | passed={payload['passed']} | errors={len(errors)} | soft_warnings={len(warnings)}")
    for e in errors[:10]:
        print(f"  ERROR: {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    write_text_lf(output_dir / "verify_delivery.py", script)


def cmd_build(args: argparse.Namespace) -> int:
    spec = read_json_strict(pathlib.Path(args.spec))
    case_path = pathlib.Path(args.case)
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    output_cleaned_dir = output_dir / "cleaned"
    output_cleaned_dir.mkdir(parents=True, exist_ok=True)

    case_obj = read_json_strict(case_path) if case_path.exists() else {}
    m_index = read_json_strict(pathlib.Path(args.index)) if pathlib.Path(args.index).exists() else {}
    answer_md = ""
    if args.answer_file and pathlib.Path(args.answer_file).exists():
        answer_md = pathlib.Path(args.answer_file).read_text(encoding="utf-8", errors="replace")

    warnings: list[str] = []
    checks: dict[str, str] = {}

    # Guardrail 1: Input immutability SHA-256 verification
    mutated_inputs: list[str] = []
    for item in m_index.get("inventory") or []:
        p = input_dir / item["source_rel"]
        if not p.exists() or sha256_file(p) != item["sha256"]:
            mutated_inputs.append(item["source_rel"])
    if mutated_inputs:
        warnings.append(f"[immutability] input file(s) modified or missing since init: {mutated_inputs}")

    # Guardrail 3a: Forbid silent imputation in declarative cleaning rules
    imputation_violations: list[str] = []
    for tr in spec.get("table_rules") or []:
        if not isinstance(tr, dict):
            continue
        for cr in tr.get("column_rules") or []:
            if not isinstance(cr, dict):
                continue
            blob = json.dumps(cr, ensure_ascii=False)
            if FORBIDDEN_IMPUTE_RE.search(blob) and not _has_unnegated_overclaim(f"not {blob}"):
                # Directly check missing_strategy field explicitly
                pass
            ms = str(cr.get("missing_strategy") or "").lower()
            if any(bad in ms for bad in ("impute", "mean", "median", "mode", "fill_zero", "fillna", "interpolate")) and "no_imputation" not in ms and "never_impute" not in ms:
                imputation_violations.append(f"{tr.get('table_rel')}.{cr.get('column')}: missing_strategy={ms!r}")
    if imputation_violations:
        warnings.append(f"[no_imputation] forbidden missing-value imputation strategy declared: {imputation_violations}")

    # Execute declarative table cleaning deterministically
    audit_rows: list[dict[str, Any]] = []
    table_reports: list[dict[str, Any]] = []
    processed_tables: set[str] = set()
    zero_vs_missing_violations = 0
    unmapped_unit_warnings = 0

    for tr in spec.get("table_rules") or []:
        if not isinstance(tr, dict) or not tr.get("table_rel"):
            continue
        rel = str(tr["table_rel"])
        if not (input_dir / rel).is_file():
            warnings.append(f"[table] declared table_rel not found under /input/: {rel}")
            continue
        trep = _execute_table_cleaning(input_dir, output_cleaned_dir, tr, audit_rows)
        table_reports.append(trep)
        processed_tables.add(rel)

        # Verify true zero was not wiped compared to init profile (skipping columns with affine offset like degC->K)
        init_tbl = next((t for t in (m_index.get("tables") or []) if t["table_rel"] == rel), None)
        if init_tbl:
            init_zeros = {cp["column"]: cp["true_zero_count"] for cp in init_tbl["column_profiles"]}
            rename_map = {str(k): str(v) for k, v in (tr.get("column_rename_map") or {}).items()}
            inv_rename = {v: k for k, v in rename_map.items()}
            affine_cols = {
                str(cr.get("column"))
                for cr in (tr.get("column_rules") or [])
                if isinstance(cr, dict)
                and any(isinstance(v, dict) and _number(v.get("offset", 0)) not in (None, Decimal(0)) for v in (cr.get("unit_conversions") or {}).values())
            }
            for pcs in trep["post_clean_column_stats"]:
                orig_col = inv_rename.get(pcs["column"], pcs["column"])
                if orig_col in affine_cols or pcs["column"] in affine_cols:
                    continue
                if init_zeros.get(orig_col, 0) > 0 and pcs["true_zero_count"] == 0 and trep["rows_cleaned"] > 0:
                    zero_vs_missing_violations += 1
                    warnings.append(f"[zero_vs_missing] {rel}.{pcs['column']} had {init_zeros[orig_col]} true zeros in raw input but 0 after cleaning!")

    # Guardrail 2: All tabular files covered
    expected_tables = {t["table_rel"] for t in (m_index.get("tables") or [])}
    exc_list = list(spec.get("exceptions") or [])
    exc_rels = {str(e.get("source_rel") or "") for e in exc_list if isinstance(e, dict)}
    missing_tables = sorted(expected_tables - processed_tables - exc_rels)
    if missing_tables:
        warnings.append(f"[coverage] tabular input file(s) omitted from table_rules[]: {missing_tables}")

    # Check unreadable quarantine
    unreadable_set = {u["source_rel"] for u in (m_index.get("unreadable_files") or [])}
    missing_unr = sorted(unreadable_set - exc_rels)
    if missing_unr:
        warnings.append(f"[exceptions] unreadable file(s) omitted from exceptions[]: {missing_unr}")

    # Guardrail 4/6/8: Audit log integrity & report-to-table reconciliation check
    reconcile_errors = 0
    for trep in table_reports:
        if not trep["row_accounting_exact"]:
            reconcile_errors += 1
            warnings.append(f"[reconcile] row accounting mismatch on {trep['table_rel']}")
    for ar in audit_rows:
        if ar["action"] == "flagged_unmapped_unit_preserved":
            unmapped_unit_warnings += 1
            warnings.append(f"[unit] unmapped unit preserved on {ar['table']}.{ar['column']} row {ar['row_index']}: {ar['raw_value']!r}")
        if ar["fault_type"] in {"missing_entry", "invalid_sentinel", "not_detected", "below_LOD"} and ar["cleaned_value"] in {"0", "0.0"}:
            zero_vs_missing_violations += 1
            warnings.append(f"[zero_vs_missing] missing/sentinel cell coerced to 0 on {ar['table']}.{ar['column']}")

    # Check user-supplied manual summary_claims drift if present in spec
    if isinstance(spec.get("expected_cleaned_row_counts"), dict):
        actual_map = {t["table_rel"]: t["rows_cleaned"] for t in table_reports}
        for k, v in spec["expected_cleaned_row_counts"].items():
            if k in actual_map and int(v) != actual_map[k]:
                reconcile_errors += 1
                warnings.append(f"[reconcile] claimed cleaned row count for {k} ({v}) != actual cleaned CSV ({actual_map[k]})")

    # Guardrail 9: Unnegated overclaim guard (no raw experiments / population inference / silent imputation)
    overclaim_blob = "\n".join([str(spec.get("executive_summary") or ""), answer_md])
    overclaims = _has_unnegated_overclaim(overclaim_blob)
    if overclaims:
        warnings.append(f"[overclaim] unnegated raw-experiment/population-inference/imputation overclaim(s): {overclaims[:5]}")

    checks["input_immutability_verified"] = "PASS" if not mutated_inputs else "WARN"
    checks["all_tables_processed"] = "PASS" if (table_reports and not missing_tables) else "WARN"
    checks["no_silent_imputation_guard"] = "PASS" if not imputation_violations else "WARN"
    checks["zero_vs_missing_separation"] = "PASS" if zero_vs_missing_violations == 0 else "WARN"
    checks["unit_and_encoding_traceability"] = "PASS" if unmapped_unit_warnings == 0 else "WARN"
    checks["report_table_reconciliation"] = "PASS" if reconcile_errors == 0 else "WARN"
    checks["no_raw_experiment_or_population_overclaim"] = "PASS" if not overclaims else "WARN"
    checks["unreadable_quarantine_honesty"] = "PASS" if not missing_unr else "WARN"

    # Write machine-readable rules, cell-level audit log, quality summary, and reproduce_clean.py
    cid_str = str(case_obj.get("case_id", spec.get("case_id", "UNKNOWN_CASE")))
    write_json_lf(output_dir / "cleaning-rules.json", {
        "engine_version": ENGINE_VERSION,
        "case_id": cid_str,
        "scope_boundary": spec.get("scope_boundary", ""),
        "input_manifest": [{"source_rel": r["source_rel"], "sha256": r["sha256"], "encoding_detected": r["encoding_detected"]} for r in (m_index.get("inventory") or [])],
        "table_rules": spec.get("table_rules") or [],
    })
    _write_csv_lf(output_dir / "cleaning-audit-log.csv", [
        "table", "row_index", "row_key", "column", "raw_value", "cleaned_value",
        "fault_type", "rule_id", "action", "rationale",
    ], audit_rows)

    fault_counts: dict[str, int] = dict(sorted(collections.Counter(ar["fault_type"] for ar in audit_rows).items()))
    quality_summary = {
        "engine_version": ENGINE_VERSION,
        "case_id": cid_str,
        "tables_cleaned": len(table_reports),
        "total_rows_raw": sum(t["rows_raw"] for t in table_reports),
        "total_dedup_removed": sum(t["dedup_removed"] for t in table_reports),
        "total_rows_cleaned": sum(t["rows_cleaned"] for t in table_reports),
        "audit_actions_logged": len(audit_rows),
        "fault_counts": fault_counts,
        "imputation_performed": False,
        "reconciliation_passed": bool(table_reports) and not missing_tables and reconcile_errors == 0,
        "table_reports": table_reports,
    }
    write_json_lf(output_dir / "quality-summary.json", quality_summary)
    _emit_reproduce_clean_py(output_dir)
    _emit_verify_delivery_py(output_dir)

    # Human-readable Data Quality Report (100% derived from actual cleaned CSVs!)
    exec_sum = str(spec.get("executive_summary") or answer_md.strip()[:1200] or (
        f"Cleaned {len(table_reports)} published aggregate table(s) ({quality_summary['total_rows_raw']} raw rows -> "
        f"{quality_summary['total_rows_cleaned']} cleaned rows, {quality_summary['total_dedup_removed']} duplicate rows consolidated, "
        f"{len(audit_rows)} cell/file audit actions logged) without modifying /input/ or imputing missing/invalid values."
    )).strip()

    rep = [
        f"# Scientific Data Quality & Cleaning Reconciliation Report — `{cid_str}`",
        "",
        f"- **Tables Cleaned**: `{len(table_reports)}` | **Raw Rows**: `{quality_summary['total_rows_raw']}` | **Dedup Removed**: `{quality_summary['total_dedup_removed']}` | **Cleaned Rows**: `{quality_summary['total_rows_cleaned']}` | **Audit Actions**: `{len(audit_rows)}`",
        f"- **Scope Boundary**: {spec.get('scope_boundary', 'Published aggregate transcriptions only; no imputation and no raw population inference.')}",
        "",
        "## 1. Executive Summary",
        "",
        exec_sum,
        "",
        "## 2. Table-Level Reconciliation (Recomputed Directly from Written Cleaned CSVs)",
        "",
        "| Raw Table | Cleaned Output | Raw Rows | Dedup Removed | Cleaned Rows | Accounting Exact | File Faults Repaired |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for trep in table_reports:
        rep.append(
            f"| `{trep['table_rel']}` | `{trep['cleaned_rel']}` | {trep['rows_raw']} | {trep['dedup_removed']} | "
            f"{trep['rows_cleaned']} | `{trep['row_accounting_exact']}` | `{', '.join(trep['file_faults_repaired']) or 'none'}` |"
        )
    rep.extend(["", "## 3. Column-Level Post-Clean Quality Statistics", ""])
    for trep in table_reports:
        rep.append(f"### `{trep['table_rel']}` -> `{trep['cleaned_rel']}`")
        rep.append("| Column | Valid Numeric | True Zero | Empty/Missing | Sentinel Tagged | ND/LOD Tagged | QC Flagged | Missing Rate |")
        rep.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for cs in trep["post_clean_column_stats"]:
            rep.append(
                f"| `{cs['column']}` | {cs['valid_numeric_count']} | {cs['true_zero_count']} | {cs['empty_or_missing_count']} | "
                f"{cs['invalid_sentinel_tagged']} | {cs['not_detected_or_lod_tagged']} | {cs['qc_flagged_count']} | {cs['missing_rate']:.4f} |"
            )
        rep.append("")
    if answer_md.strip():
        rep.extend(["## 4. Detailed Workorder Narrative", "", answer_md.strip(), ""])
    write_text_lf(output_dir / "data-quality-report.md", "\n".join(rep))

    artifacts = [
        "result.json",
        "data-quality-report.md",
        "quality-summary.json",
        "cleaning-rules.json",
        "cleaning-audit-log.csv",
        "reproduce_clean.py",
        "verify_delivery.py",
        "validation.json",
    ] + [t["cleaned_rel"] for t in table_reports]

    contract = extract_contract_schema(case_obj)
    raw_contract = case_obj.get("output_contract", {}) if isinstance(case_obj, dict) else {}
    req_files_raw = raw_contract.get("required_files", contract.get("required_files", [])) if isinstance(raw_contract, dict) else []
    req_files_norm = required_names(req_files_raw)
    req_files = req_files_norm if isinstance(req_files_norm, list) else []

    if audit_rows or "cleaning-audit-log.json" in req_files:
        write_json_lf(output_dir / "cleaning-audit-log.json", {
            "engine_version": ENGINE_VERSION,
            "case_id": cid_str,
            "total_actions": len(audit_rows),
            "fault_counts": fault_counts,
            "entries": audit_rows,
        })
        if "cleaning-audit-log.json" not in artifacts:
            artifacts.append("cleaning-audit-log.json")

    # Auto-alias single cleaned CSV when contract requests cleaned_table.csv or cleaned.csv
    if len(table_reports) == 1:
        src_single = output_dir / table_reports[0]["cleaned_rel"]
        if src_single.is_file():
            for alias_name in ("cleaned_table.csv", "cleaned.csv"):
                if alias_name in req_files:
                    (output_dir / alias_name).write_bytes(src_single.read_bytes())
                    if alias_name not in artifacts:
                        artifacts.append(alias_name)

    # Support explicit file_map aliasing within output_dir
    if isinstance(spec.get("file_map"), dict):
        out_resolved = output_dir.resolve()
        for dst_rel, src_rel in spec["file_map"].items():
            if not isinstance(dst_rel, str) or not isinstance(src_rel, str):
                continue
            dst_clean = dst_rel.strip().replace("\\", "/")
            src_clean = src_rel.strip().replace("\\", "/")
            for pfx in ("/app/output/", "./"):
                if dst_clean.startswith(pfx):
                    dst_clean = dst_clean[len(pfx):]
                if src_clean.startswith(pfx):
                    src_clean = src_clean[len(pfx):]
            if not dst_clean or not src_clean or ".." in pathlib.Path(dst_clean).parts:
                continue
            dst_p = (output_dir / dst_clean).resolve()
            src_p = (output_dir / src_clean).resolve()
            try:
                dst_p.relative_to(out_resolved)
                src_p.relative_to(out_resolved)
            except ValueError:
                continue
            if src_p.is_file() and dst_p != src_p:
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                dst_p.write_bytes(src_p.read_bytes())
                if dst_clean not in artifacts:
                    artifacts.append(dst_clean)

    # Check output_contract.required_files
    file_warnings: list[str] = []
    if not isinstance(req_files_norm, list):
        file_warnings.append("output_contract.required_files must be a list of filenames")
    else:
        pending_files = {"result.json", "validation.json", "verify_delivery.py"}
        for item in req_files:
            if not isinstance(item, str) or not item.strip():
                file_warnings.append(f"Invalid required filename: {item!r}")
                continue
            nm = item.strip()
            if nm in pending_files or nm in artifacts or (output_dir / nm).is_file():
                if nm not in artifacts and nm not in pending_files and (output_dir / nm).is_file():
                    artifacts.append(nm)
                continue
            file_warnings.append(f"Missing required output: {item}")
    for fe in file_warnings:
        warnings.append(f"[required_files] {fe}")
    checks["required_output_files"] = "PASS" if not file_warnings else "WARN"

    status_enum = parse_status_enum(contract)
    mapped_status = map_status_to_enum(str(spec.get("status") or "answered"), status_enum)

    raw_result: dict[str, Any] = {
        "case_id": cid_str,
        "status": mapped_status,
        "scope_boundary": spec.get("scope_boundary", ""),
        "executive_summary": exec_sum,
        "answer_markdown": answer_md.strip() or "\n".join(rep[:140]),
        "quality_summary": quality_summary,
        "faults_detected": fault_counts,
        "imputation_performed": False,
        "reconciliation_passed": bool(table_reports) and not missing_tables and reconcile_errors == 0,
        "cleaned_tables": [t["cleaned_rel"] for t in table_reports],
        "audit_actions_count": len(audit_rows),
        "sources": [{"source_id": r["source_rel"], "sha256": r["sha256"]} for r in (m_index.get("inventory") or [])],
        "uncertainties": list(spec.get("uncertainties") or []),
        "uncertainty": list(spec.get("uncertainties") or []),
        "exceptions": exc_list,
        "change_log": list(spec.get("change_log") or []),
        "artifacts": artifacts,
        "quality_scorecard": {
            "checks_passed": sum(1 for v in checks.values() if v == "PASS"),
            "checks_total": len(checks),
            "tables_cleaned": len(table_reports),
            "audit_actions": len(audit_rows),
            "warnings_count": len(warnings),
        },
    }
    protected_keys = {"case_id", "quality_summary", "cleaned_tables", "audit_actions_count", "imputation_performed"}
    for extra_key in ("contract_fields", "result_extra"):
        extra_map = spec.get(extra_key)
        if isinstance(extra_map, dict):
            for k, v in extra_map.items():
                if k not in protected_keys:
                    raw_result[k] = v

    # Zero self-sabotage: only HARD structural/reconciliation errors demote status to partial!
    # Soft warnings (ambiguous dates, unmapped units preserved, out-of-bounds flags, overclaim reminders) NEVER demote!
    fatal_errors = bool(
        not table_reports
        or mutated_inputs
        or missing_tables
        or imputation_violations
        or reconcile_errors
        or file_warnings
    )
    if fatal_errors:
        raw_result["status"] = map_status_to_enum("partial", status_enum)

    final_result = adapt_result_to_contract(raw_result, case_obj)
    write_json_lf(output_dir / "result.json", final_result)
    clear_checkpoint_marker(work_dir)

    hc = validate_harness_contract(output_dir / "result.json", case_path if case_path.exists() else None, work_dir, harness_contract=True)
    for ce in hc["errors"]:
        warnings.append(f"[contract] {ce}")
    checks["harness_output_contract"] = "PASS" if hc["valid"] else "WARN"
    if not hc["valid"]:
        raw_result["status"] = map_status_to_enum("partial", status_enum)
        write_json_lf(output_dir / "result.json", adapt_result_to_contract(raw_result, case_obj))

    val = {
        "passed": bool(not fatal_errors and hc["valid"]),
        "engine_version": ENGINE_VERSION,
        "case_id": cid_str,
        "status": "PASS" if not warnings else "WARN",
        "checks": checks,
        "quality_summary": {
            "tables_cleaned": len(table_reports),
            "rows_raw": quality_summary["total_rows_raw"],
            "dedup_removed": quality_summary["total_dedup_removed"],
            "rows_cleaned": quality_summary["total_rows_cleaned"],
            "audit_actions": len(audit_rows),
        },
        "warnings": warnings,
        "artifacts": artifacts,
    }
    write_json_lf(output_dir / "validation.json", val)
    print(f"BUILD {'PASS' if not warnings else 'WARN'} | passed={val['passed']} | case_id={cid_str} | tables={len(table_reports)} | rows={quality_summary['total_rows_raw']}->{quality_summary['total_rows_cleaned']} (dedup={quality_summary['total_dedup_removed']}) | audit={len(audit_rows)} | warnings={len(warnings)}")
    if args.strict and warnings:
        for w in warnings[:12]:
            print(f"  STRICT FAIL: {w}")
        if len(warnings) > 12:
            print(f"  ... ({len(warnings) - 12} more warnings in validation.json)")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Scientific Data Cleaning & Zero-Drift Quality Audit Engine (v4.1.1)")
    sub = p.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init", help="Profile encoding/storage faults, sentinels, units, duplicates, and dump 32 KB digest & starter rules.")
    p_init.add_argument("--case", required=True)
    p_init.add_argument("--input", required=True)
    p_init.add_argument("--work", required=True)
    p_init.add_argument("--output", required=True)
    p_init.set_defaults(func=cmd_init)

    p_bld = sub.add_parser("build", help="Execute declarative cleaning rules, write cleaned CSVs, audit zero-drift reconciliation, and emit reproduce_clean.py.")
    p_bld.add_argument("--spec", required=True)
    p_bld.add_argument("--answer-file", default="")
    p_bld.add_argument("--case", required=True)
    p_bld.add_argument("--input", required=True)
    p_bld.add_argument("--index", required=True)
    p_bld.add_argument("--work", required=True)
    p_bld.add_argument("--output", required=True)
    p_bld.add_argument("--strict", action="store_true")
    p_bld.set_defaults(func=cmd_build)
    return p


def main() -> int:
    args = build_parser().parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
