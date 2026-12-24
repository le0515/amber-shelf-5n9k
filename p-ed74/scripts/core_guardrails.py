#!/usr/bin/env python3
"""Reusable zero-dependency Bohrium Harbor runtime guardrails (Python 3.9+).

Provides:
  - try_import_pymupdf(): silent pymupdf/fitz fallback with stdout redirected to stderr
  - read_json_strict(): rejects duplicate JSON keys, NaN, and Infinity
  - write_json_lf(): deterministic UTF-8 LF JSON writer (forbids NaN/Infinity)
  - json_equal(): type-strict JSON equality (True != 1, False != 0)
  - write_early_checkpoint() / clear_checkpoint_marker(): honest partial checkpoint + .checkpoint_sha guard
  - parse_status_enum() / adapt_result_to_contract() / validate_harness_contract()
  - snap_quote_5level(): 5-level lossless quote grounding with double numeric boundary guard
  - extract_numeric_tokens() / check_literal_numbers_preserved()
  - safe_eval_arithmetic(): AST-whitelisted safe evaluator (bounded power, forbids eval())
"""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import ast
import colorsys
import contextlib
import csv
import hashlib
import json
import math
import operator
import pathlib
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable

CONTRACT_METADATA_KEYS = {
    "required_fields", "required_files",
    "format", "output_file", "notes", "instructions", "description", "comment",
    "examples", "title", "$schema", "$id", "schema_version", "version",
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
    text = path_or_text.read_text(encoding="utf-8-sig") if isinstance(path_or_text, pathlib.Path) else path_or_text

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

    return json.loads(text, object_pairs_hook=no_dups, parse_constant=bad_const, parse_float=finite_float)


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


def write_early_checkpoint(result_path: pathlib.Path, work_dir: pathlib.Path, payload: dict[str, Any]) -> bool:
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
    if isinstance(case_obj.get("output_contract"),list):
        return {k:{} for k in case_obj["output_contract"] if isinstance(k,str)}
    if "case_id" in case_obj and not any(k in case_obj for k in SCHEMA_WRAPPER_KEYS):
        return {}
    cur: Any = case_obj
    for key in SCHEMA_WRAPPER_KEYS:
        if isinstance(cur, dict) and isinstance(cur.get(key), dict):
            cur = cur[key]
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
        "partial": ["partial", "partially_completed", "incomplete", "needs_review"],
        "insufficient_evidence": ["insufficient_evidence", "unable_to_judge", "undeterminable", "unverifiable", "partial", "refused"],
        "input_error": ["input_error", "failed", "error", "blocked", "invalid_input", "partial"],
    }
    for cand in synonyms.get("answered" if desired=="completed" else desired, [desired]):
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
                out[k] = [] if t0 == "array" else ({} if t0 == "object" else ("" if t0 == "string" else None))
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
                    for cl in (out.get("claims") or []):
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
        if t == "string" and isinstance(val, str):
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
    return cur if isinstance(cur, dict) else {}


