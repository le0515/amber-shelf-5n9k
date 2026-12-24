#!/usr/bin/env python3
"""Merged core OOXML, guardrails, and evidence module for academic-slide-editor (v10.1.0)."""

from __future__ import annotations

#!/usr/bin/env python3
"""Read UTF-8 inputs, adapt output fields to the case, and validate the saved result."""


import sys

sys.dont_write_bytecode = True

import contextlib
import hashlib
import json
import math
import pathlib
import re
from typing import Any

CONTRACT_METADATA_KEYS = {
    "format",
    "output_file",
    "notes",
    "instructions",
    "description",
    "comment",
    "examples",
    "title",
    "$schema",
    "$id",
    "schema_version",
    "version",
}
SCHEMA_WRAPPER_KEYS = ("output_contract", "result_schema", "json_schema", "output_schema", "schema")


def try_import_pymupdf():
    """Import pymupdf/fitz silently without leaking deprecation banners to stdout."""
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf  # type: ignore

            return pymupdf
        except ImportError:
            try:
                import fitz  # type: ignore

                return fitz
            except ImportError:
                return None


def try_import_optional(mod_name: str):
    """Import an optional third-party library silently with stdout redirected to stderr."""
    with contextlib.redirect_stdout(sys.stderr):
        try:
            return __import__(mod_name, fromlist=["*"])
        except Exception:
            return None