def _validate_schema_node(val: Any, schema: dict[str, Any], root_schema: dict[str, Any], path: str, errors: list[str]) -> None:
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
    pending_files: tuple[str, ...] = (),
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
            errors.append("result.json still matches unreplaced early partial checkpoint (.checkpoint_sha)")

    if case_path and case_path.is_file():
        case_obj = read_json_strict(case_path)
        if isinstance(case_obj, dict):
            if "case_id" in case_obj:
                if "case_id" not in res_obj or not json_equal(res_obj["case_id"], case_obj["case_id"]):
                    errors.append(f"case_id mismatch: expected {case_obj['case_id']!r}, got {res_obj.get('case_id')!r}")
            contract = extract_contract_schema(case_obj)
            if contract:
                keys = contract.get("required_fields")
                if isinstance(keys, list):
                    for key in keys:
                        if isinstance(key, str) and key not in res_obj:
                            errors.append(f"Missing required result field {key!r}")
                files = contract.get("required_files")
                if isinstance(files, list):
                    root = result_path.parent.resolve()
                    for entry in files:
                        if isinstance(entry, dict) and entry.get("required") is False:
                            continue
                        rel = entry.get("path") if isinstance(entry, dict) else entry
                        if not isinstance(rel, str) or rel in pending_files:
                            continue
                        target = (root / rel).resolve()
                        if (not rel.strip() or target == root or pathlib.Path(rel).is_absolute()
                                or not target.is_relative_to(root)
                                or not ((target.is_file() and target.stat().st_size > 0)
                                        or (target.is_dir() and any(p.is_file() and p.stat().st_size > 0 for p in target.rglob("*"))))):
                            errors.append(f"Missing, empty or invalid requested output {rel!r}")
                if "properties" in contract and isinstance(contract["properties"], dict):
                    if harness_contract:
                        for prop_name in contract["properties"]:
                            if prop_name not in res_obj:
                                errors.append(f"--harness-contract requires all declared fields; missing {prop_name!r}")
                    _validate_schema_node(res_obj, contract, contract, "$", errors)
                else:
                    expected_keys = [k for k in contract if k not in CONTRACT_METADATA_KEYS]
                    if harness_contract:
                        for k in expected_keys:
                            if k not in res_obj:
                                errors.append(f"--harness-contract missing declared contract field {k!r}")
                    allowed_st = parse_status_enum(contract)
                    if allowed_st and "status" in res_obj and res_obj["status"] not in allowed_st:
                        errors.append(f"status {res_obj['status']!r} not in contract enum {allowed_st!r}")

    return {"valid": not errors, "errors": errors, "warnings": warnings}


_NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_.])-?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?(?![A-Za-z0-9_.])")


def extract_numeric_tokens(text: str) -> list[str]:
    """Extract numeric tokens preserving significant figures (stripping thousand commas only)."""
    cleaned = re.sub(r"\\[,;:! ]", " ", text)
    cleaned = re.sub(r"(?<=\d)\s*[\u2013\u2014-]\s*(?=\d)", " ", cleaned)
    return [m.group(0).replace(",", "") for m in _NUM_TOKEN_RE.finditer(cleaned)]


def check_literal_numbers_preserved(source_text: str, rendered_text: str) -> dict[str, Any]:
    """Compare numeric token multisets preserving significant digits (1.50 != 1.5)."""
    from collections import Counter
    src_c = Counter(extract_numeric_tokens(source_text))
    dst_c = Counter(extract_numeric_tokens(rendered_text))
    missing = sorted((src_c - dst_c).elements())
    added = sorted((dst_c - src_c).elements())
    return {"exact": (not missing and not added), "missing": missing, "added": added, "source_count": sum(src_c.values())}


def _normalize_unicode(text: str) -> str:
    rep = {
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u00b5": "\u03bc",
    }
    for k, v in rep.items():
        text = text.replace(k, v)
    text = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip()


def _find_with_numeric_boundary(needle: str, haystack: str) -> int:
    if not needle:
        return -1
    idx = haystack.find(needle)
    while idx != -1:
        before = haystack[idx - 1] if idx > 0 else " "
        after = haystack[idx + len(needle)] if idx + len(needle) < len(haystack) else " "
        bad_left = needle[0].isdigit() and (before.isdigit() or before == ".")
        bad_right = needle[-1].isdigit() and (after.isdigit() or after == ".")
        if not bad_left and not bad_right:
            return idx
        idx = haystack.find(needle, idx + 1)
    return -1