def read_json_strict(path_or_text: str | pathlib.Path) -> Any:
    """Parse JSON strictly: reject duplicate keys, NaN, and Infinity."""
    text = (
        path_or_text.read_text(encoding="utf-8-sig")
        if isinstance(path_or_text, pathlib.Path)
        else path_or_text
    )

    def no_dups(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key: {k!r}")
            out[k] = v
        return out

    def bad_const(val):
        raise ValueError(f"Non-finite JSON constant: {val}")

    def finite_float(val):
        num = float(val)
        if not math.isfinite(num):
            raise ValueError(f"Non-finite JSON float: {val}")
        return num

    return json.loads(
        text, object_pairs_hook=no_dups, parse_constant=bad_const, parse_float=finite_float
    )


def write_json_lf(path: pathlib.Path, obj: Any) -> str:
    """Write deterministic UTF-8 LF JSON (allow_nan=False) and return SHA-256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def write_text_lf(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = text.replace("\r\n", "\n").replace("\r", "\n")
    if clean and not clean.endswith("\n"):
        clean += "\n"
    path.write_bytes(clean.encode("utf-8"))


def json_equal(a: Any, b: Any) -> bool:
    """Type-strict JSON equality (prevents Python True == 1 / False == 0 bypass)."""
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    return a == b


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def write_early_checkpoint(
    result_path: pathlib.Path, work_dir: pathlib.Path, payload: dict[str, Any]
) -> bool:
    """Write non-overwriting honest early partial checkpoint and record .checkpoint_sha."""
    if result_path.exists():
        return False
    work_dir.mkdir(parents=True, exist_ok=True)
    digest = write_json_lf(result_path, payload)
    write_text_lf(work_dir / ".checkpoint_sha", digest)
    return True


def clear_checkpoint_marker(work_dir: pathlib.Path) -> None:
    marker = work_dir / ".checkpoint_sha"
    if marker.exists():
        marker.unlink(missing_ok=True)


def extract_contract_schema(case_obj: dict[str, Any]) -> dict[str, Any]:
    if isinstance(case_obj.get("output_contract"), list):
        return {k: {} for k in case_obj["output_contract"] if isinstance(k, str)}
    if "case_id" in case_obj and not any(k in case_obj for k in SCHEMA_WRAPPER_KEYS):
        return {}
    cur: Any = case_obj
    for key in SCHEMA_WRAPPER_KEYS:
        if isinstance(cur, dict) and isinstance(cur.get(key), dict):
            cur = cur[key]
    if isinstance(cur, dict) and isinstance(cur.get("required_fields"), list):
        fields = {k: {} for k in cur["required_fields"]}
        if cur.get("status_enum"):
            fields["status"] = {"type": "string", "enum": cur["status_enum"]}
        return {"properties": fields, "required": cur["required_fields"]}
    return cur if isinstance(cur, dict) else {}


def parse_status_enum(contract: dict[str, Any]) -> list[str]:
    """Extract allowed status literals from JSON Schema enum or pipe-delimited string descriptor."""
    if not isinstance(contract, dict):
        return []
    props = contract.get("properties")
    if isinstance(props, dict) and isinstance(props.get("status"), dict):
        enum_vals = props["status"].get("enum")
        if isinstance(enum_vals, list) and all(isinstance(x, str) for x in enum_vals):
            return list(enum_vals)
    raw_st = contract.get("status")
    if isinstance(raw_st, str):
        m = re.search(r"([a-z][a-z0-9_]*(?:\|[a-z][a-z0-9_]*)+)", raw_st.strip())
        if m:
            return m.group(1).split("|")
    return []


def map_status_to_enum(desired: str, allowed: list[str]) -> str:
    """Map canonical status ('answered', 'partial', 'insufficient_evidence', 'input_error') to contract enum."""
    if not allowed or desired in allowed:
        return desired
    synonyms = {
        "answered": ["answered", "completed", "complete", "success", "ok", "done", "verified"],
        "partial": ["partial", "partially_completed", "incomplete", "needs_review", "failed", "error"],
        "insufficient_evidence": [
            "insufficient_evidence",
            "unable_to_judge",
            "undeterminable",
            "unverifiable",
            "partial",
            "refused",
        ],
        "input_error": ["input_error", "failed", "error", "blocked", "invalid_input", "partial"],
    }
    for cand in synonyms.get("answered" if desired == "completed" else desired, [desired]):
        if cand in allowed:
            return cand
    return desired


def adapt_result_to_contract(payload: dict[str, Any], case_obj: dict[str, Any] | None) -> dict[str, Any]:
    """Ensure result.json preserves exact case_id, all declared contract keys, and additionalProperties=false."""
    out = dict(payload)
    if not isinstance(case_obj, dict):
        return out
    if "case_id" in case_obj:
        out["case_id"] = case_obj["case_id"]
    contract = extract_contract_schema(case_obj)
    if not contract:
        return out
    allowed_st = parse_status_enum(contract)
    if allowed_st and "status" in out and isinstance(out["status"], str):
        out["status"] = map_status_to_enum(out["status"], allowed_st)

    props = contract.get("properties") if isinstance(contract.get("properties"), dict) else None
    if props:
        for k, sub in props.items():
            if k not in out:
                t = sub.get("type") if isinstance(sub, dict) else None
                t0 = t[0] if isinstance(t, list) and t else t
                out[k] = (
                    [] if t0 == "array" else ({} if t0 == "object" else ("" if t0 == "string" else None))
                )
        if contract.get("additionalProperties") is False:
            allowed_keys = set(props.keys()) | ({"case_id"} if "case_id" in case_obj else set())
            extras = {k: out.pop(k) for k in list(out.keys()) if k not in allowed_keys}
            if extras and "result" in out and isinstance(out["result"], dict):
                r_sub = props.get("result")
                if not (isinstance(r_sub, dict) and r_sub.get("additionalProperties") is False):
                    out["result"].setdefault("_extended_metadata", extras)
    else:
        for k in contract:
            if k not in CONTRACT_METADATA_KEYS and k not in out:
                kl = k.lower()
                if kl in ("summary", "answer", "explanation", "report", "note"):
                    r_obj = out.get("result")
                    out[k] = str(r_obj.get("answer_markdown") or "") if isinstance(r_obj, dict) else ""
                elif kl == "sources":
                    srcs, seen_s = [], set()
                    for cl in out.get("claims") or []:
                        if isinstance(cl, dict):
                            key_t = (str(cl.get("source_id") or ""), str(cl.get("location") or ""))
                            if any(key_t) and key_t not in seen_s:
                                seen_s.add(key_t)
                                srcs.append({"source_id": key_t[0], "location": key_t[1]})
                    out[k] = srcs
                elif kl in ("artifacts", "files", "outputs"):
                    r_obj = out.get("result")
                    out[k] = list(r_obj.get("artifacts") or []) if isinstance(r_obj, dict) else []
                elif kl in ("change_log", "changes", "change_records"):
                    r_obj = out.get("result")
                    out[k] = list(r_obj.get("change_log") or []) if isinstance(r_obj, dict) else []
                elif kl in ("uncertainty", "limitations", "gaps"):
                    out[k] = out.get("uncertainties") if "uncertainties" in out else {}
                else:
                    out[k] = [] if k.endswith("s") else {}
    return out


def _check_json_type(val: Any, expected: str | list[str]) -> bool:
    types = [expected] if isinstance(expected, str) else list(expected)
    for t in types:
        if t == "null" and val is None:
            return True
        if t == "boolean" and type(val) is bool:
            return True
        if t == "integer" and type(val) is int:
            return True
        if t == "number" and type(val) in (int, float):
            return True
        if t in ("string", "path") and isinstance(val, str):
            return True
        if t == "array" and isinstance(val, list):
            return True
        if t == "object" and isinstance(val, dict):
            return True
    return False


def _resolve_ref(ref: str, root_schema: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        return {}
    cur: Any = root_schema
    for part in ref[2:].split("/"):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return {}
    if isinstance(cur, dict) and isinstance(cur.get("required_fields"), list):
        fields = {k: {} for k in cur["required_fields"]}
        if cur.get("status_enum"):
            fields["status"] = {"type": "string", "enum": cur["status_enum"]}
        return {"properties": fields, "required": cur["required_fields"]}
    return cur if isinstance(cur, dict) else {}


def _validate_schema_node(
    val: Any, schema: dict[str, Any], root_schema: dict[str, Any], path: str, errors: list[str]
) -> None:
    if not isinstance(schema, dict):
        return
    if "$ref" in schema:
        resolved = _resolve_ref(str(schema["$ref"]), root_schema)
        if resolved:
            _validate_schema_node(val, resolved, root_schema, path, errors)
            return
    if val is None and schema.get("nullable") is True:
        return
    if "type" in schema and not _check_json_type(val, schema["type"]):
        errors.append(f"{path}: expected type {schema['type']!r}, got {type(val).__name__}")
        return
    if "const" in schema and not json_equal(val, schema["const"]):
        errors.append(f"{path}: value {val!r} != const {schema['const']!r}")
    if "enum" in schema and not any(json_equal(val, opt) for opt in schema["enum"]):
        errors.append(f"{path}: value {val!r} not in enum {schema['enum']!r}")
    if isinstance(val, str):
        if "minLength" in schema and len(val) < int(schema["minLength"]):
            errors.append(f"{path}: string length {len(val)} < minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(str(schema["pattern"]), val):
            errors.append(f"{path}: string does not match pattern {schema['pattern']!r}")
    if isinstance(val, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        for req in schema.get("required", []):
            if req not in val:
                errors.append(f"{path}: missing required key {req!r}")
        if schema.get("additionalProperties") is False and props:
            extras = sorted(k for k in val if k not in props and k != "case_id")
            if extras:
                errors.append(f"{path}: additionalProperties=false forbids keys {extras}")
        for k, sub_s in props.items():
            if k in val and isinstance(sub_s, dict):
                _validate_schema_node(val[k], sub_s, root_schema, f"{path}.{k}", errors)
    if isinstance(val, list) and isinstance(schema.get("items"), dict):
        for idx, elem in enumerate(val):
            _validate_schema_node(elem, schema["items"], root_schema, f"{path}[{idx}]", errors)
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        ok = False
        for branch in schema["anyOf"]:
            sub_e: list[str] = []
            _validate_schema_node(val, branch, root_schema, path, sub_e)
            if not sub_e:
                ok = True
                break
        if not ok:
            errors.append(f"{path}: failed all anyOf branches")
    if "oneOf" in schema and isinstance(schema["oneOf"], list):
        matches = 0
        for branch in schema["oneOf"]:
            sub_e = []
            _validate_schema_node(val, branch, root_schema, path, sub_e)
            if not sub_e:
                matches += 1
        if matches != 1:
            errors.append(f"{path}: expected exactly 1 oneOf match, got {matches}")


def validate_harness_contract(
    result_path: pathlib.Path,
    case_path: pathlib.Path | None = None,
    work_dir: pathlib.Path | None = None,
    harness_contract: bool = True,
) -> dict[str, Any]:
    """Validate result.json strictly against Bohrium harness contract & checkpoint anti-bypass."""
    errors: list[str] = []
    warnings: list[str] = []
    if not result_path.is_file():
        return {"valid": False, "errors": [f"Missing result file: {result_path}"], "warnings": []}

    try:
        res_obj = read_json_strict(result_path)
    except Exception as exc:
        return {"valid": False, "errors": [f"Strict JSON parse failed: {exc}"], "warnings": []}

    if not isinstance(res_obj, dict):
        return {"valid": False, "errors": ["result.json root must be a JSON object"], "warnings": []}

    if work_dir and (work_dir / ".checkpoint_sha").is_file():
        ckpt_sha = (work_dir / ".checkpoint_sha").read_text(encoding="utf-8").strip()
        if ckpt_sha and sha256_file(result_path) == ckpt_sha:
            errors.append(
                "result.json still matches unreplaced early partial checkpoint (.checkpoint_sha)"
            )

    if case_path and case_path.is_file():
        case_obj = read_json_strict(case_path)
        if isinstance(case_obj, dict):
            if "case_id" in case_obj:
                if "case_id" not in res_obj or not json_equal(res_obj["case_id"], case_obj["case_id"]):
                    errors.append(
                        f"case_id mismatch: expected {case_obj['case_id']!r}, got {res_obj.get('case_id')!r}"
                    )
            contract = extract_contract_schema(case_obj)
            if contract:
                if "properties" in contract and isinstance(contract["properties"], dict):
                    if harness_contract:
                        for prop_name in contract["properties"]:
                            if prop_name not in res_obj:
                                errors.append(
                                    f"--harness-contract requires all declared fields; missing {prop_name!r}"
                                )
                    _validate_schema_node(res_obj, contract, contract, "$", errors)
                else:
                    expected_keys = [k for k in contract if k not in CONTRACT_METADATA_KEYS]
                    if harness_contract:
                        for k in expected_keys:
                            if k not in res_obj:
                                errors.append(
                                    f"--harness-contract missing declared contract field {k!r}"
                                )
                    allowed_st = parse_status_enum(contract)
                    if allowed_st and "status" in res_obj and res_obj["status"] not in allowed_st:
                        errors.append(
                            f"status {res_obj['status']!r} not in contract enum {allowed_st!r}"
                        )

    return {"valid": not errors, "errors": errors, "warnings": warnings}


# === Merged Section: Evidence Grounding ===

"""Ground slide claims in explicit sources, page fragments and table cells."""

import sys

sys.dont_write_bytecode = True
import csv, hashlib, math, re, unicodedata


def source(root, rel):
    p = (root / rel).resolve()
    if not p.is_relative_to(root.resolve()) or not p.is_file():
        raise ValueError("source unavailable: " + str(rel))
    return p


def norm(x):
    return re.sub(
        r"\s+", " ", unicodedata.normalize("NFC", str(x)).replace("\u00ad", "").replace("−", "-")
    ).strip()


def deck_text(path):
    import contextlib, sys

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    pages = []
    for n, page in enumerate(Presentation(str(path)).slides, 1):
        chunks = [f"[Slide {n}]"]

        for sh in leaves(page.shapes):
            if sh.has_text_frame:
                chunks.append(sh.text)
            if sh.has_table:
                chunks.extend(" | ".join(c.text for c in row.cells) for row in sh.table.rows)
            if sh.has_chart:
                for series in sh.chart.series:
                    chunks.append(str(series.name) + " " + " ".join(map(str, series.values)))
        if page.has_notes_slide and page.notes_slide.notes_text_frame:
            chunks.append(page.notes_slide.notes_text_frame.text)
        pages.append("\n".join(chunks))
    return "\n\n".join(pages)


class CitationReview(ValueError):
    """One citation needs a more precise source excerpt."""


def locate(text, a):
    q = norm(a.get("quote", ""))
    loc = str(a.get("locator", "")).strip()
    if not q or not loc:
        raise ValueError("need quote and locator")
    lines = text.splitlines()
    first, last = 0, len(lines)
    number = a.get("page") or a.get("slide")
    m = re.match(r"(?:p(?:age)?\.?|slide|第)\s*(\d+)(?:页|\b)", loc, re.I)
    if number is not None and m and int(m[1]) != int(number):
        raise ValueError("page and locator disagree")
    if a.get("slide") is not None and a.get("page") is not None:
        raise ValueError("use exactly one kind of page locator")
    if number is None and m:
        number = int(m[1])
    pages = [
        (j, int(v[1]))
        for j, line in enumerate(lines)
        if (v := re.fullmatch(r"\[(?:Page|Slide) (\d+)\]", line.strip()))
    ]
    row = re.fullmatch(r"(?:L|lines?\s*|rows?\s*)(\d+)(?:[-–:](?:L)?(\d+))?", loc, re.I)
    heads = [
        (j, line.lstrip("# ").strip()) for j, line in enumerate(lines) if re.match(r"^#{1,6}\s+", line)
    ]
    if number is not None:
        match = [j for j, p in pages if p == int(number)]
        if not match:
            raise ValueError(f"unknown page or slide {number}")
        first = match[0] + 1
        last = next((j for j, _ in pages if j >= first), last)
    elif row:
        first, last = int(row[1]) - 1, int(row[2] or row[1])
        if first < 0 or last <= first or last > len(lines):
            raise ValueError("invalid line span")
    elif heads:
        match = [j for j, title in heads if norm(title).casefold() == loc.casefold()]
        if len(match) != 1:
            raise ValueError("use unique Markdown heading or Lx-Ly: " + loc)
        first = match[0]
        depth = len(lines[first]) - len(lines[first].lstrip("#"))
        last = next(
            (j for j, _ in heads if j > first and len(lines[j]) - len(lines[j].lstrip("#")) <= depth),
            last,
        )
    elif pages:
        raise ValueError("include physical page or slide number")
    else:
        raise ValueError("use numbered lines for plain text")
    region = "\n".join(lines[first:last])
    # Preserve physical line numbers while resolving discretionary end-of-line hyphens.
    if q not in norm(region) and re.search(r"(?<=[a-z])-\s*\n(?=[a-z])", region):
        unwrapped = re.sub(r"(?<=[a-z])-\s*\n(?=[a-z])", "", region)
        if q in norm(unwrapped):
            if norm(unwrapped).count(q) > 1:
                raise ValueError("ambiguous quotation")
            for j in range(first, last):
                for k in range(j, min(last, j + 20)):
                    merged = norm(re.sub(r"(?<=[a-z])-\s*\n(?=[a-z])", "", "\n".join(lines[j : k + 1])))
                    if q in merged and q not in norm(
                        re.sub(r"(?<=[a-z])-\s*\n(?=[a-z])", "", "\n".join(lines[j + 1 : k + 1]))
                    ):
                        return {
                            "source": a["source_rel"],
                            "locator": loc,
                            "lines": [j + 1, k + 1],
                            "quote": q,
                            "context": q,
                            "dehyphenated": True,
                        }
            raise ValueError("use a shorter quote")
    compact = norm(region)
    if q not in compact:
        raise ValueError("quote not found at " + loc)
    if not quoted(compact, q):
        raise CitationReview("Anchor cuts part of a number")
    if compact.count(q) > 1:
        raise ValueError("ambiguous quotation; narrow the locator")
    pos = compact.index(q)
    cursor = 0
    start = end = first
    for j in range(first, last):
        chunk = norm(lines[j])
        if not chunk:
            continue
        if cursor <= pos < cursor + len(chunk):
            start = j
        if cursor + len(chunk) >= pos + len(q):
            end = j
            break
        cursor += len(chunk) + 1
    end = max(start, end)
    # Only the matched paragraph in a named section; a physical page alone is not a numeric citation.
    context = norm("\n".join(lines[start : end + 1])) if end - start < 5 else q
    if len(context) > 1200 or q not in context:
        context = q
    return {
        "source": a["source_rel"],
        "locator": loc,
        "lines": [start + 1, end + 1],
        "quote": q,
        "context": context,
    }


# Keep compound units intact, so a changed denominator cannot pass on matching numerators.
NUM = re.compile(
    r"(?<![A-Za-z0-9_])([+\-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*((?:%|‰|°C|°F|µg|μg|mg|kg|km|mL|μL|µL|[fpnuμµmkMGT]?(?:W|V|A|Pa|J|Hz|Ω|mol|M)|mV|kPa|MPa|ms|min|nm|mm|cm|GHz|MHz|kHz|Hz|mA|mol|ppm|mmol|mM|μM|µM|g|h|s|L|V|K|C|m|W|Pa|d|years?|stations?)(?:/(?:[μµumk]?g|[μµum]?L|m[lL]|mol|cm[²³]?|mm[²³]?|m[²³]?|s|min|d|h|yr|km[²³]?))?)?(?![a-zA-Z0-9_])"
)

STAGING_NUM_RE = re.compile(
    r"(?:"
    r"\b(?:slide|slides|page|pages|step|steps|part|parts|point|points|section|sections|phase|phases|stage|stages|question|q)\s*#?\d+(?:\.\d+)*(?:\s*[-–]\s*\d+)?\b"
    r"|\b\d+(?:\.\d+)?\s*(?:seconds?|secs?|minutes?|mins?)\b"
    r"|第\s*\d+\s*[页步节条题点阶段]"
    r"|\d+\s*(?:秒|分钟)"
    r")",
    re.I,
)

STRUCTURAL_REF_RE = re.compile(
    r"(?:"
    r"\b(?:fig(?:ure)?s?\.?|tab(?:le)?s?\.?|eq(?:uation)?s?\.?|sec(?:tion)?s?\.?|slide|step|phase|stage|part|appendix|panel|q)\s*#?[A-Za-z]?\d+(?:\.\d+)*[a-z]?\b"
    r"|(?:图|表|式|公式|第)\s*\d+(?:\.\d+)*\s*[页步节条题点]?"
    r")",
    re.I,
)


def strip_structural_refs(text):
    return STRUCTURAL_REF_RE.sub(" ", str(text or ""))


def format_speaker_notes(raw):
    if isinstance(raw, dict):
        parts = []
        for k, label in (("transition", "Transition"), ("emphasis", "Emphasis"), ("backup", "Backup")):
            v = str(raw.get(k) or "").strip()
            if v:
                parts.append(f"{label}: {v}")
        extra = str(raw.get("text") or raw.get("notes") or "").strip()
        if extra:
            parts.append(extra)
        return " | ".join(parts)
    return str(raw or "").strip()


def strip_staging_numbers(note_text):
    return STAGING_NUM_RE.sub(" ", str(note_text or ""))


def notes_jaccard(bullets, notes_text):
    b_toks = set(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]", " ".join(bullets or []).lower()))
    n_toks = set(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]", str(notes_text or "").lower()))
    if len(b_toks) < 6 or not n_toks:
        return 0.0
    return round(len(b_toks & n_toks) / float(len(b_toks | n_toks)), 3)


_HDR_UNIT_PATTERNS = [
    (
        re.compile(
            r"\((%|‰|°C|°F|µg|μg|mg|kg|km|mL|μL|µL|mV|kPa|MPa|ms|min|nm|mm|cm|GHz|MHz|kHz|Hz|mA|mol|ppm|mmol|mM|μM|µM|g|h|s|L|V|K|W|Pa|d)(?:\s+cm[-−]2|/[A-Za-z0-9²³μµ]+)?\)",
            re.I,
        ),
        1,
    ),
    (re.compile(r"(?:^|_)pct(?:$|_)", re.I), "%"),
    (re.compile(r"(?:^|_)mA(?:$|_)", re.I), "mA"),
    (re.compile(r"(?:^|_)mV(?:$|_)", re.I), "mV"),
    (re.compile(r"(?:^|_)V(?:$|_)"), "V"),
    (re.compile(r"(?:^|_)nm(?:$|_)", re.I), "nm"),
    (re.compile(r"(?:^|_)mg(?:$|_)", re.I), "mg"),
    (re.compile(r"(?:^|_)mL(?:$|_)", re.I), "mL"),
    (re.compile(r"(?:^|_)h(?:$|_)", re.I), "h"),
]


def _unit_from_col_header(hdr: str) -> str:
    h = norm(hdr)
    for token in re.findall(r"[\(\[]([^()\[\]]+)[\)\]]", h):
        match = NUM.fullmatch("1 " + token.strip())
        if match and match[2]:
            return match[2].replace("µ", "μ")
    for pat, repl in _HDR_UNIT_PATTERNS:
        m = pat.search(h)
        if m:
            u = m.group(repl) if isinstance(repl, int) else repl
            return u.replace("µ", "μ")
    return ""


def _row_metrics(span, texts):
    name = span["source"]
    if not name.lower().endswith((".csv", ".tsv")):
        return []
    rows = csv.reader(texts[name].splitlines(), delimiter="\t" if name.lower().endswith(".tsv") else ",")
    headers = next(rows, [])
    result = []
    for cells in rows:
        if rows.line_num not in range(span["lines"][0],span["lines"][1]+1) or len(headers)!=len(cells):
            continue
        for title, value in zip(headers,cells):
            unit = "mA/cm²" if title.endswith("_mA_cm2") else _unit_from_col_header(title)
            for number, explicit in quantities(value):
                result.append((number, explicit or unit))
    return result


def quantities(text):
    out = []
    for line in str(text).splitlines():
        # Scientific publishers group thousands with spaces.
        val = re.sub(
            r"(?<![\d.])(\d{1,3})(?:[ \u2009\u202f\u00a0]\d{3})+(?!\d)",
            lambda m: re.sub(r"\s", "", m[0]),
            norm(line),
        )
        for n, u in NUM.findall(val):
            out.append((n.replace(",", ""), u.replace("µ", "μ")))
    return out


def chart_rows(root, cfg):
    f = source(root, cfg["source_rel"])
    with f.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if f.suffix.lower() == ".tsv" else ",")
        cols = reader.fieldnames or []
        if len(set(cols)) != len(cols):
            raise ValueError("ambiguous CSV headers")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError("CSV row width mismatch")
    key = cfg["category"]
    keys = cfg["series"]
    if (
        not isinstance(keys, list)
        or not keys
        or len(set(keys)) != len(keys)
        or not all(k in cols for k in [key, *keys])
    ):
        raise ValueError("invalid chart columns")
    if key in keys:
        raise ValueError("category cannot also be a data series")
    labels = [r[key].strip() for r in rows]
    if not labels or len(set(labels)) != len(labels) or not all(labels):
        raise ValueError("category keys must be unique and nonempty")

    def number(token):
        from decimal import Decimal

        v = float(token)
        if v == 0 and Decimal(token) != 0:
            raise ValueError("chart underflow; rescale with declared units")
        return v

    values = {k: [number(r[k]) for r in rows] for k in keys}
    if not all(math.isfinite(x) for col in values.values() for x in col):
        raise ValueError("non-finite chart value")
    return {
        "source": cfg["source_rel"],
        "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
        "category": key,
        "labels": labels,
        "values": values,
        "rows": [2, len(rows) + 1],
    }


def _matching_lines(root, source, replacement):
    """Return the physical line range of one CSV/TSV record, including quoted line breaks."""
    path=(root/source["source_rel"]).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        return None
    with path.open(encoding="utf-8-sig",newline="") as fh:
        reader=csv.reader(fh,delimiter="\t" if path.suffix.lower()==".tsv" else ",")
        cols=next(reader,[])
        if len(cols)!=len(set(cols)) or any(cols.count(k)!=1 for k in (source["key"],source["field"])):
            return None
        k,v=cols.index(source["key"]),cols.index(source["field"])
        found=None
        while True:
            start=reader.line_num+1
            row=next(reader,None)
            if row is None:
                return found
            if not row:
                continue
            if len(row)!=len(cols):
                return None
            if row[k]==source["equals"]:
                if found or row[v]!=replacement:
                    return None
                found=(start,reader.line_num)


def check_cell(root, source, replacement):
    return _matching_lines(root,source,replacement) is not None


def quoted(text, fragment):
    """An excerpt must not cut a signed decimal, exponent or fractional part in half."""
    if not isinstance(text,str) or not isinstance(fragment,str) or not fragment or fragment not in text:
        return False
    if not re.search(r"\d",fragment):
        return True
    numbers = list(re.finditer(r"(?:[+−-][ \t]*)?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?",text))
    for literal in re.finditer(re.escape(fragment),text):
        if not any(n.start()<boundary<n.end() for n in numbers
                   for boundary in (literal.start(),literal.end())):
            return True
    return False

def patch_evidence(slide, spans, root):
    issues = []
    for patch in slide.get("patches",[]):
        target = str(patch.get("new", ""))
        src = patch.get("source")
        if "source" in patch:
            located = (_matching_lines(root,src,target) if isinstance(src,dict) and
                       all(isinstance(src.get(k),str) and src[k] for k in ("source_rel","key","field","equals")) else None)
            if not located:
                issues.append("CSV key or value mismatch")
            elif not any(s["source"]==src["source_rel"] and len(s.get("lines",[]))==2 and
                         located[0]<=s["lines"][0]<=s["lines"][1]<=located[1] and
                         quoted(s["context"],target) for s in spans):
                issues.append("CSV record does not coincide with the cited source row")
        if "quote" in patch:
            q = patch["quote"]
            if not quoted(q,target) or not any(quoted(a["quote"],q) and quoted(a["context"],q) for a in spans):
                issues.append("Patch quote must include the complete replacement and match the cited record")
    return issues


def check_slide(slide, texts, root):
    anchors = slide.get("source_anchors") or []
    if not anchors:
        raise ValueError("no anchor")
    spans = []
    for a in anchors:
        if not isinstance(a, dict) or not a.get("source_rel"):
            raise ValueError("empty source")
        rel = a["source_rel"]
        if rel not in texts:
            raise ValueError("cannot read source text: " + rel)
        spans.append(locate(texts[rel], a))
    findings = patch_evidence(slide, spans, root)
    if findings:
        raise CitationReview(" | ".join(findings))
    crop = slide.get("pdf_crop")
    if crop:
        if not slide.get("caption") or not any(
            a["source_rel"] == crop["source_rel"] and a.get("page") == crop["page"] for a in anchors
        ):
            raise ValueError("PDF crop requires caption and explicit same-page anchor")
    rows = chart_rows(root, slide["chart"]) if (isinstance(slide.get("chart"), dict) and slide["chart"].get("source_rel")) else None
    values = [quantities(x["quote"] if slide.get("check_quoted_numbers") else x["context"])
              + _row_metrics(x, texts) for x in spans]
    notes_str = format_speaker_notes(slide.get("speaker_notes", ""))
    tbl_cells = []
    if isinstance(slide.get("table"), dict) and not slide["table"].get("source_rel"):
        tbl_cells.extend(str(h) for h in slide["table"].get("headers", []))
        for row in slide["table"].get("rows", []):
            if isinstance(row, list):
                tbl_cells.extend(str(c) for c in row)
    body = [
        slide.get("title", ""),
        *slide.get("bullets", []),
        slide.get("caption", ""),
        notes_str,
        *tbl_cells,
    ]
    body.extend(str(p["new"]) for p in slide.get("patches", []) if "new" in p and p["new"] is not None)
    # Strip pure structural references (Fig. 2, Table 1, Section 3) & speaker-note pacing markers before numeric grounding
    claim_sources = [
        strip_structural_refs(slide.get("title", "")),
        *[strip_structural_refs(b) for b in slide.get("bullets", [])],
        strip_structural_refs(slide.get("caption", "")),
        strip_structural_refs(strip_staging_numbers(notes_str)),
        *tbl_cells,
    ]
    claim_sources.extend(str(p["new"]) for p in slide.get("patches", []) if "new" in p and p["new"] is not None)
    claims = quantities("\n".join(claim_sources))
    for m in slide.get("verified_metrics", []):
        claims += quantities(m)

    # One matching number cannot justify reversing a threshold.
    def inequalities(line):
        line = norm(line).replace("<=", "≤").replace(">=", "≥")
        for m in NUM.finditer(line):
            prefix = line[: m.start()].rstrip()
            if prefix.endswith(("<", ">", "≤", "≥")):
                yield prefix[-1], m[1].replace(",", ""), (m[2] or "").replace("µ", "μ")

    cited_limits = {v for sp in spans for v in inequalities(sp["context"])}
    for line in body:
        for limit in inequalities(line):
            if limit not in cited_limits:
                raise ValueError("unsupported threshold direction: " + "".join(limit))
    matched = []
    for num, unit in dict.fromkeys(claims):
        where = [
            j + 1
            for j, v in enumerate(values)
            if any(n == num and (not unit or u == unit) for n, u in v)
        ]
        if not where:
            raise ValueError("unsupported number or unit at cited lines: " + num + unit)
        matched.append({"value": num, "unit": unit, "anchor_ids": where})
    links = []
    for link in slide.get("claim_links", []):
        phrase = norm(link["text"])
        pos = link["anchor"]
        if type(pos) != int or not 1 <= pos <= len(spans):
            raise ValueError("invalid linked anchor")
        if not phrase or not any(phrase in norm(v) for v in body):
            raise ValueError("claim missing from slide: " + phrase)
        cited = spans[pos - 1]["quote"]
        if not set(inequalities(phrase)) <= set(inequalities(cited)):
            raise ValueError("threshold not supported by linked quote")
        if not quantities(phrase) or not all(v in quantities(cited) for v in quantities(phrase)):
            raise ValueError("linked number or unit not in specified quote: " + phrase)
        links.append(dict(text=phrase, anchor=pos))
    if rows:
        seen_cells = set()
        for b in slide["chart"].get("evidence", []):
            ident = (b["series"], b["label"])
            if ident in seen_cells:
                raise ValueError("duplicate chart evidence binding")
            seen_cells.add(ident)
            value = rows["values"][b["series"]][rows["labels"].index(b["label"])]
            pos = b["anchor"]
            if (
                type(pos) != int
                or not 1 <= pos <= len(spans)
                or not any(
                    float(n) == value and u == b["unit"] for n, u in quantities(spans[pos - 1]["quote"])
                )
            ):
                raise ValueError("chart cell differs from its source quote")
            links.append(dict(cell=[b["series"], b["label"]], anchor=pos, value=value))
        if slide["chart"].get("require_all_cells") and len(seen_cells) != len(rows["labels"]) * len(
            rows["values"]
        ):
            raise ValueError("missing chart evidence binding")
    if slide.get("seconds") is not None and (
        not math.isfinite(float(slide["seconds"])) or float(slide["seconds"]) <= 0
    ):
        raise ValueError("seconds must be positive")
    return {
        "slide": slide.get("slide_number"),
        "anchors": spans,
        "metrics": matched,
        "links": links,
        "chart": rows,
        "crop": crop,
    }


# === Merged Section: Native PPTX Deck Primitives ===

"""Native chart, object-level revision, template binding and rendered-output controls."""

import sys

sys.dont_write_bytecode = True
import io, hashlib, re, math


def keep_units(t):
    return re.sub(
        r"(?<=\d)[ \t]+(?=(?:µg|μg|mg|kg|mL|μL|µL|[fpnuμµmkMGT]?(?:W|V|A|Pa|J|Hz|Ω|mol|M)|mV|kPa|MPa|ms|min|km|nm|mm|cm|years?|stations?|GHz|MHz|kHz|Hz|mA|mol|ppm|mM|μM|µM|g|h|s|L|V|K|°C|°F|%)(?![A-Za-z]))",
        "\u00a0",
        t,
    )


def write_bullet_paragraph(p, text, font_pt=None):
    """Write a bullet paragraph with bold lead-in before `:`/`：` for rapid academic scannability."""
    import contextlib

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.util import Pt
    except ImportError:
        p.text = keep_units(text)
        return
    clean = keep_units(str(text))
    m = re.match(r"^([^:：\n]{2,36}[:：])(\s+.+)$", clean)
    if m:
        p.text = ""
        r1 = p.add_run()
        r1.text = m.group(1)
        r1.font.bold = True
        if font_pt:
            r1.font.size = Pt(font_pt)
        r2 = p.add_run()
        r2.text = m.group(2)
        if font_pt:
            r2.font.size = Pt(font_pt)
    else:
        p.text = clean
        if font_pt:
            p.font.size = Pt(font_pt)
    p.space_after = Pt(5)
    p.line_spacing = 1.12


def add_table(slide, area, root, cfg):
    """Render a native editable academic comparison table (from CSV/TSV or inline headers+rows)."""
    import contextlib, csv

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.dml.color import RGBColor
            from pptx.enum.dml import MSO_THEME_COLOR
            from pptx.util import Pt
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    if cfg.get("source_rel"):
        f = source(root, cfg["source_rel"])
        with f.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t" if f.suffix.lower() == ".tsv" else ",")
            cols = cfg.get("columns") or list(reader.fieldnames or [])
            raw_rows = list(reader)
            if len(set(cols)) != len(cols) or set(cols) - set(reader.fieldnames or []):
                raise ValueError("Invalid or duplicated table columns")
            if any(None in row or None in row.values() for row in raw_rows):
                raise ValueError("Ragged table")
            if "max_rows" in cfg and len(raw_rows) > int(cfg["max_rows"]):
                raise ValueError("No silent row truncation. Select row_range or split the table")
            if cfg.get("row_range"):
                lo, hi = cfg["row_range"]
                if not 1 <= lo <= hi <= len(raw_rows):
                    raise ValueError("Invalid table row_range")
                raw_rows = raw_rows[lo - 1 : hi]
            headers = [str(c) for c in cols]
            rows = [[str(r.get(c, "")).strip() for c in cols] for r in raw_rows]
    else:
        headers = [str(h) for h in cfg.get("headers", [])]
        rows = [[str(c) for c in row] for row in cfg.get("rows", [])]
    if not headers or not rows:
        raise ValueError("table requires non-empty headers and rows")
    nrows = len(rows) + 1
    ncols = len(headers)
    if any(len(r) != ncols for r in rows):
        raise ValueError("table row width mismatch")
    x, y, w, h = area
    row_h = min(h, int(max(1, nrows) * 420000))
    gf = slide.shapes.add_table(nrows, ncols, x, y, w, row_h)
    gf.name = "Table | " + str(cfg.get("source_rel") or cfg.get("title") or "comparison")
    tbl = gf.table
    for ci, width in enumerate(column_widths([headers, *rows], w)):
        tbl.columns[ci].width = width
    body_pt = 11.5 if ncols >= 5 or nrows >= 7 else 12.5
    for ci, htxt in enumerate(headers):
        cell = tbl.cell(0, ci)
        cell.fill.solid()
        cell.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
        cell.text_frame.word_wrap = True
        p = cell.text_frame.paragraphs[0]
        p.text = keep_units(htxt)
        p.font.bold = True
        p.font.size = Pt(body_pt)
        p.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for ri, row in enumerate(rows, 1):
        bg = RGBColor(0xF3, 0xF6, 0xFA) if ri % 2 == 1 else RGBColor(0xFF, 0xFF, 0xFF)
        for ci, val in enumerate(row):
            cell = tbl.cell(ri, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            cell.text_frame.word_wrap = True
            p = cell.text_frame.paragraphs[0]
            p.text = keep_units(val)
            p.font.size = Pt(body_pt)
            if ci == 0:
                p.font.bold = True
            p.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    return gf


def add_source_footer(doc, sl, item, idx, total):
    """Write a subtle non-overlapping slide-level source provenance footer on content slides."""
    if item.get("show_source_footer") is False or idx == 1:
        return
    footer = str(item.get("source_footer") or "").strip()
    if not footer:
        ancs = item.get("source_anchors") or []
        parts = []
        for a in ancs[:2]:
            if isinstance(a, dict) and a.get("source_rel"):
                src_n = str(a["source_rel"]).split("/")[-1]
                loc = str(a.get("locator") or "").strip()
                parts.append(f"{src_n} ({loc})" if loc else src_n)
        if parts:
            footer = "Source: " + "; ".join(parts)
    if not footer:
        return
    import contextlib

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.dml.color import RGBColor
            from pptx.util import Pt
    except ImportError:
        return
    # Prefer existing empty template footer placeholder (type 15) if present
    for ph in sl.placeholders:
        if (
            int(ph.placeholder_format.type) == 15
            and ph.has_text_frame
            and not ph.text_frame.text.strip()
        ):
            ph.text_frame.text = footer[:120]
            ph.text_frame.paragraphs[0].font.size = Pt(10)
            return
    W, H = doc.slide_width, doc.slide_height
    fx, fy, fw, fh = int(0.055 * W), int(0.925 * H), int(0.89 * W), int(0.048 * H)
    # Only add textbox footer if it does NOT overlap any non-empty existing shape
    for sh in sl.shapes:
        if sh.has_text_frame and not sh.text.strip():
            continue
        a, b, c, d = bounds(sh)
        if c <= 0 or d <= 0:
            continue
        if max(0, min(fx + fw, a + c) - max(fx, a)) * max(0, min(fy + fh, b + d) - max(fy, b)) > 0:
            return
    tb = sl.shapes.add_textbox(fx, fy, fw, fh)
    tb.name = "Source Footer"
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = footer[:120]
    p.font.size = Pt(10)
    p.font.color.rgb = RGBColor(0x5A, 0x65, 0x77)


def render_deck_contact_sheet(png_paths, dest):
    """Stitch all rendered slide PNGs into one crisp 2-column visual audit contact sheet."""
    if not png_paths:
        return None
    import contextlib

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    resamp = getattr(Image, "Resampling", Image).LANCZOS
    thumbs = []
    for p in png_paths:
        try:
            with Image.open(p) as raw:
                rgb = raw.convert("RGB")
                rgb.thumbnail((640, 380), resample=resamp)
                thumbs.append((p.name, rgb))
        except Exception:
            continue
    if not thumbs:
        return None
    cols = 2 if len(thumbs) > 1 else 1
    rows = (len(thumbs) + cols - 1) // cols
    pad, hdr = 14, 22
    cw = max(im.width for _, im in thumbs)
    ch = max(im.height for _, im in thumbs)
    sheet = Image.new("RGB", (cols * (cw + pad) + pad, rows * (ch + hdr + pad) + pad), (244, 246, 250))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for i, (name, im) in enumerate(thumbs):
        r, c = divmod(i, cols)
        x = pad + c * (cw + pad)
        y = pad + r * (ch + hdr + pad)
        draw.text((x, y + 3), f"Slide {i + 1}: {name}", fill=(15, 23, 42), font=font)
        sheet.paste(im, (x, y + hdr))
        draw.rectangle(
            [x, y + hdr, x + im.width - 1, y + hdr + im.height - 1], outline=(148, 163, 184), width=1
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest)
    return {"contact_sheet": dest.name, "slides": len(thumbs), "size": list(sheet.size)}


def bounds(s):
    return [int(getattr(s, k) or 0) for k in ("left", "top", "width", "height")]


def catalog(doc):
    return [
        {
            "index": i,
            "layouts": [
                {
                    "index": j,
                    "name": l.name,
                    "placeholders": [
                        dict(
                            idx=s.placeholder_format.idx,
                            kind=str(s.placeholder_format.type),
                            name=s.name,
                            emu=bounds(s),
                        )
                        for s in l.placeholders
                    ],
                }
                for j, l in enumerate(m.slide_layouts)
            ],
        }
        for i, m in enumerate(doc.slide_masters)
    ]


def leaves(shapes):
    for s in shapes:
        if s.shape_type == 6:
            yield from leaves(s.shapes)
        else:
            yield s


def describe(s):
    row = dict(
        id=s.shape_id,
        name=s.name,
        kind=str(s.shape_type),
        emu=bounds(s),
        placeholder=s.placeholder_format.idx if s.is_placeholder else None,
    )
    if s.has_text_frame:
        row["text"] = s.text
    if s.has_table:
        row["cells"] = [[c.text for c in r.cells] for r in s.table.rows]
    if s.has_chart:
        row["chart_xml"] = hashlib.sha256(s.chart.part.blob).hexdigest()
        try:
            row["chart"] = read_chart(s)
        except (AttributeError, ValueError, IndexError, TypeError, NotImplementedError):
            row["chart_kind"] = "inspect original chart XML"
        row["chart_parts"] = {
            r.rId: hashlib.sha256(r.target_part.blob).hexdigest()
            for r in s.chart.part.rels.values()
            if not r.is_external
        }
    if is_picture(s):
        row["image_sha256"] = hashlib.sha256(s.image.blob).hexdigest()
        row["crop"] = [getattr(s, "crop_" + k) for k in ("left", "right", "top", "bottom")]
    if s.shape_type == 6:
        row["children"] = objects(s)
    return row


def objects(slide):
    return [describe(s) for s in slide.shapes]


def shape_by_id(slide, key):
    hits = [s for s in leaves(slide.shapes) if s.shape_id == key and type(key) == int]
    if len(hits) != 1:
        raise ValueError("cannot resolve shape_id " + str(key))
    return hits[0]


def select_layout(doc, item, n):
    mi = item.get("master_index", 0)
    if type(mi) != int or not 0 <= mi < len(doc.slide_masters):
        raise ValueError("unknown master")
    layouts = doc.slide_masters[mi].slide_layouts
    if "layout_index" not in item and item.get("layout_name"):
        wanted = str(item["layout_name"]).strip()
        for idx, lay in enumerate(layouts):
            if lay.name == wanted:
                return lay, idx
        for idx, lay in enumerate(layouts):
            if lay.name.strip().lower() == wanted.lower():
                return lay, idx
        raise ValueError("unknown layout name: " + wanted)
    li = item.get("layout_index", 0 if n == 1 or len(layouts) == 1 else 1)
    if type(li) != int or not 0 <= li < len(layouts):
        raise ValueError("unknown layout")
    if item.get("layout_name") and layouts[li].name != item["layout_name"]:
        raise ValueError("layout name does not match index")
    return layouts[li], li


def _soft_punct(s):
    return (
        str(s)
        .replace("\u00a0", " ")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2212", "-")
    )


def edit_runs(shape, old, new):
    if hasattr(shape, "text_frame") and old and old not in shape.text and keep_units(old) in shape.text:
        old = keep_units(old)
        new = keep_units(new)
    if (
        not hasattr(shape, "text_frame")
        or not old
        or old == new
        or not isinstance(new, str)
        or "\n" in new
    ):
        raise ValueError("invalid text patch")
    hits = []
    for para in shape.text_frame.paragraphs:
        if old in para.text:
            hits.append(para)
    if not hits:
        norm_old = _soft_punct(old)
        cand = []
        for para in shape.text_frame.paragraphs:
            pt = para.text
            np_txt = _soft_punct(pt)
            if norm_old and np_txt.count(norm_old) == 1:
                idx = np_txt.index(norm_old)
                cand.append((para, pt[idx : idx + len(norm_old)]))
        if len(cand) == 1:
            edit_paragraph(cand[0][0], cand[0][1], new)
            return
    if len(hits) != 1 or hits[0].text.count(old) != 1:
        raise ValueError("phrase absent or ambiguous")
    edit_paragraph(hits[0], old, new)


def edit_paragraph(para, old, new):
    if not old or para.text.count(old) != 1:
        raise ValueError("Ambiguous or empty paragraph")
    full = para.text
    begin = full.index(old)
    end = begin + len(old)
    runs = para.runs
    offset = 0
    if "".join(run.text for run in runs) != full or para._p.xpath("./a:fld|./a:br"):
        # Only the contiguous strip of ordinary runs containing the match may be changed.
        left = right = count = start = 0
        selected = ()
        for node in para._p.content_children:
            if node.tag.endswith("}r"):
                count += 1
                right += len(node.text)
                if left <= begin and end <= right:
                    selected = runs[start:count]
                    offset = left
                    break
            else:
                right += len(node.text)
                left, start = right, count
        if not selected or any(c in new for c in ("\v", "\n", "\r")):
            raise ValueError("Choose one continuous text span outside fields and manual breaks")
        runs = selected
    if (
        old[0].isdigit()
        and begin
        and (
            full[begin - 1].isdigit() or full[begin - 1] in "+−-." or re.search(r"\d[eE]$", full[:begin])
        )
    ) or (old[-1].isdigit() and re.match(r"(?:\d|[.,]\d|[eE][+-]?\d)", full[end:])):
        raise ValueError("text patch would change only part of a number; supply the full quantity")
    if (
        begin
        and old[0].isascii()
        and old[0].isalpha()
        and full[begin - 1].isascii()
        and full[begin - 1].isalpha()
    ) or (
        end < len(full)
        and old[-1].isascii()
        and old[-1].isalpha()
        and full[end].isascii()
        and full[end].isalpha()
    ):
        raise ValueError("text patch splits an identifier or unit; supply the full phrase")
    import difflib

    spans = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    for run in runs:
        text = run.text
        until = offset + len(text)
        if offset < end and until > begin:
            a, b = max(0, offset - begin), min(len(old), until - begin)
            # Preserve unchanged prefix and suffix formatting (units, superscripts and linked text).
            parts = []
            for kind, i, j, k, l in spans:
                if kind == "insert":
                    if a <= i < b or i == b == len(old):
                        parts.append(new[k:l])
                elif i < b and j > a:
                    left = k + round((max(a, i) - i) * (l - k) / (j - i))
                    right = k + round((min(b, j) - i) * (l - k) / (j - i))
                    parts.append(new[left:right])
            run.text = text[: max(0, begin - offset)] + "".join(parts) + text[max(0, end - offset) :]
        offset = until
    if para.text != full[:begin] + new + full[end:]:
        raise ValueError("Replacement changed the surrounding text")


def box(doc, values):
    x, y, w, h = values
    if not (0 <= x < x + w <= 1.00000001 and 0 <= y < y + h <= 1.00000001):
        raise ValueError("box must fit slide")
    return tuple(round(a * b) for a, b in zip(values, [doc.slide_width, doc.slide_height] * 2))


def slot(slide, index):
    for s in slide.placeholders:
        if s.placeholder_format.idx == index:
            if int(s.placeholder_format.type) in (1, 3, 5, 13, 14, 15, 16):
                raise ValueError("reserved placeholder")
            return s
    raise ValueError("no placeholder idx " + str(index))


def target(doc, slide, item, field, default):
    if item.get(field + "_idx") is not None:
        return tuple(bounds(slot(slide, item[field + "_idx"])))
    return box(doc, item.get(field + "_box", default))


def chart_data(root, cfg):
    import contextlib, sys

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.chart.data import CategoryChartData
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    rows = chart_rows(root, cfg)
    data = CategoryChartData()
    data.categories = rows["labels"]
    for k, v in rows["values"].items():
        data.add_series(k, v)
    return data, rows


def _enforce_signed_bar_safe(ch, values):
    """For bar/column charts with negative values, disable invertIfNegative and keep axis labels clear of bars."""
    import contextlib
    ct = str(getattr(ch, "chart_type", ""))
    if not ("BAR_" in ct or "COLUMN_" in ct):
        return
    if not any(v is not None and float(v) < 0 for v in values):
        return
    try:
        for s in ch.series:
            s.invert_if_negative = False
    except Exception:
        pass
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.enum.chart import XL_AXIS_CROSSES, XL_TICK_LABEL_POSITION
        ch.value_axis.crosses = XL_AXIS_CROSSES.AUTOMATIC
        ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
    except Exception:
        pass


def add_chart(slide, area, root, cfg):
    import contextlib, sys

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
            from pptx.util import Pt
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    data, rows = chart_data(root, cfg)
    typ = {
        "bar": XL_CHART_TYPE.BAR_CLUSTERED,
        "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
        "line": XL_CHART_TYPE.LINE_MARKERS,
    }[cfg.get("kind", "column")]
    gf = slide.shapes.add_chart(typ, *area, data)
    gf.name = "Data | " + rows["source"]
    ch = gf.chart
    ch.has_title = False
    ch.has_legend = len(rows["values"]) > 1
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
    ch.category_axis.tick_labels.font.size = Pt(14)
    ch.value_axis.tick_labels.font.size = Pt(12)
    if cfg.get("axis_format"):
        ch.value_axis.tick_labels.number_format = cfg["axis_format"]
    if cfg.get("axis_title"):
        ch.value_axis.has_title = True
        ch.value_axis.axis_title.text_frame.text = cfg["axis_title"]
        ch.value_axis.axis_title.text_frame.paragraphs[0].font.size = Pt(13)
    flat_vals = [v for series in rows["values"].values() for v in series]
    min_v = min(flat_vals)
    if min_v >= 0 and cfg.get("kind") != "line":
        ch.value_axis.minimum_scale = 0
    elif min_v < 0 and cfg.get("kind") != "line":
        ch.value_axis.minimum_scale = math.floor(min_v * 1.22) if abs(min_v) >= 5 else min_v * 1.22
    _enforce_signed_bar_safe(ch, flat_vals)
    if cfg.get("labels", True):
        plot = ch.plots[0]
        plot.has_data_labels = True
        plot.data_labels.font.size = Pt(15)
        plot.data_labels.number_format = cfg.get("format", "General")
        if cfg.get("kind") != "line":
            plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    if cfg.get("kind", "column") == "column" and cfg.get("labels", True):
        peak = max(flat_vals)
        if peak > 0:
            ch.value_axis.maximum_scale = math.ceil(peak * 1.22) if peak >= 5 else peak * 1.22
    return gf


def read_chart(shape):
    ch = shape.chart
    return {
        "labels": [str(v.label) for v in ch.plots[0].categories],
        "series": [{"name": s.name, "values": list(s.values)} for s in ch.series],
    }


def patch(slide, item, root):
    records = []
    for task in item.get("patches", []):
        obj = shape_by_id(slide, task["shape_id"])
        edit_runs(obj, task["old"], task["new"])
        records.append(dict(task, shape_name=obj.name))
    if item.get("chart"):
        cfg = item["chart"]
        obj = shape_by_id(slide, cfg["shape_id"])
        if not obj.has_chart:
            raise ValueError("selected object is not a chart")
        old = read_chart(obj)
        if cfg.get("expected_labels") != old["labels"]:
            raise ValueError("category precondition failed")
        data, rows = chart_data(root, cfg)
        if len(old["series"]) != len(rows["values"]):
            raise ValueError("number of chart series changed")
        if rows["labels"] != old["labels"] and not cfg.get("allow_category_change"):
            raise ValueError("New category order differs. Reconcile the table first.")
        if [a["name"] for a in old["series"]] != list(rows["values"]) and not cfg.get(
            "allow_series_rename"
        ):
            raise ValueError("Series name, order or unit changed")
        axis = obj.chart.value_axis
        values = [x for col in rows["values"].values() for x in col]
        if axis.minimum_scale is not None and min(values) < axis.minimum_scale:
            if not cfg.get("allow_axis_change"):
                raise ValueError("Updated data below fixed axis minimum")
            axis.minimum_scale = None
        if axis.maximum_scale is not None and max(values) > axis.maximum_scale:
            if not cfg.get("allow_axis_change"):
                raise ValueError("Updated data above fixed axis maximum")
            axis.maximum_scale = None
        obj.chart.replace_data(data)
        _enforce_signed_bar_safe(obj.chart, values)
        if (
            cfg.get("allow_axis_change")
            and "COLUMN_CLUSTERED" in str(obj.chart.chart_type)
            and obj.chart.value_axis.maximum_scale is not None
        ):
            peak = max(x for col in rows["values"].values() for x in col)
            if peak > 0:
                obj.chart.value_axis.maximum_scale = max(obj.chart.value_axis.maximum_scale, peak * 1.22)
        records.append(
            dict(shape_id=obj.shape_id, before_chart=old, after_chart=read_chart(obj), source=rows)
        )
    return records


def _parse_chart_num(val):
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val), False
    s = str(val).strip().replace(",", "").replace("−", "-")
    is_pct = s.endswith("%")
    if is_pct:
        s = s[:-1].strip()
    return float(s), is_pct


def update_chart_point(shape, task):
    """Surgically update a single chart point (handling %/decimal scale and unnamed 1-series charts) and sync workbook."""
    import contextlib
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.chart.data import CategoryChartData
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    if not shape.has_chart or len(shape.chart.plots) != 1:
        raise ValueError("Select one simple category chart")
    old = read_chart(shape)
    labels = list(old["labels"])
    cat = str(task["category"])
    if cat not in labels:
        raise ValueError("Unknown chart category: " + cat)
    ci = labels.index(cat)
    s_list = old["series"]
    sname = task.get("series")
    if sname is not None and str(sname) != "":
        matches = [i for i, s in enumerate(s_list) if s["name"] == str(sname)]
        if len(matches) != 1:
            raise ValueError("Unknown or ambiguous chart series: " + str(sname))
        si = matches[0]
    elif "series_index" in task:
        si = int(task["series_index"])
        if not 0 <= si < len(s_list):
            raise ValueError("series_index out of range")
    elif len(s_list) == 1:
        si = 0
    else:
        raise ValueError("Specify series name for multi-series chart")
    cur_v = float(s_list[si]["values"][ci])
    new_v, new_is_pct = _parse_chart_num(task["new"])
    # Handle decimal-stored percentages (e.g. chart stores 0.83 while task says old="83%", new="85%")
    if task.get("old") is not None:
        old_v, old_is_pct = _parse_chart_num(task["old"])
        if math.isclose(cur_v, old_v, rel_tol=1e-6, abs_tol=1e-9):
            pass
        elif (old_is_pct or abs(cur_v) <= 1.5) and math.isclose(cur_v, old_v / 100.0, rel_tol=1e-6, abs_tol=1e-9):
            new_v = new_v / 100.0
        else:
            raise ValueError(f"Chart point precondition failed: current={cur_v}, expected={task['old']}")
    elif new_is_pct and 0 <= abs(cur_v) <= 1.5 and abs(new_v) > 1.5:
        new_v = new_v / 100.0
    if math.isclose(cur_v, new_v, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError("No effective change in update_chart_point")
    data = CategoryChartData()
    data.categories = labels
    val_map = {}
    for idx, s in enumerate(s_list):
        vals = list(s["values"])
        if idx == si:
            vals[ci] = new_v
        data.add_series(s["name"], vals)
        val_map[s["name"]] = vals
    axis = shape.chart.value_axis
    all_vals = [x for col in val_map.values() for x in col]
    if axis.minimum_scale is not None and min(all_vals) < axis.minimum_scale:
        axis.minimum_scale = None
    if axis.maximum_scale is not None and max(all_vals) > axis.maximum_scale:
        axis.maximum_scale = None
    shape.chart.replace_data(data)
    _enforce_signed_bar_safe(shape.chart, all_vals)
    src_obj = {"labels": labels, "values": val_map, "source": str(task.get("source") or "inline_chart_point")}
    verify_workbook(shape, src_obj)
    return {
        "shape_id": shape.shape_id,
        "before_chart": old,
        "after_chart": read_chart(shape),
        "source": src_obj,
        "category": cat,
        "series": s_list[si]["name"],
        "old_value": cur_v,
        "new_value": new_v,
    }


def _svg_blob_to_png(blob):
    """Best-effort SVG-to-PNG conversion (cairosvg / rsvg-convert / inkscape) so SVG assets never crash Pillow."""
    head = blob[:512].lstrip()
    if not (head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in blob[:2048])):
        return blob
    try:
        import cairosvg  # type: ignore
        return cairosvg.svg2png(bytestring=blob, scale=2.0)
    except Exception:
        pass
    import pathlib, secrets, shutil, subprocess, tempfile
    for cmd_name in ("rsvg-convert", "inkscape"):
        exe = shutil.which(cmd_name)
        if exe:
            td = pathlib.Path(tempfile.gettempdir()) / f"svg-{secrets.token_hex(6)}"
            try:
                td.mkdir(parents=True, exist_ok=True)
                sp = td / "in.svg"
                dp = td / "out.png"
                sp.write_bytes(blob)
                if cmd_name == "rsvg-convert":
                    r = subprocess.run([exe, "-d", "180", "-p", "180", "-o", str(dp), str(sp)], stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
                else:
                    r = subprocess.run([exe, str(sp), "--export-type=png", f"--export-filename={dp}"], stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
                if r.returncode == 0 and dp.is_file():
                    return dp.read_bytes()
            except Exception:
                pass
            finally:
                shutil.rmtree(td, ignore_errors=True)
    raise ValueError("SVG rasterization unavailable (convert SVG to PNG/PDF or install cairosvg/rsvg-convert)")


def picture(slide, area, blob):
    import contextlib, sys

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    blob = _svg_blob_to_png(blob)
    with Image.open(io.BytesIO(blob)) as pic:
        iw, ih = pic.size
    x, y, w, h = area
    k = min(w / iw, h / ih)
    a, b = round(k * iw), round(k * ih)
    return slide.shapes.add_picture(io.BytesIO(blob), x + (w - a) // 2, y + (h - b) // 2, a, b)


def clip_pdf(root, cfg):
    import contextlib

    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf as pdf
        except ImportError:
            import fitz as pdf
    with pdf.open(str(source(root, cfg["source_rel"]))) as doc:
        n = cfg["page"]
        if type(n) != int or not 1 <= n <= len(doc):
            raise ValueError("unknown PDF page")
        pg = doc[n - 1]
        raw_area = pdf.Rect(*cfg["rect_pt"])
        rot = int(getattr(pg, "rotation", 0) or 0) % 360
        area = raw_area
        if rot and (cfg.get("coord_space") == "unrotated" or (not pg.rect.contains(area) and pg.cropbox.contains(area))):
            area = raw_area * pg.rotation_matrix
        if area.is_empty or not pg.rect.contains(area):
            raise ValueError("review rotation or PDF crop")
        scale = min(4, 2400 / max(area.width, area.height))
        pix = pg.get_pixmap(matrix=pdf.Matrix(scale, scale), clip=area, alpha=False)
        if pix.is_unicolor and rot and area == raw_area and pg.cropbox.contains(raw_area):
            alt = raw_area * pg.rotation_matrix
            if not alt.is_empty and pg.rect.contains(alt):
                pix = pg.get_pixmap(matrix=pdf.Matrix(scale, scale), clip=alt, alpha=False)
        if pix.is_unicolor:
            raise ValueError("blank crop")
        return pix.tobytes("png")


def render_content(doc, sl, root, spec, item, body, has_body):
    import contextlib, sys

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from pptx.util import Pt
    except ImportError as exc:
        raise RuntimeError("Install the required package for this operation: " + str(exc.name)) from exc
    kind = [k for k in ("chart", "table", "image_rel", "transfer", "pdf_crop") if item.get(k)]
    if len(kind) > 1:
        raise ValueError("conflicting media types")
    if not kind:
        return
    if has_body:
        if "body_idx" not in item:
            body.left, body.top, body.width, body.height = box(
                doc, item.get("body_box", [0.055, 0.25, 0.36, 0.58])
            )
        body.text_frame.word_wrap = True
    left = 0.445 if has_body else 0.06
    x, y, w, h = target(doc, sl, item, "media", [left, 0.235, 0.94 - left, 0.64])
    if min(w, h) <= 0:
        raise ValueError("empty media placeholder")
    caption = item.get("caption")
    ch = round(0.065 * doc.slide_height) if caption else 0
    area = (x, y, w, h - ch)
    if kind[0] == "image_rel":
        picture(sl, area, source(root, item["image_rel"]).read_bytes())
    if kind[0] == "pdf_crop":
        picture(sl, area, clip_pdf(root, item["pdf_crop"]))
    if kind[0] == "chart":
        add_chart(sl, area, root, item["chart"])
    if kind[0] == "table":
        add_table(sl, area, root, item["table"])
    if kind[0] == "transfer":
        raise ValueError("Use source_slide and slots to transfer objects")
    if caption:
        obj = sl.shapes.add_textbox(x, y + h - ch, w, ch)
        obj.name = "Figure caption"
        obj.text_frame.text = caption
        obj.text_frame.word_wrap = True
        obj.text_frame.paragraphs[0].font.size = Pt(13)


def snapshot(slide):
    from xml.etree.ElementTree import canonicalize

    tokens = [canonicalize(slide._element.xml)]
    if slide.has_notes_slide:
        tokens.append(canonicalize(slide.notes_slide._element.xml))
    for obj in leaves(slide.shapes):
        if obj.has_chart:
            tokens.append(str(describe(obj)))
        if is_picture(obj):
            tokens.append(hashlib.sha256(obj.image.blob).hexdigest())
    return hashlib.sha256("\n".join(tokens).encode()).hexdigest()


def _rendered_text(frame, number):
    """The PDF renders slidenum from presentation order, not a field's saved sample."""
    return "\n".join(
        "".join(str(number) if elm.tag.endswith("}fld") and elm.get("type") == "slidenum"
                else elm.text for elm in para._p.content_children)
        for para in frame.paragraphs
    )


def inspect_page(slide, entry, page, issues, n, root):
    active = []
    charts = []
    for sh in leaves(slide.shapes):
        if sh.has_chart:
            charts.append(describe(sh).get("chart", {"unsupported": True}))
        if sh.has_chart or sh.has_table or is_picture(sh) or (sh.has_text_frame and sh.text.strip()):
            active.append(sh)
    page["picture_crops"] = [
        dict(
            shape_id=sh.shape_id,
            sha256=hashlib.sha256(sh.image.blob).hexdigest(),
            crop={k: float(getattr(sh, "crop_" + k)) for k in ("left", "right", "top", "bottom")},
        )
        for sh in active
        if is_picture(sh)
    ]
    page["charts"] = charts
    page["table_cells"] = [describe(sh)["cells"] for sh in active if sh.has_table]
    page["table_count"] = sum(1 for sh in active if sh.has_table)
    page["shape_ids"] = [sh.shape_id for sh in active]
    page["visible_text"] = [sh.text for sh in active if sh.has_text_frame and sh.text.strip()]
    if any(sh._element.xpath(".//a:fld[@type='slidenum']") for sh in active):
        pres = slide.part.package.presentation_part.presentation
        number = int(pres._element.get("firstSlideNum", "1")) + n - 1
        frames = [sh.text_frame for sh in active if sh.has_text_frame and sh.text.strip()]
        frames += [cell.text_frame for sh in active if sh.has_table
                   for row in sh.table.rows for cell in row.cells if cell.text.strip()]
        page["pdf_expected_text"] = [_rendered_text(frame, number) for frame in frames]
    page["notes"] = (
        slide.notes_slide.notes_text_frame.text
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame
        else ""
    )
    exp_notes = format_speaker_notes(entry.get("speaker_notes"))
    if exp_notes and not entry.get("keep_notes") and norm(page["notes"]) != norm(exp_notes):
        issues.append(f"p{n}: notes changed")
    if entry.get("pdf_crop") and not page["figures"]:
        issues.append(f"p{n}: missing PDF crop")
    if entry.get("chart"):
        data = chart_rows(root, entry["chart"])
        expected = {
            "labels": data["labels"],
            "series": [dict(name=k, values=v) for k, v in data["values"].items()],
        }
        if expected not in charts:
            issues.append(f"p{n}: chart differs from CSV")
    if entry.get("transfer") and not any(
        sh.name == f"Source slide {entry['transfer']['slide']} object {entry['transfer']['shape_id']}"
        for sh in active
    ):
        issues.append(f"p{n}: missing transferred object")
    for k, sh in enumerate(active):
        x, y, w, h = bounds(sh)
        for other in active[:k]:
            a, b, c, d = bounds(other)
            area = max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b))
            if sh._element.getparent() is other._element.getparent() and area > 0.045 * max(
                1, min(w * h, c * d)
            ):
                page.setdefault("overlap_candidates", []).append([other.name, sh.name])
    for txt in entry.get("bullets", []):
        if norm(txt) not in norm(" ".join(page["visible_text"])):
            issues.append(f"p{n}: body text missing")


def pdf_check(pg, page, n, issues):
    import unicodedata

    def compact(t):
        return (
            re.sub(r"\s+", "", unicodedata.normalize("NFKC", t)).replace("−", "-").replace("\u00ad", "")
        )

    visible = compact(pg.get_text())
    page["pdf_fonts"] = sorted({s[3] for s in pg.get_fonts()})
    page["pdf_text_check"] = True
    if "\ufffd" in visible or any(
        c[1] == 0 and c[0] > 32
        for run in getattr(pg, "get_texttrace", lambda: [])()
        for c in run["chars"]
    ):
        issues.append(f"p{n}: missing glyph in PDF")
    if hasattr(pg, "rect"):
        pm_mod = _load_pymupdf()
        clip_kw = {"clip": pm_mod.INFINITE_RECT()} if (pm_mod is not None and hasattr(pm_mod, "INFINITE_RECT")) else {}
        try:
            blocks = pg.get_text("dict", flags=0, **clip_kw)["blocks"]
        except TypeError:
            blocks = pg.get_text("dict", flags=0)["blocks"]
        runs = [
            s
            for blk in blocks
            for ln in blk.get("lines", [])
            for s in ln["spans"]
            if s["text"].strip()
        ]
        page["min_text_pt"] = round(min((s["size"] for s in runs), default=0), 2)
        page["rendered_text_runs"] = len(runs)
        if any(
            (
                s["bbox"][0] < -4
                or s["bbox"][1] < -2.5
                or s["bbox"][2] > pg.rect.width + 4
                or s["bbox"][3] > pg.rect.height + 2.5
            )
            and not (s["bbox"][3] <= pg.rect.height * 0.14 or s["bbox"][1] >= pg.rect.height * 0.89)
            for s in runs
        ):
            issues.append(f"p{n}: text extends beyond the PDF page")
    cells = [c for table in page.get("table_cells", []) for row in table for c in row if c.strip()]
    missing = [
        t[:90]
        for line in page.get("pdf_expected_text", page["visible_text"] + cells)
        for t in line.splitlines()
        if compact(t) not in visible
    ]
    if missing:
        page["review_text"] = missing
        issues.append(f"p{n}: PDF text mismatch; check clipping, font or reading order")