def snap_quote_5level(quote: str, source_text: str) -> dict[str, Any]:
    """5-level lossless quote grounding with double numeric boundary guard."""
    if not quote or not source_text:
        return {"matched": False, "level": None, "snapped_quote": None}

    idx = _find_with_numeric_boundary(quote, source_text)
    if idx != -1:
        return {"matched": True, "level": "L1_exact", "snapped_quote": source_text[idx:idx + len(quote)]}

    q_norm = _normalize_unicode(quote)
    s_norm = _normalize_unicode(source_text)
    if q_norm and _find_with_numeric_boundary(q_norm, s_norm) != -1 and extract_numeric_tokens(q_norm) == extract_numeric_tokens(quote):
        return {"matched": True, "level": "L2_unicode_norm", "snapped_quote": q_norm}

    def jats_compact(s: str) -> str:
        s = _normalize_unicode(s)
        s = re.sub(r"(?<=\d)\s+(?=\d)", "|", s)
        return re.sub(r"\s+", "", s).lower()

    qc = jats_compact(quote)
    sc = jats_compact(source_text)
    if len(qc) >= 3 and _find_with_numeric_boundary(qc, sc) != -1:
        for sent in re.split(r"(?<=[.!?。！？\n])\s*", source_text):
            if sent.strip() and _find_with_numeric_boundary(qc, jats_compact(sent)) != -1:
                return {"matched": True, "level": "L3_jats_spacing", "snapped_quote": sent.strip()}
        return {"matched": True, "level": "L3_jats_spacing", "snapped_quote": q_norm}

    if "..." in quote or "\u2026" in quote:
        segs = [seg.strip() for seg in re.split(r"\.\.\.|\u2026", quote) if len(seg.strip()) >= 8]
        for seg in sorted(segs, key=len, reverse=True):
            sub = snap_quote_5level(seg, source_text)
            if sub["matched"]:
                return {"matched": True, "level": "L4_ellipsis_anchor", "snapped_quote": sub["snapped_quote"]}

    q_nums = extract_numeric_tokens(quote)
    q_words = set(re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{3,}", q_norm.lower()))
    if q_nums and len(q_words) >= 3:
        best_sent, best_ov = None, 0.0
        for sent in re.split(r"(?<=[.!?。！？\n])\s*", source_text):
            if not sent.strip():
                continue
            s_nums = extract_numeric_tokens(sent)
            if all(n in s_nums for n in q_nums):
                s_words = set(re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{3,}", _normalize_unicode(sent).lower()))
                ov = len(q_words & s_words) / max(1, len(q_words))
                if ov >= 0.5 and ov > best_ov:
                    best_sent, best_ov = sent.strip(), ov
        if best_sent:
            return {"matched": True, "level": "L5_numeric_sentence", "snapped_quote": best_sent}

    return {"matched": False, "level": None, "snapped_quote": None}


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def safe_eval_arithmetic(expr: str) -> float:
    """Safely evaluate basic arithmetic via AST whitelist (explicitly forbids ast.Pow DoS)."""
    tree = ast.parse(expr.strip(), mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            return _BIN_OPS[type(node.op)](_eval(node.left), _eval(node.right))
        raise ValueError(f"Disallowed AST node in arithmetic expression: {type(node).__name__}")

    val = _eval(tree)
    if not math.isfinite(val):
        raise ValueError("Arithmetic result is non-finite")
    return val


# ===========================================================================
# Merged G01 Series Style Helpers (v10.1.0): 148 CSS names, alpha compositing,
# role-separated palette, canonical-safe terms, nested-<g> geometry audit
# ===========================================================================

EXTRA_CSS_NAMED_COLORS = {
    "aliceblue": "#f0f8ff", "antiquewhite": "#faebd7", "aquamarine": "#7fffd4", "azure": "#f0ffff",
    "bisque": "#ffe4c4", "blanchedalmond": "#ffebcd", "blueviolet": "#8a2be2", "burlywood": "#deb887",
    "chartreuse": "#7fff00", "cornsilk": "#fff8dc", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b",
    "darkkhaki": "#bdb76b", "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f", "darkorchid": "#9932cc",
    "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f", "darkslateblue": "#483d8b", "darkslategrey": "#2f4f4f",
    "darkturquoise": "#00ced1", "darkviolet": "#9400d3", "deeppink": "#ff1493", "dimgrey": "#696969",
    "floralwhite": "#fffaf0", "ghostwhite": "#f8f8ff", "greenyellow": "#adff2f", "honeydew": "#f0fff0",
    "hotpink": "#ff69b4", "indianred": "#cd5c5c", "lavenderblush": "#fff0f5", "lawngreen": "#7cfc00",
    "lemonchiffon": "#fffacd", "lightblue": "#add8e6", "lightcoral": "#f08080", "lightcyan": "#e0ffff",
    "lightgoldenrodyellow": "#fafad2", "lightgreen": "#90ee90", "lightpink": "#ffb6c1", "lightsalmon": "#ffa07a",
    "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa", "lightslategrey": "#778899", "lightsteelblue": "#b0c4de",
    "lightyellow": "#ffffe0", "lime": "#00ff00", "linen": "#faf0e6", "mediumaquamarine": "#66cdaa",
    "mediumblue": "#0000cd", "mediumorchid": "#ba55d3", "mediumpurple": "#9370db", "mediumslateblue": "#7b68ee",
    "mediumspringgreen": "#00fa9a", "mediumturquoise": "#48d1cc", "mediumvioletred": "#c71585", "mintcream": "#f5fffa",
    "mistyrose": "#ffe4e1", "moccasin": "#ffe4b5", "navajowhite": "#ffdead", "oldlace": "#fdf5e6",
    "olivedrab": "#6b8e23", "orangered": "#ff4500", "orchid": "#da70d6", "palegoldenrod": "#eee8aa",
    "palegreen": "#98fb98", "paleturquoise": "#afeeee", "palevioletred": "#db7093", "papayawhip": "#ffefd5",
    "peachpuff": "#ffdab9", "plum": "#dda0dd", "powderblue": "#b0e0e6", "rebeccapurple": "#663399",
    "rosybrown": "#bc8f8f", "saddlebrown": "#8b4513", "salmon": "#fa8072", "sandybrown": "#f4a460",
    "seashell": "#fff5ee", "slateblue": "#6a5acd", "snow": "#fffafa", "springgreen": "#00ff7f",
    "thistle": "#d8bfd8", "turquoise": "#40e0d0", "wheat": "#f5deb3",
}


def composite_rgba(
    r: int, g: int, b: int, alpha: float = 1.0, bg: tuple[int, int, int] = (255, 255, 255)
) -> str:
    """Exact multiplicative alpha compositing of (r, g, b, alpha) over background -> #rrggbb."""
    a = max(0.0, min(1.0, float(alpha)))
    cr = int(round(r * a + bg[0] * (1.0 - a)))
    cg = int(round(g * a + bg[1] * (1.0 - a)))
    cb = int(round(b * a + bg[2] * (1.0 - a)))
    return f"#{max(0, min(255, cr)):02x}{max(0, min(255, cg)):02x}{max(0, min(255, cb)):02x}"


def hex_to_rgb(hx: str) -> tuple[int, int, int] | None:
    if not isinstance(hx, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", hx.strip()):
        return None
    s = hx.strip()
    return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)


def color_luma_sat(hx: str) -> tuple[float, float]:
    """Return (luma 0..255, HSV saturation 0..1)."""
    rgb = hex_to_rgb(hx)
    if not rgb:
        return 128.0, 0.0
    r, g, b = rgb
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    _, sat, _ = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    return luma, sat


def nearest_hex_perceptual(src_hex: str, pool: list[str]) -> str:
    """Weighted redmean RGB distance for better hue preservation than naive Euclidean RGB."""
    s_rgb = hex_to_rgb(src_hex)
    if not s_rgb or not pool:
        return src_hex
    best = pool[0]
    best_d = float("inf")
    r1, g1, b1 = s_rgb
    for cand in pool:
        c_rgb = hex_to_rgb(cand)
        if not c_rgb:
            continue
        r2, g2, b2 = c_rgb
        rmean = 0.5 * (r1 + r2)
        dr, dg, db = r1 - r2, g1 - g2, b1 - b2
        d = (2.0 + rmean / 256.0) * dr * dr + 4.0 * dg * dg + (2.0 + (255.0 - rmean) / 256.0) * db * db
        if d < best_d:
            best_d = d
            best = cand
    return best


def build_role_palette(
    style: dict[str, Any],
    raw_pal_hexes: set[str],
    norm_color_fn: Callable[[str], str],
    style_val_fn: Callable[..., Any],
) -> dict[str, Any]:
    """Partition locked palette into strict semantic roles so chromatic/text/bg/marker never collapse."""
    bg_hex = norm_color_fn(str(style_val_fn(style, "background", default="") or ""))
    if not hex_to_rgb(bg_hex):
        bg_hex = "#ffffff"
    text_hex = norm_color_fn(str(style_val_fn(style, "text_color", "text_primary", "ink", default="") or ""))
    conn_hex = norm_color_fn(str(style_val_fn(style, "connector_color", "arrow_color", "border_color", "stroke_color", default="") or ""))
    surface_hex = norm_color_fn(str(style_val_fn(style, "card_fill", "surface", "node_fill", "panel_bg", default="") or ""))

    valid_hexes = sorted(c for c in raw_pal_hexes if hex_to_rgb(c))
    neutrals_in_pal: list[str] = []
    chromatics: list[str] = []
    for hx in valid_hexes:
        if hx == bg_hex:
            continue
        luma, sat = color_luma_sat(hx)
        if sat < 0.14 or luma < 28 or luma > 242:
            neutrals_in_pal.append(hx)
        else:
            chromatics.append(hx)

    if not hex_to_rgb(text_hex):
        text_hex = norm_color_fn(str(style_val_fn(style, "text", default="") or ""))
    if not hex_to_rgb(text_hex):
        dark_neuts = [c for c in neutrals_in_pal if color_luma_sat(c)[0] <= 95]
        text_hex = min(dark_neuts, key=lambda c: color_luma_sat(c)[0]) if dark_neuts else "#1f2937"
    if not hex_to_rgb(conn_hex):
        conn_hex = norm_color_fn(str(style_val_fn(style, "outline", "accent", default="") or ""))
    if not hex_to_rgb(conn_hex):
        mid_neuts = [c for c in neutrals_in_pal if 35 <= color_luma_sat(c)[0] <= 155 and c != text_hex]
        conn_hex = mid_neuts[0] if mid_neuts else (text_hex if color_luma_sat(text_hex)[0] >= 35 else "#4b5563")
    if not hex_to_rgb(surface_hex):
        light_neuts = [c for c in neutrals_in_pal if 210 <= color_luma_sat(c)[0] <= 250 and c != bg_hex]
        surface_hex = light_neuts[0] if light_neuts else "#f8fafc"

    chromatic_pool = [c for c in chromatics if c not in (bg_hex, text_hex)]
    if not chromatic_pool:
        chromatic_pool = [c for c in valid_hexes if c not in (bg_hex, text_hex)]

    return {
        "background": bg_hex,
        "text_ink": text_hex,
        "connector_ink": conn_hex,
        "card_surface": surface_hex,
        "chromatic_pool": chromatic_pool,
        "allowed_all": set(valid_hexes) | {bg_hex, text_hex, conn_hex, surface_hex, "#ffffff", "#000000"},
    }


def extract_term_map_extended(rows: list[dict[str, str]]) -> dict[str, str]:
    """Handle standard (source,target), reversed (canonical,aliases), and ;/| multi-aliases."""
    out: dict[str, str] = {}
    if not rows:
        return out
    headers = [h for h in rows[0].keys() if h and h.strip()]
    src_keys = {"old", "source", "variant", "variants", "alias", "aliases", "synonym", "synonyms", "from", "before", "raw", "nonstandard", "original", "term", "wrong"}
    tgt_keys = {"new", "target", "canonical", "to", "after", "standard", "preferred", "replacement", "correct", "unified", "normalized"}

    sk = next((h for h in headers if h.strip().lower() in src_keys), None)
    tk = next((h for h in headers if h.strip().lower() in tgt_keys and h != sk), None)
    if not sk and tk:
        sk = next((h for h in headers if h != tk), None)
    elif not tk and sk:
        tk = next((h for h in headers if h != sk), None)
    elif not sk and not tk and len(headers) >= 2:
        sk, tk = headers[0], headers[1]
    if not (sk and tk):
        return out

    for r in rows:
        raw_src = str(r.get(sk) or "").strip()
        dst = str(r.get(tk) or "").strip()
        if not raw_src or not dst:
            continue
        parts = [p.strip() for p in re.split(r"[;|]", raw_src) if p.strip()] if (";" in raw_src or "|" in raw_src) else [raw_src]
        for a in parts:
            if a and a != dst:
                out[a] = dst
    return out


def load_terms_from_input_dir(input_dir: pathlib.Path) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Auto-discover terms.csv / glossary.csv / terms.json in input_dir."""
    rows: list[dict[str, str]] = []
    tmap: dict[str, str] = {}
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        nl = p.name.lower()
        if not any(tok in nl for tok in ("term", "gloss")):
            continue
        if p.suffix.lower() in (".csv", ".tsv"):
            try:
                delim = "\t" if p.suffix.lower() == ".tsv" else ","
                with p.open("r", encoding="utf-8-sig", newline="") as fh:
                    cur = list(csv.DictReader(fh, delimiter=delim))
                rows.extend(cur)
                tmap.update(extract_term_map_extended(cur))
            except Exception:
                pass
        elif p.suffix.lower() == ".json":
            try:
                d = json.loads(p.read_text(encoding="utf-8-sig"))
                if isinstance(d, dict):
                    for k, v in d.items():
                        if isinstance(v, str) and k.strip() and v.strip() and k.strip() != v.strip():
                            tmap[k.strip()] = v.strip()
                        elif isinstance(v, list):
                            for item in v:
                                if isinstance(item, dict):
                                    tmap.update(extract_term_map_extended([item]))
                elif isinstance(d, list):
                    tmap.update(extract_term_map_extended([x for x in d if isinstance(x, dict)]))
            except Exception:
                pass
    return rows, tmap


def apply_terms_canonical_safe(
    text: str | None,
    terms: dict[str, str],
    changes: list[tuple[str, str]] | None = None,
) -> str | None:
    """Single-pass canonical-protecting replacement: never double-replaces 'Feed' inside 'Feed solution'."""
    if not text or not terms:
        return text
    active = {k: v for k, v in terms.items() if k and v and k != v}
    if not active:
        return text
    protected_canonicals = {
        v for v in active.values()
        if any(k in v for k in active)
    }
    all_tokens = sorted(set(active.keys()) | protected_canonicals, key=len, reverse=True)
    pat = "|".join(
        (r"(?<![A-Za-z0-9_])" if tok[0].isascii() and tok[0].isalnum() else "")
        + re.escape(tok)
        + (r"(?![A-Za-z0-9_])" if tok[-1].isascii() and tok[-1].isalnum() else "")
        for tok in all_tokens
    )

    def _repl(m: re.Match[str]) -> str:
        hit = m.group(0)
        if hit in protected_canonicals and hit not in active:
            return hit
        dst = active.get(hit, hit)
        if changes is not None and hit != dst:
            changes.append((hit, dst))
        return dst

    return re.sub(pat, _repl, text)


def find_remaining_source_terms(raw_txt: str, term_map: dict[str, str]) -> list[str]:
    """Check for truly unreplaced source terms via single-pass canonical-safe re-run (zero prefix false positives)."""
    active = {k: v for k, v in (term_map or {}).items() if k and v and k != v}
    if not active or not raw_txt:
        return []
    changes: list[tuple[str, str]] = []
    rewritten = apply_terms_canonical_safe(raw_txt, active, changes=changes)
    if rewritten == raw_txt or not changes:
        return []
    return sorted({src for src, _ in changes})


def is_literal_secret_line(line: str) -> bool:
    """Return True ONLY for raw hardcoded secrets; preserve api_key_env and ${ENV_VAR} lines."""
    s = line.strip()
    if not s or s.startswith("#"):
        return False
    m = re.match(r"^([A-Za-z0-9_.-]+)\s*[:=]\s*(.+)$", s)
    if not m:
        return False
    k, val = m.group(1).strip().lower(), m.group(2).strip().strip("\"'")
    if k.endswith(("_env", "_var", "_name")):
        return False
    if not any(tok in k for tok in ("api_key", "apikey", "token", "secret", "password", "passwd")):
        return False
    if not val or val.startswith(("$", "${", "<", "YOUR_", "REPLACE_")) or re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", val):
        return False
    return len(val) >= 8


def _parse_affine(tf_str: str | None) -> tuple[float, float, float, float, float, float]:
    """Parse SVG transform attribute (translate/scale/matrix chain) into 2D affine (a,b,c,d,e,f)."""
    a, b, c, d, e, f = 1.0, 0.0, 0.0, 1.0, 0.0, 0.0
    if not tf_str:
        return a, b, c, d, e, f

    def _mul(m2: tuple[float, float, float, float, float, float]) -> None:
        nonlocal a, b, c, d, e, f
        a2, b2, c2, d2, e2, f2 = m2
        a, b, c, d, e, f = (
            a * a2 + c * b2,
            b * a2 + d * b2,
            a * c2 + c * d2,
            b * c2 + d * d2,
            a * e2 + c * f2 + e,
            b * e2 + d * f2 + f,
        )

    for m in re.finditer(r"(translate|scale|matrix)\s*\(([^)]+)\)", tf_str, re.I):
        kind = m.group(1).lower()
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", m.group(2))]
        if kind == "translate" and nums:
            _mul((1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) > 1 else 0.0))
        elif kind == "scale" and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            _mul((sx, 0.0, 0.0, sy, 0.0, 0.0))
        elif kind == "matrix" and len(nums) == 6:
            _mul((nums[0], nums[1], nums[2], nums[3], nums[4], nums[5]))
    return a, b, c, d, e, f


def _compose_affine(
    m1: tuple[float, float, float, float, float, float],
    m2: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_affine(m: tuple[float, float, float, float, float, float], x: float, y: float) -> tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def programmatic_svg_visual_audit(
    svg_paths: list[tuple[str, pathlib.Path]],
    parse_num_fn: Callable[[Any, float], float],
    norm_color_fn: Callable[[str], str],
) -> dict[str, Any]:
    """Deterministic visual/geometry audit with nested <g transform> affine propagation."""
    issues: list[str] = []
    per_panel: dict[str, Any] = {}
    all_fonts: set[str] = set()
    all_stroke_widths: set[str] = set()
    all_viewboxes: dict[str, str] = {}

    for rel, path in svg_paths:
        if not path.is_file():
            continue
        try:
            root = ET.fromstring(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            issues.append(f"{rel}: svg_parse_error ({exc})")
            continue
        vb_raw = (root.get("viewBox") or "").replace(",", " ").split()
        vb_x, vb_y, vb_w, vb_h = (
            (float(vb_raw[0]), float(vb_raw[1]), float(vb_raw[2]), float(vb_raw[3]))
            if len(vb_raw) == 4
            else (0.0, 0.0, parse_num_fn(root.get("width"), 0.0), parse_num_fn(root.get("height"), 0.0))
        )
        all_viewboxes[rel] = root.get("viewBox") or f"0 0 {vb_w:g} {vb_h:g}"

        fill_eq_stroke = 0
        clipped_texts = 0
        use_text_overlaps = 0
        panel_fonts: set[str] = set()
        panel_fs: set[str] = set()
        panel_sw: set[str] = set()
        world_uses: list[tuple[float, float, float, float]] = []
        world_texts: list[tuple[float, float, float, float]] = []

        def _walk(el: ET.Element, ctm: tuple[float, float, float, float, float, float], in_sym: bool) -> None:
            nonlocal fill_eq_stroke, clipped_texts
            tag = el.tag.split("}")[-1]
            sym_here = in_sym or tag in ("symbol", "defs")
            cur_ctm = _compose_affine(ctm, _parse_affine(el.get("transform")))
            if not sym_here:
                if tag in ("rect", "circle", "ellipse", "polygon", "path"):
                    fl = norm_color_fn(el.get("fill") or "")
                    st = norm_color_fn(el.get("stroke") or "")
                    sw = parse_num_fn(el.get("stroke-width"), 0.0)
                    if fl.startswith("#") and st.startswith("#") and fl == st and sw > 0:
                        fill_eq_stroke += 1
                    if el.get("stroke-width"):
                        panel_sw.add(str(el.get("stroke-width")).strip())
                        all_stroke_widths.add(str(el.get("stroke-width")).strip())
                elif tag == "use":
                    ux = parse_num_fn(el.get("x"), 0.0)
                    uy = parse_num_fn(el.get("y"), 0.0)
                    uw = parse_num_fn(el.get("width"), 0.0)
                    uh = parse_num_fn(el.get("height"), 0.0)
                    if uw > 0 and uh > 0:
                        x1, y1 = _apply_affine(cur_ctm, ux, uy)
                        x2, y2 = _apply_affine(cur_ctm, ux + uw, uy + uh)
                        world_uses.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
                elif tag == "text":
                    if el.get("font-family"):
                        panel_fonts.add(str(el.get("font-family")).strip())
                        all_fonts.add(str(el.get("font-family")).strip())
                    if el.get("font-size"):
                        panel_fs.add(str(el.get("font-size")).strip())
                    if el.get("x") is not None and el.get("y") is not None:
                        tx0 = parse_num_fn(el.get("x"), 0.0)
                        ty0 = parse_num_fn(el.get("y"), 0.0)
                        tx, ty = _apply_affine(cur_ctm, tx0, ty0)
                        fs_t = parse_num_fn(el.get("font-size"), 14.0) * abs(cur_ctm[3] or 1.0)
                        txt_s = "".join(el.itertext()).strip()
                        est_w = max(8.0, len(txt_s) * fs_t * 0.55)
                        anchor = (el.get("text-anchor") or "start").lower()
                        tx1 = tx - est_w / 2.0 if anchor == "middle" else (tx - est_w if anchor == "end" else tx)
                        world_texts.append((tx1, ty - fs_t * 0.78, tx1 + est_w, ty + fs_t * 0.15))
                        if vb_w > 0 and vb_h > 0:
                            if tx < vb_x - 8 or tx > vb_x + vb_w + 8 or ty < vb_y - 4 or ty > vb_y + vb_h + 8:
                                clipped_texts += 1
            for ch in el:
                _walk(ch, cur_ctm, sym_here)

        _walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), False)

        for ux1, uy1, ux2, uy2 in world_uses:
            for tx1, ty1, tx2, ty2 in world_texts:
                ox = min(ux2, tx2) - max(ux1, tx1)
                oy = min(uy2, ty2) - max(uy1, ty1)
                if ox > 4.0 and oy > 4.0:
                    use_text_overlaps += 1

        text_text_overlaps = 0
        for i in range(len(world_texts)):
            ax1, ay1, ax2, ay2 = world_texts[i]
            for j in range(i + 1, len(world_texts)):
                bx1, by1, bx2, by2 = world_texts[j]
                if min(ax2, bx2) - max(ax1, bx1) > 2.0 and min(ay2, by2) - max(ay1, by1) > 2.0:
                    text_text_overlaps += 1

        if fill_eq_stroke:
            issues.append(f"{rel}: {fill_eq_stroke} element(s) have fill==stroke")
        if clipped_texts:
            issues.append(f"{rel}: {clipped_texts} text node(s) outside viewBox")
        if use_text_overlaps:
            issues.append(f"{rel}: {use_text_overlaps} icon-vs-text overlap(s)")
        if text_text_overlaps:
            issues.append(f"{rel}: {text_text_overlaps} text-vs-text overlap(s)")

        per_panel[rel] = {
            "fonts": sorted(panel_fonts),
            "font_sizes": sorted(panel_fs),
            "stroke_widths": sorted(panel_sw),
            "fill_eq_stroke": fill_eq_stroke,
            "clipped_texts": clipped_texts,
            "use_text_overlaps": use_text_overlaps,
            "text_text_overlaps": text_text_overlaps,
        }

    return {
        "passed": len(issues) == 0,
        "issues": issues,
        "series_fonts": sorted(all_fonts),
        "series_stroke_widths": sorted(all_stroke_widths),
        "viewBoxes": all_viewboxes,
        "panels": per_panel,
    }