def is_picture(sh):
    # A picture inside a placeholder exposes PLACEHOLDER rather than PICTURE.
    return sh._element.tag.endswith("}pic") and hasattr(sh, "image")


def column_widths(matrix, total):
    import unicodedata

    def length(text):
        return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(text))

    scores = [max(5, min(40, max(map(length, col)))) ** 0.72 for col in zip(*matrix)]
    edges = [round(total * sum(scores[:n]) / sum(scores)) for n in range(len(scores) + 1)]
    return [b - a for a, b in zip(edges, edges[1:])]


def verify_workbook(shape, data):
    """Read back the workbook written by CategoryChartData using the standard library."""
    import zipfile
    import xml.etree.ElementTree as ET
    from decimal import Decimal

    parts = [
        r.target_part
        for r in shape.chart.part.rels.values()
        if not r.is_external and r.reltype.endswith("/package")
    ]
    if len(parts) != 1:
        raise ValueError("Expected one embedded chart workbook")
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(parts[0].blob)) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            strings = [
                "".join(t.text or "" for t in si.iter(ns + "t"))
                for si in ET.fromstring(z.read("xl/sharedStrings.xml"))
            ]
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        cells = {}
        for cell in sheet.iter(ns + "c"):
            value = cell.findtext(ns + "v")
            if value is None:
                continue
            cells[cell.get("r")] = strings[int(value)] if cell.get("t") == "s" else value

    def letter(i):
        return (letter((i - 1) // 26) if i > 26 else "") + chr(65 + (i - 1) % 26)

    for i, label in enumerate(data["labels"], 2):
        if cells.get("A" + str(i)) != label:
            raise ValueError(f"Chart workbook label mismatch at A{i}")
    for j, (name, values) in enumerate(data["values"].items(), 2):
        col = letter(j)
        if cells.get(col + "1") != name:
            raise ValueError("Chart workbook series mismatch: " + name)
        for i, expected in enumerate(values, 2):
            if not math.isclose(float(Decimal(cells[col + str(i)])), expected, rel_tol=1e-13, abs_tol=0):
                raise ValueError(f"Chart workbook value mismatch at {col}{i}")


def compare_pages(original, after, work, pairs, renderer, pdf):
    """Reuse original renders by source digest. Compare corresponding slides at identical resolution."""
    from pathlib import Path

    try:
        from PIL import Image, ImageDraw, ImageChops
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    import tempfile

    if not pdf or not pairs:
        return {}
    key = hashlib.sha256(original.read_bytes()).hexdigest()
    cache = work / "render-cache" / key
    cache.mkdir(exist_ok=True, parents=True)
    old = cache / (original.stem + ".pdf")
    if not old.is_file():
        import secrets, shutil

    @contextlib.contextmanager
    def _safe_td(parent):
        d = pathlib.Path(parent) / f"cmp_{secrets.token_hex(6)}"
        d.mkdir(parents=True, exist_ok=True)
        try:
            yield str(d)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    with _safe_td(work) as temp:
            info = renderer(original, Path(temp), pdf_only=True)
            if not info.get("pdf_rendered"):
                raise ValueError("Source rendering unavailable")
            (Path(temp) / info["pdf_file"]).replace(old)

    def thumb(pg):
        scale = min(600 / pg.rect.width, 345 / pg.rect.height)
        pix = pg.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False, colorspace=pdf.csRGB)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    rows = []
    result = []
    with pdf.open(str(old)) as a, pdf.open(str(after)) as b:
        for left, right, action in pairs:
            prev = thumb(a[left - 1]) if left is not None else None
            curr = thumb(b[right - 1])
            pct = None
            if prev and curr.size == prev.size:
                delta = ImageChops.difference(prev, curr)
                r, g, blue = delta.split()
                h = ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()
                pct = round(100 * sum(h[9:]) / (curr.width * curr.height), 4)
            result.append(dict(source_page=left, final_page=right, action=action, changed_percent=pct))
            rows.append((prev, curr))
        # Keep the complete per-slide comparison even for decks with many untouched pages.
        show = [
            i
            for i, item in enumerate(result)
            if item["action"] != "preserved" or item["changed_percent"] != 0
        ]
        if not show:
            show = list(range(len(rows)))
        names = []
        for start in range(0, len(show), 12):
            batch = show[start : start + 12]
            canvas = Image.new("RGB", (1250, 380 * len(batch) + 12), "#e8eef4")
            draw = ImageDraw.Draw(canvas)
            for line, i in enumerate(batch):
                it = result[i]
                for col, im in enumerate(rows[i]):
                    if im is None:
                        continue
                    x, y = 12 + col * 620, 12 + line * 380
                    label = (
                        ("Source  " + str(it["source_page"]))
                        if not col
                        else ("Final  " + str(it["final_page"]) + "     " + it["action"])
                    )
                    if col and it["changed_percent"] is not None:
                        label += "     changed pixels: " + str(it["changed_percent"]) + "%"
                    draw.text((x + 4, y), label, fill="#1b3850")
                    canvas.paste(im, (x + (600 - im.width) // 2, y + 20 + (345 - im.height) // 2))
            name = "before_after_diff" + ("_" + str(start // 12 + 1) if start else "") + ".png"
            canvas.save(work / name)
            names.append(name)
    return {"sheets": names, "pages": result, "source_sha256": key}


def _load_pymupdf():
    """Safely load PyMuPDF (`pymupdf` first, `fitz` fallback) without stdout pollution."""
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf as _pm  # type: ignore
            return _pm
        except ImportError:
            try:
                import fitz as _pm  # type: ignore
                return _pm
            except ImportError:
                return None


def audit_pdf_page_geometry(pg, page, n):
    """Post-render PyMuPDF geometry audit inspecting real rendered text & image bounding boxes.

    Detects text-text overlaps (line-level), text-foreground-image overlaps, out-of-page clipping,
    and dense text overflow. Writes structured metrics to `page["pdf_geometry"]` and returns
    advisory warnings (never blocks delivery).
    """
    advisories = []
    if not hasattr(pg, "rect"):
        page["pdf_geometry"] = {"available": False}
        return advisories
    pw, ph = float(pg.rect.width), float(pg.rect.height)
    if pw <= 0 or ph <= 0:
        page["pdf_geometry"] = {"available": False}
        return advisories

    pm_mod = _load_pymupdf()
    clip_kw = {"clip": pm_mod.INFINITE_RECT()} if (pm_mod is not None and hasattr(pm_mod, "INFINITE_RECT")) else {}
    try:
        raw_dict = pg.get_text("dict", flags=0, **clip_kw)
    except TypeError:
        raw_dict = pg.get_text("dict", flags=0)
    blocks = raw_dict.get("blocks", []) if isinstance(raw_dict, dict) else []

    text_boxes = []
    text_lines = []
    all_runs = []
    clipped_text = 0
    clipped_body_text = 0
    total_chars = 0

    for blk in blocks:
        if blk.get("type", 0) != 0:
            continue
        blk_spans = []
        for ln in blk.get("lines", []):
            ln_spans = [s for s in ln.get("spans", []) if str(s.get("text", "")).strip()]
            if not ln_spans:
                continue
            lx0 = min(float(s["bbox"][0]) for s in ln_spans)
            ly0 = min(float(s["bbox"][1]) for s in ln_spans)
            lx1 = max(float(s["bbox"][2]) for s in ln_spans)
            ly1 = max(float(s["bbox"][3]) for s in ln_spans)
            lsnip = re.sub(r"\s+", " ", " ".join(str(s["text"]).strip() for s in ln_spans)).strip()
            if lx1 - lx0 >= 4.0 and ly1 - ly0 >= 4.0:
                text_lines.append({"bbox": (lx0, ly0, lx1, ly1), "text": lsnip[:48]})
            blk_spans.extend(ln_spans)
        if not blk_spans:
            continue
        x0 = min(float(s["bbox"][0]) for s in blk_spans)
        y0 = min(float(s["bbox"][1]) for s in blk_spans)
        x1 = max(float(s["bbox"][2]) for s in blk_spans)
        y1 = max(float(s["bbox"][3]) for s in blk_spans)
        snippet = re.sub(r"\s+", " ", " ".join(str(s["text"]).strip() for s in blk_spans)).strip()
        total_chars += len(snippet)
        if x1 - x0 >= 4.0 and y1 - y0 >= 4.0:
            text_boxes.append({"bbox": (x0, y0, x1, y1), "text": snippet[:48]})
        for s in blk_spans:
            all_runs.append(s)
            sx0, sy0, sx1, sy1 = [float(v) for v in s["bbox"]]
            if sx0 < -4.0 or sy0 < -2.5 or sx1 > pw + 4.0 or sy1 > ph + 2.5:
                clipped_text += 1
                if not (sy1 <= ph * 0.14 or sy0 >= ph * 0.89):
                    clipped_body_text += 1

    page_area = pw * ph
    raw_img_rects = []
    try:
        for info in (pg.get_image_info(xrefs=True) or []):
            bb = info.get("bbox")
            if bb and len(bb) == 4:
                raw_img_rects.append(tuple(float(v) for v in bb))
    except Exception:
        pass
    if not raw_img_rects:
        for blk in blocks:
            if blk.get("type") == 1 and blk.get("bbox") and len(blk["bbox"]) == 4:
                raw_img_rects.append(tuple(float(v) for v in blk["bbox"]))

    fg_images = []
    clipped_images = []
    for ix0, iy0, ix1, iy1 in raw_img_rects:
        iw, ih = ix1 - ix0, iy1 - iy0
        if iw < 18.0 or ih < 18.0:
            continue
        if (iw * ih) >= 0.78 * page_area or (iw >= 0.92 * pw and ih >= 0.85 * ph):
            continue
        if iw >= 0.88 * pw and ih <= 0.20 * ph and (iy1 <= 0.22 * ph or iy0 >= 0.78 * ph):
            continue
        if any(abs(ix0 - e[0]) < 4 and abs(iy0 - e[1]) < 4 and abs(ix1 - e[2]) < 4 and abs(iy1 - e[3]) < 4 for e in fg_images):
            continue
        fg_images.append((ix0, iy0, ix1, iy1))
        if ix0 < -6.0 or iy0 < -6.0 or ix1 > pw + 6.0 or iy1 > ph + 6.0:
            clipped_images.append([round(ix0, 1), round(iy0, 1), round(ix1, 1), round(iy1, 1)])

    def _overlap(a, b):
        ox = min(a[2], b[2]) - max(a[0], b[0])
        oy = min(a[3], b[3]) - max(a[1], b[1])
        if ox <= 0 or oy <= 0:
            return 0.0, 0.0, 0.0
        return ox, oy, ox * oy

    text_overlaps = []
    for i in range(len(text_lines)):
        a = text_lines[i]
        ab = a["bbox"]
        ha = ab[3] - ab[1]
        area_a = max(1.0, (ab[2] - ab[0]) * ha)
        for j in range(i + 1, len(text_lines)):
            b = text_lines[j]
            bb = b["bbox"]
            hb = bb[3] - bb[1]
            ox, oy, inter = _overlap(ab, bb)
            if ox > 8.0 and oy > max(3.5, 0.30 * min(ha, hb)):
                area_b = max(1.0, (bb[2] - bb[0]) * hb)
                ratio = inter / min(area_a, area_b)
                if ratio >= 0.15:
                    text_overlaps.append({
                        "a": a["text"],
                        "b": b["text"],
                        "overlap_ratio": round(ratio, 3),
                    })
                    if len(text_overlaps) >= 6:
                        break
        if len(text_overlaps) >= 6:
            break

    text_image_overlaps = []
    for tb in text_boxes:
        ab = tb["bbox"]
        if ab[3] <= ph * 0.16 or ab[1] >= ph * 0.86:
            continue
        area_t = max(1.0, (ab[2] - ab[0]) * (ab[3] - ab[1]))
        for ib in fg_images:
            if ib[3] <= ph * 0.16 or ib[1] >= ph * 0.86:
                continue
            ox, oy, inter = _overlap(ab, ib)
            if ox > 10.0 and oy > 4.0 and (inter / area_t) >= 0.15:
                text_image_overlaps.append({
                    "text": tb["text"],
                    "image_bbox": [round(v, 1) for v in ib],
                    "overlap_ratio": round(inter / area_t, 3),
                })
                if len(text_image_overlaps) >= 6:
                    break
        if len(text_image_overlaps) >= 6:
            break

    text_area_sum = sum(max(0.0, (b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1])) for b in text_boxes)
    coverage = round(min(1.0, text_area_sum / page_area), 3)
    min_pt = round(min((float(s["size"]) for s in all_runs), default=0.0), 2)
    dense_overflow = bool(
        clipped_body_text > 0
        or (coverage > 0.62 and total_chars > 900)
        or (0 < min_pt < 9.5)
    )

    page["pdf_geometry"] = {
        "available": True,
        "page_pt": [round(pw, 1), round(ph, 1)],
        "text_blocks": len(text_boxes),
        "foreground_images": len(fg_images),
        "text_overlaps": text_overlaps,
        "text_image_overlaps": text_image_overlaps,
        "clipped_text_count": clipped_text,
        "clipped_body_text_count": clipped_body_text,
        "clipped_image_count": len(clipped_images),
        "clipped_images": clipped_images[:4],
        "dense_overflow": dense_overflow,
        "text_coverage_ratio": coverage,
        "min_text_pt": min_pt,
    }

    if text_overlaps:
        advisories.append(f"p{n}: pdf_geometry text-text overlap ({len(text_overlaps)})")
    if text_image_overlaps:
        advisories.append(f"p{n}: pdf_geometry text-image overlap ({len(text_image_overlaps)})")
    if clipped_body_text > 0:
        advisories.append(f"p{n}: pdf_geometry clipped body text spans ({clipped_body_text})")
    if clipped_images:
        advisories.append(f"p{n}: pdf_geometry clipped foreground images ({len(clipped_images)})")
    if dense_overflow:
        advisories.append(f"p{n}: pdf_geometry dense overflow (coverage={coverage}, min_pt={min_pt})")
    return advisories


def summarize_pdf_geometry(pages):
    """Aggregate per-page pdf_geometry blocks into a compact deck-level summary."""
    audited = [p for p in (pages or []) if isinstance(p.get("pdf_geometry"), dict) and p["pdf_geometry"].get("available")]
    if not audited:
        return {"available": False, "pages_audited": 0}
    return {
        "available": True,
        "pages_audited": len(audited),
        "text_overlap_pages": [p["page"] for p in audited if p["pdf_geometry"].get("text_overlaps")],
        "text_image_overlap_pages": [p["page"] for p in audited if p["pdf_geometry"].get("text_image_overlaps")],
        "clipped_text_pages": [p["page"] for p in audited if p["pdf_geometry"].get("clipped_body_text_count", 0) > 0],
        "clipped_image_pages": [p["page"] for p in audited if p["pdf_geometry"].get("clipped_image_count", 0) > 0],
        "dense_overflow_pages": [p["page"] for p in audited if p["pdf_geometry"].get("dense_overflow")],
    }


def audit_font_substitution(pptx_path, pdf_path=None):
    """Advisory, non-blocking audit comparing active-slide & theme declared fonts against exported PDF fonts."""
    import pathlib, posixpath, shutil, subprocess, zipfile
    import xml.etree.ElementTree as ET

    declared = set()
    try:
        with zipfile.ZipFile(str(pptx_path), "r") as zf:
            names = set(zf.namelist())
            scan_parts = {n for n in names if n.startswith("ppt/slides/") and n.endswith(".xml")}
            # Resolve only layouts bound to actual slides via slide rels (avoids unused-layout noise)
            for sname in list(scan_parts):
                rel_p = "ppt/slides/_rels/" + posixpath.basename(sname) + ".rels"
                if rel_p in names:
                    try:
                        rroot = ET.fromstring(zf.read(rel_p))
                        for rel in rroot:
                            tgt = rel.get("Target") or ""
                            if "slideLayouts/" in tgt:
                                resolved = posixpath.normpath(posixpath.join("ppt/slides", tgt))
                                if resolved in names:
                                    scan_parts.add(resolved)
                    except Exception:
                        pass
            for n in names:
                if n.startswith("ppt/theme/") and n.endswith(".xml"):
                    scan_parts.add(n)
            for part in scan_parts:
                try:
                    root = ET.fromstring(zf.read(part))
                except Exception:
                    continue
                is_theme = part.startswith("ppt/theme/")
                for el in root.iter():
                    tag = el.tag.split("}")[-1]
                    if tag in ("latin", "ea", "cs"):
                        tf = (el.get("typeface") or "").strip()
                        if tf and not tf.startswith("+") and (not is_theme or tag == "latin"):
                            declared.add(tf)
    except Exception:
        pass

    pdf_fonts = set()
    if pdf_path and pathlib.Path(pdf_path).is_file():
        pm = _load_pymupdf()
        if pm is not None:
            try:
                with pm.open(str(pdf_path)) as doc:
                    for pg in doc:
                        for f in pg.get_fonts() or []:
                            fname = str(f[3] if len(f) > 3 else "").strip()
                            if "+" in fname:
                                fname = fname.split("+", 1)[1]
                            base = fname.split("-")[0].split(",")[0].strip()
                            if base:
                                pdf_fonts.add(base)
            except Exception:
                pass

    installed = set()
    fc = shutil.which("fc-list")
    if fc:
        try:
            proc = subprocess.run([fc, ":", "family"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8)
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    for fam in line.split(","):
                        if fam.strip():
                            installed.add(fam.strip().lower())
        except Exception:
            pass

    def _nf(s):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s.lower())

    pdf_n = {_nf(x) for x in pdf_fonts}
    inst_n = {_nf(x) for x in installed}
    suspected = []
    if declared and (pdf_n or inst_n):
        for fam in sorted(declared):
            nf = _nf(fam)
            if not nf:
                continue
            in_pdf = any(nf in p or p in nf for p in pdf_n) if pdf_n else False
            in_inst = any(nf == i or nf in i for i in inst_n) if inst_n else False
            if (pdf_n and not in_pdf) or (not pdf_n and inst_n and not in_inst):
                suspected.append(fam)
    advisories = []
    if suspected:
        advisories.append(
            f"font_substitution_check: active PPTX font(s) {suspected[:6]} may substitute during PDF export "
            f"(rendered PDF fonts: {sorted(pdf_fonts)[:6] or ['unavailable']}); verify margins"
        )
    return {
        "active_declared_fonts": sorted(declared),
        "pdf_fonts": sorted(pdf_fonts),
        "suspected_substitutions": suspected,
        "warnings": advisories,
    }

