#!/usr/bin/env python3
"""Publication-Grade Research Data Visualization & Provenance Audit Engine (v5.0.0).

Zero-dependency Python 3.9+ stdlib core (native CSV/TSV/JSON + SQLite3 reader + pure-SVG fallback)
plus optional Matplotlib publication rendering (editable SVG `svg.fonttype='none'`, PDF `fonttype=42`,
300-DPI PNG, Okabe-Ito colorblind-safe palette & distinct markers):
  1. `init`: Profiles 100pct of `/input/` CSV/TSV/JSON tables and SQLite `.db`/`.sqlite` databases
     (exact row counts, column types, missing/duplicate counts, numeric min/mean/median/sd/max,
     categorical levels); dumps 32 KB `corpus-digest.md`, `data-profile.json`, `inputs-inventory.csv`,
     prefilled `viz-spec.starter.json`, and an honest `partial` checkpoint.
  2. `build`: Enforces deterministic scientific-visualization guardrails:
     (1) Data-schema & exact row-count reconciliation against actual `/input/` CSV or SQLite tables,
     (2) Explicit cleaning & anomaly policy (`cleaning_rules[]`),
     (3) Valid chart-type selection (`scatter`, `box`, `violin`, `bar_with_error`, `point_summary`,
         `line`, `histogram`, `heatmap_corr`) with rationale and rejected-alternative justification,
     (4) Honest axis & baseline discipline (`truncated_baseline=False` on bars; explicit SD/SE/t-CI95
         error bars with graceful `n=1` and zero-dispersion safety + exact error-bar endpoint ledger),
     (5) Measured glyph-extent title/subtitle/legend/axis/tick layout with zero-clipping guard and
         post-render boundary/margin/collision audit (`layout_audit`),
     (6) Multi-variable correlation matrix pairwise valid `n` ledger distinguishing `insufficient_n`
         (`n < 3`) from `constant_variable` (`r = null`),
     (7) Real editable `.svg` + 300-DPI `.png` + `.pdf` + `figure_composite.png` + CVD audit export,
     (8) Reproducible `plot_repro.py`, `figure_data_summary.csv`, `viz-summary-stats.csv`,
         `verify_data_viz.py`, `data-provenance-audit.json`, `result.json`, and `validation.json`.
"""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import csv
import datetime
import html
import io
import json
import math
import pathlib
import re
import shutil
import sqlite3
import statistics
import textwrap
import unicodedata
import xml.etree.ElementTree as ET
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
    try_import_optional,
    validate_harness_contract,
    write_early_checkpoint,
    write_json_lf,
    write_text_lf,
)

ENGINE_VERSION = "5.0.0"

_T_CRIT_95 = {
    1: 12.706205, 2: 4.302653, 3: 3.182446, 4: 2.776445, 5: 2.570582,
    6: 2.446912, 7: 2.364624, 8: 2.306004, 9: 2.262157, 10: 2.228139,
    11: 2.200985, 12: 2.178813, 13: 2.160369, 14: 2.144787, 15: 2.131450,
    16: 2.119905, 17: 2.109816, 18: 2.100922, 19: 2.093024, 20: 2.085963,
    21: 2.079614, 22: 2.073873, 23: 2.068658, 24: 2.063899, 25: 2.059539,
    26: 2.055529, 27: 2.051831, 28: 2.048407, 29: 2.045230, 30: 2.042272,
}

def _t_crit_95(df: int) -> float:
    try:
        from scipy.stats import t as _st_t
        return float(_st_t.ppf(0.975, df))
    except Exception:
        if df in _T_CRIT_95:
            return _T_CRIT_95[df]
        # Cornish-Fisher approximation accurate to <1e-4 for df > 30
        z = 1.959963984540054
        return z + (z**3 + z) / (4.0 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96.0 * df * df)

SKIP_META = {"case.json", "sample-case.json", "task.md", "readme.md"}
TEXT_EXTS = {".md", ".txt", ".json", ".jsonl", ".yaml", ".yml"}
TABLE_EXTS = {".csv", ".tsv"}
DB_EXTS = {".db", ".sqlite", ".sqlite3"}

OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000", "#F0E442"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
HATCHES = ["", "//", "..", "xx", "\\\\", "++", "--", "oo"]

VALID_CHART_TYPES = {"scatter", "box", "violin", "bar_with_error", "point_summary", "line", "histogram", "heatmap_corr", "passthrough"}
VALID_ERROR_DEFS = {"sd", "se", "ci95", "iqr", "none"}

_ID_NAME_RE = re.compile(r"^(?:id|row_?id|sample_?id|record_?id|obs_?id|subject_?id|item_?id|index|idx|seq|pk)$", re.I)
_TIME_X_RE = re.compile(r"(?:age|time|day|hour|min|sec|week|month|year|step|dose|conc|temp|cycle|epoch|period|visit)", re.I)
_DEUT_MAT = (0.625, 0.375, 0.0, 0.0, 0.70, 0.30, 0.0, 0.0, 0.0, 0.30, 0.70, 0.0)
_PROT_MAT = (0.56667, 0.43333, 0.0, 0.0, 0.55833, 0.44167, 0.0, 0.0, 0.0, 0.24167, 0.75833, 0.0)
_DATE_FMTS = ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m", "%Y/%m")


def _norm_sf_two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def _chi2_sf_approx(x: float, df: int) -> float:
    if x <= 0 or df <= 0:
        return 1.0
    try:
        from scipy.stats import chi2 as _sc_chi2
        return float(_sc_chi2.sf(x, df))
    except Exception:
        # Wilson-Hilferty approximation
        k = float(df)
        z = ((x / k) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * k))) / math.sqrt(2.0 / (9.0 * k))
        return 0.5 * math.erfc(z / math.sqrt(2.0))


def _t_sf_two_sided_approx(t_val: float, df: float) -> float:
    if df <= 0 or not math.isfinite(t_val):
        return 1.0
    try:
        from scipy.stats import t as _sc_t
        return float(2.0 * _sc_t.sf(abs(t_val), df))
    except Exception:
        # Hill/Abramowitz normal approximation for t when SciPy absent
        a = abs(t_val) * (1.0 - 1.0 / (4.0 * max(1.0, df))) / math.sqrt(1.0 + (t_val * t_val) / (2.0 * max(1.0, df)))
        return _norm_sf_two_sided(a)


def _avg_ranks(vals: list[float]) -> tuple[list[float], float]:
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    tie_sum = 0.0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg_r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_r
        cnt = j - i + 1
        if cnt > 1:
            tie_sum += cnt * (cnt * cnt - 1)
        i = j + 1
    return ranks, tie_sum


def _spearman_r(xs: list[float], ys: list[float]) -> float:
    if len(xs) < 3:
        return 0.0
    rx, _ = _avg_ranks(xs)
    ry, _ = _avg_ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sx = sum((a - mx) ** 2 for a in rx)
    sy = sum((b - my) ** 2 for b in ry)
    if sx <= 0 or sy <= 0:
        return 0.0
    return max(-1.0, min(1.0, sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / math.sqrt(sx * sy)))


def _compute_group_omnibus_and_posthoc(labels: list[str], by_g: dict[str, list[float]]) -> dict[str, Any]:
    valid = [k for k in labels if len(by_g.get(k, [])) >= 2]
    if len(valid) < 2:
        return {}
    all_v = [v for k in valid for v in by_g[k]]
    N = len(all_v)
    if N < 4 or min(all_v) == max(all_v):
        return {}
    ranks, tie_sum = _avg_ranks(all_v)
    idx, h_sum = 0, 0.0
    for k in valid:
        nk = len(by_g[k])
        rk = sum(ranks[idx: idx + nk])
        h_sum += (rk * rk) / nk
        idx += nk
    h_raw = (12.0 / (N * (N + 1.0))) * h_sum - 3.0 * (N + 1.0)
    dt = 1.0 - tie_sum / (N ** 3 - N) if N > 1 else 1.0
    h_stat = h_raw / dt if dt > 0 else h_raw
    p_kw = _chi2_sf_approx(h_stat, len(valid) - 1)
    pairs: list[dict[str, Any]] = []
    if len(valid) <= 6:
        for i in range(len(valid)):
            for j in range(i + 1, len(valid)):
                ga, gb = valid[i], valid[j]
                xa, xb = by_g[ga], by_g[gb]
                va, vb = statistics.variance(xa), statistics.variance(xb)
                se = math.sqrt(va / len(xa) + vb / len(xb))
                md = statistics.fmean(xa) - statistics.fmean(xb)
                if se > 0:
                    df_n = (va / len(xa) + vb / len(xb)) ** 2
                    df_d = ((va / len(xa)) ** 2) / (len(xa) - 1) + ((vb / len(xb)) ** 2) / (len(xb) - 1)
                    pw = _t_sf_two_sided_approx(md / se, df_n / df_d if df_d > 0 else float(len(xa) + len(xb) - 2))
                else:
                    pw = 1.0 if md == 0 else 0.0
                pairs.append({"i": labels.index(ga), "j": labels.index(gb), "pair": f"{ga} vs {gb}", "mean_diff": round(md, 4), "p_welch": pw})
        order = sorted(range(len(pairs)), key=lambda z: pairs[z]["p_welch"])
        rmax = 0.0
        for rk_i, idx_i in enumerate(order):
            rmax = max(rmax, min(1.0, pairs[idx_i]["p_welch"] * (len(pairs) - rk_i)))
            pairs[idx_i]["p_holm"] = rmax
    return {"omnibus_test": "kruskal_wallis", "h_stat": round(h_stat, 4), "df": len(valid) - 1, "p_value": p_kw, "pairwise_holm": pairs}


def _p_stars(p: float) -> str:
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    h = hx.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _bt709_lum(rgb: tuple[int, int, int]) -> float:
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0


def _srgb_lin(c: float) -> float:
    c = max(0.0, min(1.0, float(c)))
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _best_cell_text_color(rgba: tuple[float, ...]) -> str:
    lum = 0.2126 * _srgb_lin(rgba[0]) + 0.7152 * _srgb_lin(rgba[1]) + 0.0722 * _srgb_lin(rgba[2])
    ink = 0.2126 * _srgb_lin(15 / 255.0) + 0.7152 * _srgb_lin(23 / 255.0) + 0.0722 * _srgb_lin(42 / 255.0)
    return "#FFFFFF" if (1.05 / (lum + 0.05)) >= ((lum + 0.05) / (ink + 0.05)) else "#0F172A"


def _sim_cvd_rgb(rgb: tuple[int, int, int], mat: tuple[float, ...]) -> tuple[int, int, int]:
    r, g, b = rgb
    return (
        max(0, min(255, int(round(mat[0] * r + mat[1] * g + mat[2] * b)))),
        max(0, min(255, int(round(mat[4] * r + mat[5] * g + mat[6] * b)))),
        max(0, min(255, int(round(mat[8] * r + mat[9] * g + mat[10] * b)))),
    )


def _load_pil_font(size: int, bold: bool = True) -> Any:
    try:
        from PIL import ImageFont  # type: ignore
    except Exception:
        return None
    try:
        from matplotlib import font_manager  # type: ignore
        fp = font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans", weight="bold" if bold else "normal"), fallback_to_default=True)
        if fp and pathlib.Path(fp).is_file():
            return ImageFont.truetype(fp, size=size)
    except Exception:
        pass
    try:
        return ImageFont.load_default()
    except Exception:
        return None


def _parse_date_ord(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if len(s) < 6 or not re.match(r"^\d{4}[-/]\d{1,2}", s):
        return None
    s_clean = s.rstrip("Z")
    try:
        return datetime.datetime.fromisoformat(s_clean).timestamp()
    except Exception:
        pass
    for fmt in _DATE_FMTS:
        try:
            return datetime.datetime.strptime(s_clean, fmt).timestamp()
        except Exception:
            continue
    return None


def _smart_sort_labels(keys: list[str]) -> list[str]:
    if not keys:
        return []
    nums = [_to_float(k) for k in keys]
    if all(v is not None for v in nums):
        return [k for _, k in sorted(zip(nums, keys), key=lambda pr: (pr[0], pr[1]))]
    dts = [_parse_date_ord(k) for k in keys]
    if all(v is not None for v in dts):
        return [k for _, k in sorted(zip(dts, keys), key=lambda pr: (pr[0], pr[1]))]
    return sorted(keys, key=lambda s: [(0, float(p)) if _to_float(p) is not None else (1, p.casefold()) for p in re.split(r"(\d+(?:\.\d+)?)", s) if p])


def _resolve_group_order(chart: dict[str, Any], observed: list[str]) -> list[str]:
    go = chart.get("group_order")
    if go is None:
        return _smart_sort_labels(observed)
    if not isinstance(go, list) or any(isinstance(k, (bool, dict, list)) or k is None for k in go):
        raise ValueError("group_order must be a list of group names")
    go_s = [str(k).strip() for k in go]
    obs_set = set(observed)
    # Match exact strings first, then canonical numeric form (e.g. "1" <-> "1.0" from SQLite REAL)
    num_map: dict[float, list[str]] = {}
    for o in observed:
        fv = _to_float(o)
        if fv is not None:
            num_map.setdefault(fv, []).append(o)
    mapped: list[str] = []
    for k in go_s:
        if k in obs_set:
            mapped.append(k)
        else:
            fv = _to_float(k)
            if fv is not None and len(num_map.get(fv, [])) == 1:
                mapped.append(num_map[fv][0])
            else:
                mapped.append(k)
    if len(mapped) != len(set(mapped)) or set(mapped) != obs_set:
        raise ValueError("group_order must list each observed group exactly once: " + repr(_smart_sort_labels(observed)))
    return mapped


def _sanitize_json_finite(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json_finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json_finite(v) for v in obj]
    return obj


def _pick_clear_corner(xs: list[float], ys: list[float], x_lim: tuple[float, float], y_lim: tuple[float, float], prefer: tuple[str, ...], exclude: str = "") -> str:
    xr, yr = max(1e-9, x_lim[1] - x_lim[0]), max(1e-9, y_lim[1] - y_lim[0])
    boxes = {"upper left": (0.0, 0.42, 0.68, 1.0), "upper right": (0.58, 1.0, 0.68, 1.0), "lower left": (0.0, 0.42, 0.0, 0.32), "lower right": (0.58, 1.0, 0.0, 0.32)}
    best, best_sc = prefer[0], (10**9, 99)
    for rk, loc in enumerate(prefer):
        if loc == exclude:
            continue
        x0, x1, y0, y1 = boxes[loc]
        cnt = sum(1 for xv, yv in zip(xs, ys) if math.isfinite(xv) and math.isfinite(yv) and x0 <= (xv - x_lim[0]) / xr <= x1 and y0 <= (yv - y_lim[0]) / yr <= y1)
        if (cnt, rk) < best_sc:
            best, best_sc = loc, (cnt, rk)
    return best


def _draw_sig_brackets(ax: Any, labels: list[str], gstats: dict[str, Any], data_max: float, data_min: float, zero_base: bool = False, x_pos: list[float] | None = None) -> None:
    sig_all = [pw for pw in gstats.get("pairwise_holm", []) if pw.get("p_holm", 1.0) < 0.05]
    if not sig_all:
        return
    sig_top = sorted(sig_all, key=lambda pw: (pw["p_holm"], abs(pw["j"] - pw["i"])))[:3]
    sig_ord = sorted(sig_top, key=lambda pw: (abs(pw["j"] - pw["i"]), pw["i"]))
    pos = x_pos if x_pos is not None else [float(i + 1) for i in range(len(labels))]
    top_base = max(0.0, data_max) if zero_base else data_max
    low_ref = min(0.0, data_min) if zero_base else data_min
    span = max(1e-9, top_base - low_ref)
    tier_y, step, foot = top_base + 0.06 * span, 0.125 * span, 0.03 * span
    tiers: list[tuple[float, list[tuple[float, float]]]] = []
    max_y = tier_y
    for pw in sig_ord:
        x1, x2 = sorted((pos[pw["i"]], pos[pw["j"]]))
        cy = None
        for ty, segs in tiers:
            if all(x2 < a - 0.15 or x1 > b + 0.15 for a, b in segs):
                cy = ty
                segs.append((x1, x2))
                break
        if cy is None:
            cy = tier_y + len(tiers) * step
            tiers.append((cy, [(x1, x2)]))
        ax.plot([x1, x1, x2, x2], [cy, cy + foot, cy + foot, cy], color="#334155", linewidth=0.95)
        ax.text((x1 + x2) / 2.0, cy + foot + 0.012 * span, f"{_p_stars(pw['p_holm'])} (p={pw['p_holm']:.2g})", ha="center", va="bottom", fontsize=7.5, color="#0F172A")
        max_y = max(max_y, cy + foot + 0.06 * span)
    cur_lo, cur_hi = ax.get_ylim()
    ax.set_ylim(min(0.0, cur_lo) if zero_base else cur_lo, max(cur_hi, max_y + 0.09 * span))


def _build_accessibility_audit(output_dir: pathlib.Path, work_dir: pathlib.Path, exported_pngs: list[str]) -> dict[str, Any]:
    lums = []
    deut_rgbs, prot_rgbs = [], []
    for h in OKABE_ITO[:6]:
        rgb = _hex_to_rgb(h)
        dr, pr = _sim_cvd_rgb(rgb, _DEUT_MAT), _sim_cvd_rgb(rgb, _PROT_MAT)
        deut_rgbs.append(dr)
        prot_rgbs.append(pr)
        lums.append({
            "hex": h,
            "bt709_luminance": round(_bt709_lum(rgb), 4),
            "deuteranopia_hex": f"#{dr[0]:02X}{dr[1]:02X}{dr[2]:02X}",
            "protanopia_hex": f"#{pr[0]:02X}{pr[1]:02X}{pr[2]:02X}",
        })
    min_d = lambda rs: round(min((math.sqrt(sum((a - b) ** 2 for a, b in zip(rs[i], rs[j]))) for i in range(len(rs)) for j in range(i + 1, len(rs))), default=0.0), 2)
    audit: dict[str, Any] = {
        "palette": "Okabe-Ito colorblind-safe + distinct markers/linestyles/hatches + cividis heatmaps",
        "palette_luminance": lums,
        "min_pairwise_rgb_distance_deuteranopia": min_d(deut_rgbs[:4]),
        "min_pairwise_rgb_distance_protanopia": min_d(prot_rgbs[:4]),
        "min_dpi_target": 300,
        "svg_editable_fonts": True,
        "preview_sheet": "",
    }
    pil = try_import_optional("PIL.Image")
    chart_pngs = [f for f in exported_pngs if f != "figure_composite.png"]
    if pil is not None and chart_pngs:
        try:
            from PIL import Image, ImageDraw  # type: ignore
            resample = getattr(Image, "Resampling", Image).LANCZOS
            src_img = Image.open(output_dir / chart_pngs[0]).convert("RGB")
            tw = min(520, src_img.width)
            th = max(140, int(src_img.height * (tw / max(1, src_img.width))))
            orig = src_img.resize((tw, th), resample)
            gray = orig.convert("L").convert("RGB")
            deut = orig.convert("RGB", _DEUT_MAT)
            prot = orig.convert("RGB", _PROT_MAT)
            pad = 14
            sheet = Image.new("RGB", (tw * 4 + pad * 5, th + 52), (255, 255, 255))
            draw = ImageDraw.Draw(sheet)
            hdr_font = _load_pil_font(18, bold=True)
            for idx, (lbl, im) in enumerate([("Original (Okabe-Ito)", orig), ("BT.709 Grayscale", gray), ("Deuteranopia Sim", deut), ("Protanopia Sim", prot)]):
                x0 = pad + idx * (tw + pad)
                draw.text((x0 + 4, 10), lbl, fill=(15, 23, 42), font=hdr_font)
                sheet.paste(im, (x0, 40))
            ap = work_dir / "accessibility_audit.png"
            sheet.save(str(ap), format="PNG", dpi=(300, 300))
            audit["preview_sheet"] = str(ap.name)
        except Exception:
            pass
    return audit


def _compose_multipanel_figure(output_dir: pathlib.Path, png_names: list[str]) -> str:
    chart_pngs = [nm for nm in png_names if nm != "figure_composite.png"]
    if len(chart_pngs) < 2:
        return ""
    pil = try_import_optional("PIL.Image")
    if pil is None:
        return ""
    try:
        from PIL import Image, ImageDraw  # type: ignore
        resample = getattr(Image, "Resampling", Image).LANCZOS
        raw_imgs = [Image.open(output_dir / nm).convert("RGB") for nm in chart_pngs[:6]]
        cols_n = 2
        target_w, max_h = 1520, 1320
        resized = []
        for im in raw_imgs:
            asp = im.height / max(1, im.width)
            wn = target_w
            hn = int(round(wn * asp))
            if hn > max_h:
                hn = max_h
                wn = int(round(hn / max(1e-6, asp)))
            resized.append(im.resize((max(200, wn), max(200, hn)), resample))
        rows_n = math.ceil(len(resized) / cols_n)
        row_hs = [max(im.height for im in resized[r * cols_n: (r + 1) * cols_n]) for r in range(rows_n)]
        pad = 40
        cw = cols_n * target_w + (cols_n + 1) * pad
        ch = sum(row_hs) + (rows_n + 1) * pad
        canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
        draw = ImageDraw.Draw(canvas)
        badge_font = _load_pil_font(34, bold=True)
        yc = pad
        for r in range(rows_n):
            rh = row_hs[r]
            sl = resized[r * cols_n: (r + 1) * cols_n]
            for c, im in enumerate(sl):
                idx = r * cols_n + c
                cx = (cw - target_w) // 2 if (len(sl) == 1 and cols_n == 2) else (pad + c * (target_w + pad))
                draw.rectangle([cx - 2, yc - 2, cx + target_w + 2, yc + rh + 2], fill=(255, 255, 255), outline=(226, 232, 240), width=2)
                canvas.paste(im, (cx + (target_w - im.width) // 2, yc + (rh - im.height) // 2))
                lbl = chr(ord("A") + idx)
                bx0, by0, bx1, by1 = cx + 10, yc + 10, cx + 66, yc + 66
                draw.rectangle([bx0, by0, bx1, by1], fill=(15, 23, 42))
                try:
                    tb = draw.textbbox((0, 0), lbl, font=badge_font)
                    tx = bx0 + (56 - (tb[2] - tb[0])) // 2 - tb[0]
                    ty = by0 + (56 - (tb[3] - tb[1])) // 2 - tb[1]
                except Exception:
                    tx, ty = bx0 + 18, by0 + 10
                draw.text((tx, ty), lbl, fill=(255, 255, 255), font=badge_font)
            yc += rh + pad
        out_p = output_dir / "figure_composite.png"
        canvas.save(str(out_p), format="PNG", dpi=(300, 300))
        return out_p.name
    except Exception:
        return ""

OVERCLAIM_RE = re.compile(
    r"(?:"
    r"\blin\s+(?:has\s+)?approved\s+these\s+new\s+cases\b"
    r"|\bapproved\s+by\s+lin\b"
    r"|\bold\s+baselines?\s+(?:are|were)\s+relabelled\s+as\s+this\s+new\s+dataset\b"
    r"|\boriginal\s+paper\s+cases?\s+(?:are|were)\s+relabelled\b"
    r"|林[^\n。]{0,10}已批准新案例|已将旧基线重新标注为当前新版数据集"
    r")",
    re.I,
)
NEGATION_RE = re.compile(
    r"\b(?:neither|nor|not|no|never|without|cannot|can't|do\s+not|does\s+not|did\s+not|avoid|refuse)\b|不宣称|并未|没有|严禁|绝不|未作",
    re.I,
)


def _has_unnegated_overclaim(text: str) -> list[str]:
    hits: list[str] = []
    for m in OVERCLAIM_RE.finditer(text or ""):
        ctx = text[max(0, m.start() - 90): m.start()]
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


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("na", "nan", "null", "none", "n/a", "?"):
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _parse_value(val: Any, missing_tokens: list[Any] | None = None) -> float | None:
    """Parse numeric value while honoring optional per-column missing tokens; genuine 0 is ALWAYS preserved."""
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    if missing_tokens:
        s_low = s.casefold()
        for tok in missing_tokens:
            ts = str(tok).strip()
            if s_low == ts.casefold():
                return None
            tf, vf = _to_float(ts), _to_float(s)
            if tf is not None and vf is not None and vf == tf:
                return None
    return _to_float(s)


def _format_gap_caption(res: dict[str, Any], is_cjk: bool = False) -> str:
    """Summarize empty group combinations cleanly without confusing blanks with genuine measured zero."""
    empty = res.get("empty_cells") or []
    if not empty:
        return ""
    if res.get("gap_labels_omitted"):
        en = (
            f"{len(empty)} group combination(s) lack valid measurements (per-bar NA labels omitted for >36 combos; "
            "do not infer a measured zero from a blank; see detail_kind=empty_cell in figure_data_summary.csv)."
        )
        return en + (" 空白组合不代表实测零，详见 figure_data_summary.csv 中 detail_kind=empty_cell。" if is_cjk else "")
    en = f"NA denotes {len(empty)} combination(s) without valid measurements (distinct from measured zero)."
    return en + (" NA 表示无有效观测组合，严格区分于实测零。" if is_cjk else "")


def _load_table_rows(input_dir: pathlib.Path, source_rel: str, table_name: str = "") -> tuple[list[str], list[dict[str, Any]], str]:
    p = input_dir / source_rel
    if not p.is_file():
        return [], [], f"file_not_found:{source_rel}"
    ext = p.suffix.lower()
    if ext in TABLE_EXTS:
        delim = "\t" if ext == ".tsv" else ","
        try:
            with p.open("r", encoding="utf-8-sig", newline="") as fh:
                rdr = csv.DictReader(fh, delimiter=delim, strict=True)
                cols = list(rdr.fieldnames or [])
                keys=[s.strip() for s in cols]
                if not keys or not all(keys) or len(set(keys))!=len(cols):
                    return [], [], "missing or duplicate column name"
                rows=[]
                for row in rdr:
                    if None in row or None in row.values():
                        return [], [], f"row width mismatch at physical line {rdr.line_num}"
                    rows.append(row)
            return cols, rows, ""
        except Exception as exc:
            return [], [], f"csv_error:{type(exc).__name__}"
    if ext == ".json":
        try:
            obj = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            return [], [], f"json_error:{type(exc).__name__}"
        if not isinstance(obj, list) or not obj or not all(isinstance(r, dict) for r in obj):
            return [], [], "json_not_tabular_records"
        cols: list[str] = []
        seen_trim: set[str] = set()
        for r in obj:
            for k in r.keys():
                if not isinstance(k, str):
                    return [], [], "json_non_string_key"
                ks = k.strip()
                if not ks:
                    return [], [], "missing or duplicate column name"
                if k not in cols:
                    if ks in seen_trim:
                        return [], [], "missing or duplicate column name"
                    seen_trim.add(ks)
                    cols.append(k)
        if not cols:
            return [], [], "json_empty_columns"
        rows = [{c: r.get(c) for c in cols} for r in obj]
        return cols, rows, ""
    if ext in DB_EXTS:
        try:
            con = sqlite3.connect(p.resolve().as_uri()+"?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            cur = con.cursor()
            tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
            if not tables:
                con.close()
                return [], [], "sqlite_no_tables"
            if (table_name and table_name not in tables) or (not table_name and len(tables)>1):
                con.close()
                return [], [], "specify one of the available SQLite tables: "+repr(tables[:20])
            tgt = table_name or tables[0]
            q_tgt = '"' + tgt.replace('"', '""') + '"'
            raw_rows = cur.execute(f"SELECT * FROM {q_tgt}").fetchall()
            cols = list(raw_rows[0].keys()) if raw_rows else [r[1] for r in cur.execute(f"PRAGMA table_info({q_tgt})").fetchall()]
            rows = [dict(r) for r in raw_rows]
            con.close()
            return cols, rows, ""
        except Exception as exc:
            return [], [], f"sqlite_error:{type(exc).__name__}"
    return [], [], f"unsupported_table_ext:{ext}"


def _profile_rows(cols: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    dup_seen: set[tuple[Any, ...]] = set()
    dup_count = 0
    for r in rows:
        key = tuple(str(r.get(c, "")) for c in cols)
        if key in dup_seen:
            dup_count += 1
        else:
            dup_seen.add(key)

    col_stats: list[dict[str, Any]] = []
    id_cols, group_cols, rep_x_cols = [], [], []
    for c in cols:
        vals = [r.get(c) for r in rows]
        missing = sum(1 for v in vals if v is None or str(v).strip() == "" or str(v).strip().lower() in ("na", "nan", "null", "none"))
        nums = [x for x in (_to_float(v) for v in vals) if x is not None]
        if len(nums) >= max(1, (len(rows) - missing) * 0.8) and nums:
            uniq_n = len(set(nums))
            is_id = bool(_ID_NAME_RE.match(c.strip())) or (len(rows) >= 10 and uniq_n == len(rows) and any(t in c.lower() for t in ("id", "idx", "index", "seq")))
            if is_id:
                id_cols.append(c)
            elif 3 <= uniq_n <= 30 and len(nums) >= 2 * uniq_n and min(nums) < max(nums):
                rep_x_cols.append(c)
            col_stats.append({
                "column": c,
                "kind": "numeric",
                "non_missing": len(nums),
                "missing": missing,
                "unique_count": uniq_n,
                "is_id_like": is_id,
                "min": round(min(nums), 4),
                "mean": round(statistics.fmean(nums), 4),
                "median": round(statistics.median(nums), 4),
                "sd": round(statistics.stdev(nums), 4) if len(nums) > 1 else 0.0,
                "max": round(max(nums), 4),
            })
        else:
            non_empty = [str(v).strip() for v in vals if v is not None and str(v).strip() != "" and str(v).strip().lower() not in ("na", "nan", "null", "none")]
            dt_cnt = sum(1 for v in non_empty if _parse_date_ord(v) is not None)
            is_dt = bool(non_empty) and dt_cnt >= max(2, int(len(non_empty) * 0.8))
            uniq = _smart_sort_labels(list({v for v in non_empty}))
            if is_dt and len(uniq) >= 3:
                rep_x_cols.append(c)
            elif 2 <= len(uniq) <= 8:
                group_cols.append(c)
            col_stats.append({
                "column": c,
                "kind": "datetime" if is_dt else "categorical",
                "non_missing": len(rows) - missing,
                "missing": missing,
                "unique_count": len(uniq),
                "sample_values": uniq[:6],
            })
    return {"row_count": len(rows), "duplicate_rows": dup_count, "columns": col_stats, "roles": {"id_cols_excluded": id_cols, "group_cols": group_cols, "repeat_x_cols": rep_x_cols}}


def cmd_init(args: argparse.Namespace) -> int:
    case_path = pathlib.Path(args.case)
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_obj = read_json_strict(case_path) if case_path.exists() else {}
    task_md = (input_dir / "task.md").read_text(encoding="utf-8", errors="replace") if (input_dir / "task.md").exists() else ""

    inventory: list[dict[str, Any]] = []
    unreadable: list[dict[str, Any]] = []
    profiles: list[dict[str, Any]] = []
    text_blobs: list[tuple[str, str]] = []

    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or p.name.lower() in SKIP_META:
            continue
        rel = _safe_rel(p, input_dir)
        sha = sha256_file(p)
        ext = p.suffix.lower()
        size = p.stat().st_size
        if size == 0:
            rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": 0, "sha256": sha, "readable": False, "issue": "empty_file"}
            inventory.append(rec)
            unreadable.append(rec)
            continue

        if ext in TABLE_EXTS:
            cols, rows, err = _load_table_rows(input_dir, rel)
            if err:
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": err}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                prof = _profile_rows(cols, rows)
                profiles.append({"source_rel": rel, "table_name": "", **prof})
                inventory.append({"source_rel": rel, "kind": "tabular_dataset", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": "", "row_count": prof["row_count"]})
        elif ext in DB_EXTS:
            try:
                con = sqlite3.connect(p.resolve().as_uri()+"?mode=ro", uri=True)
                tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
                con.close()
                total_r = 0
                for tb in tables:
                    cols, rows, err = _load_table_rows(input_dir, rel, tb)
                    if not err:
                        prof = _profile_rows(cols, rows)
                        profiles.append({"source_rel": rel, "table_name": tb, **prof})
                        total_r += prof["row_count"]
                inventory.append({"source_rel": rel, "kind": "sqlite_database", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": "", "row_count": total_r, "tables": tables})
            except Exception as exc:
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": f"sqlite_corrupt:{type(exc).__name__}"}
                inventory.append(rec)
                unreadable.append(rec)
        elif ext == ".json":
            raw = p.read_bytes()
            if b"\x00" in raw[:4096]:
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": "binary_null_bytes"}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                cols, rows, err = _load_table_rows(input_dir, rel)
                if not err:
                    prof = _profile_rows(cols, rows)
                    profiles.append({"source_rel": rel, "table_name": "", **prof})
                    inventory.append({"source_rel": rel, "kind": "tabular_dataset", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": "", "row_count": prof["row_count"]})
                elif err == "json_not_tabular_records":
                    txt = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
                    inventory.append({"source_rel": rel, "kind": "documentation_or_meta", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})
                    text_blobs.append((rel, txt))
                else:
                    rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": err}
                    inventory.append(rec)
                    unreadable.append(rec)
        elif ext in TEXT_EXTS:
            raw = p.read_bytes()
            if b"\x00" in raw[:4096]:
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": "binary_null_bytes"}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                txt = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
                inventory.append({"source_rel": rel, "kind": "documentation_or_meta", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})
                text_blobs.append((rel, txt))
        else:
            rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": f"unsupported_ext:{ext}"}
            inventory.append(rec)
            unreadable.append(rec)

    cid = str(case_obj.get("case_id", "UNKNOWN_CASE"))
    m_index = {
        "engine_version": ENGINE_VERSION,
        "case_id": cid,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files_count": len(inventory),
        "tables_profiled": len(profiles),
        "matplotlib_available": try_import_optional("matplotlib") is not None,
        "inventory": inventory,
        "unreadable_files": unreadable,
    }
    write_json_lf(work_dir / "material-index.json", m_index)
    write_json_lf(work_dir / "data-profile.json", {"case_id": cid, "profiles": profiles})

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["source_rel", "kind", "ext", "bytes", "readable", "row_count", "issue"])
    w.writeheader()
    for it in inventory:
        w.writerow({k: it.get(k, "") for k in ("source_rel", "kind", "ext", "bytes", "readable", "row_count", "issue")})
    write_text_lf(work_dir / "inputs-inventory.csv", buf.getvalue())

    digest = [
        f"# Research Data Visualization Profile Digest — `{cid}`",
        "",
        f"- **Files**: `{len(inventory)}` | **Tables/SQLite Profiled**: `{len(profiles)}` | **Matplotlib**: `{m_index['matplotlib_available']}` | **Unreadable**: `{len(unreadable)}`",
        "",
        "## Exact `/input/case.json` Contract",
        "```json",
        json.dumps(case_obj, ensure_ascii=False, indent=2)[:6000],
        "```",
        "",
    ]
    if task_md.strip():
        digest.extend(["## `/input/task.md` Excerpt", task_md.strip()[:1600], ""])

    digest.append("## Dataset Profiles (Exact Row Counts, Duplicates & Column Stats)\n")
    for pr in profiles:
        tb_lbl = f" [table=`{pr['table_name']}`]" if pr["table_name"] else ""
        roles = pr.get("roles") or {}
        digest.append(f"### `{pr['source_rel']}`{tb_lbl} — rows=`{pr['row_count']}`, duplicate_rows=`{pr['duplicate_rows']}`")
        if roles:
            digest.append(f"- *Roles*: groups={roles.get('group_cols',[])}, repeat_x={roles.get('repeat_x_cols',[])}, id_excluded={roles.get('id_cols_excluded',[])}")
        for cs in pr["columns"][:25]:
            if cs["kind"] == "numeric":
                id_tag = " [ID]" if cs.get("is_id_like") else ""
                digest.append(f"- `{cs['column']}` (numeric{id_tag}): n={cs['non_missing']}, missing={cs['missing']}, min={cs['min']}, mean={cs['mean']}, sd={cs['sd']}, max={cs['max']}")
            else:
                digest.append(f"- `{cs['column']}` ({cs['kind']}): n={cs['non_missing']}, missing={cs['missing']}, unique={cs['unique_count']}, samples={cs['sample_values']}")
        digest.append("")

    budget = 32000
    cur_len = sum(len(x) + 1 for x in digest)
    for rel, txt in text_blobs:
        blk = f"### `{rel}`\n```\n{txt[:2500]}\n```\n"
        if cur_len + len(blk) <= budget:
            digest.append(blk)
            cur_len += len(blk)
    write_text_lf(work_dir / "corpus-digest.md", "\n".join(digest))

    starter_charts = []
    if profiles:
        p0 = profiles[0]
        num_cols = [c["column"] for c in p0["columns"] if c["kind"] == "numeric" and not c.get("is_id_like")] or [c["column"] for c in p0["columns"] if c["kind"] == "numeric"]
        cat_cols = [c["column"] for c in p0["columns"] if c["kind"] == "categorical"]
        starter_charts.append({
            "chart_id": "fig01",
            "basename": "fig01_overview",
            "source_rel": p0["source_rel"],
            "table_name": p0["table_name"],
            "chart_type": "scatter" if len(num_cols) >= 2 else "histogram",
            "x_col": num_cols[0] if num_cols else "",
            "y_col": num_cols[1] if len(num_cols) >= 2 else "",
            "group_col": cat_cols[0] if cat_cols else "",
            "title": f"Overview of {p0['source_rel']}",
            "x_label": num_cols[0] if num_cols else "",
            "y_label": num_cols[1] if len(num_cols) >= 2 else "Count",
            "units_note": "",
            "reported_n": p0["row_count"],
            "error_bar_definition": "none",
            "truncated_baseline": False,
            "colorblind_safe_palette": True,
            "selection_rationale": "",
            "rejected_alternatives": "",
            "figure_caption": "",
        })

    starter = {
        "case_id": cid,
        "status": "answered",
        "scope_boundary": "Visualizations generated directly from actual local /input/ CSV/SQLite snapshots with documented cleaning rules; original paper cases and old baselines are not relabelled as this dataset snapshot, and no claim that Lin approved these new cases is made.",
        "executive_summary": "",
        "cleaning_rules": [
            {"rule_id": "CL1", "target": "all_tables", "action": "retain_exact_rows_and_drop_non_numeric_only_per_axis", "impact_note": "No silent imputation or outlier deletion."}
        ],
        "charts": starter_charts,
        "exceptions": [{"source_rel": u["source_rel"], "issue": u["issue"], "impact": "Quarantined; not fabricated."} for u in unreadable],
        "uncertainties": ["Visualizations reflect exact supplied local snapshots only."],
        "change_log": ["Profiled local CSV/SQLite datasets and generated starter visualization spec."],
        "contract_fields": {},
        "file_map": {},
    }
    write_json_lf(work_dir / "viz-spec.starter.json", starter)

    ckpt = adapt_result_to_contract({
        "case_id": cid,
        "status": "partial",
        "executive_summary": f"Profiled {len(profiles)} dataset table(s) across {len(inventory)} file(s) ({len(unreadable)} unreadable). Awaiting publication chart export and audit build.",
        "sources": [{"source_id": r["source_rel"], "sha256": r["sha256"]} for r in inventory],
        "uncertainties": ["Early init checkpoint only; publication charts not yet rendered."],
        "artifacts": ["result.json"],
    }, case_obj)
    write_early_checkpoint(output_dir / "result.json", work_dir, ckpt)
    print(f"INIT OK | case_id={cid} | files={len(inventory)} | tables={len(profiles)} | matplotlib={m_index['matplotlib_available']} | unreadable={len(unreadable)}")
    return 0


def _render_pure_svg_fallback(chart: dict[str, Any], rows: list[dict[str, Any]], out_svg: pathlib.Path) -> dict[str, Any]:
    w, h = 760, 480
    pad_l, pad_r, pad_t, pad_b = 75, 45, 55, 70
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    ctype = str(chart.get("chart_type") or "scatter").lower()
    xcol, ycol, gcol = str(chart.get("x_col") or ""), str(chart.get("y_col") or ""), str(chart.get("group_col") or "")
    title = str(chart.get("title") or chart.get("chart_id") or "Chart")
    xlbl = str(chart.get("x_label") or xcol)
    ylbl = str(chart.get("y_label") or ycol)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#FFFFFF"/>',
        f'  <text x="{w/2:.1f}" y="30" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="14" font-weight="bold" fill="#0F172A">{html.escape(title)}</text>',
        f'  <line x1="{pad_l}" y1="{pad_t+ph}" x2="{pad_l+pw}" y2="{pad_t+ph}" stroke="#0F172A" stroke-width="1.5"/>',
        f'  <line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t+ph}" stroke="#0F172A" stroke-width="1.5"/>',
        f'  <text x="{pad_l+pw/2:.1f}" y="{h-18}" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="11" fill="#0F172A">{html.escape(xlbl)}</text>',
        f'  <text x="20" y="{pad_t+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 20 {pad_t+ph/2:.1f})" font-family="DejaVu Sans, Arial, sans-serif" font-size="11" fill="#0F172A">{html.escape(ylbl)}</text>',
    ]
    plotted = 0
    if ctype == "scatter" and xcol and ycol:
        pts = []
        for r in rows:
            xv, yv = _to_float(r.get(xcol)), _to_float(r.get(ycol))
            if xv is not None and yv is not None:
                pts.append((xv, yv, str(r.get(gcol, "all")) if gcol else "all"))
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
            xr = (xmax - xmin) or 1.0
            yr = (ymax - ymin) or 1.0
            groups = sorted({p[2] for p in pts})
            gmap = {g: OKABE_ITO[i % len(OKABE_ITO)] for i, g in enumerate(groups)}
            for xv, yv, g in pts:
                cx = pad_l + ((xv - xmin) / xr) * pw
                cy = pad_t + ph - ((yv - ymin) / yr) * ph
                parts.append(f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="{gmap[g]}" fill-opacity="0.78" stroke="#FFFFFF" stroke-width="0.6"/>')
            plotted = len(pts)
    else:
        # Bar/histogram fallback
        vals = [x for x in (_to_float(r.get(xcol or ycol)) for r in rows) if x is not None]
        if vals:
            bins = 10
            vmin, vmax = min(vals), max(vals)
            span = (vmax - vmin) or 1.0
            counts = [0] * bins
            for v in vals:
                bi = min(bins - 1, int(((v - vmin) / span) * bins))
                counts[bi] += 1
            cmax = max(counts) or 1
            bw = pw / bins
            for i, cnt in enumerate(counts):
                bh = (cnt / cmax) * ph
                parts.append(f'  <rect x="{pad_l + i*bw + 2:.1f}" y="{pad_t + ph - bh:.1f}" width="{max(2, bw-4):.1f}" height="{bh:.1f}" fill="{OKABE_ITO[0]}" stroke="#0F172A" stroke-width="0.8"/>')
            plotted = len(vals)
    parts.append("</svg>")
    write_text_lf(out_svg, "\n".join(parts))
    return {"exported": [out_svg.name], "plotted_points": plotted, "backend": "stdlib_svg_fallback"}


def _display_width_units(text: str) -> float:
    return sum(2.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _wrap_cjk_aware(text: str, max_units: float) -> list[str]:
    """Wrap text cleanly at whitespace/CJK boundaries while preserving every non-whitespace token."""
    raw_text = str(text or "").strip()
    if not raw_text:
        return []
    budget = max(8.0, float(max_units))
    out: list[str] = []
    for raw_line in raw_text.splitlines():
        if not raw_line.strip():
            continue
        buf = ""
        tokens = re.findall(r"[^\s\u2e80-\u9fff\uf900-\ufaff]+|[\u2e80-\u9fff\uf900-\ufaff]|\s+", raw_line)
        for tok in tokens:
            if buf and not tok.isspace() and _display_width_units(buf + tok) > budget:
                if tok[0] in "\uff09\u3002\uff0c\u3001\uff1a\uff1b%]\u2103),.:;":
                    buf += tok
                    continue
                if buf.strip():
                    out.append(buf.rstrip())
                buf = tok.lstrip()
            else:
                buf += tok
        if buf.strip():
            out.append(buf.strip())
    return out or [raw_text]


def _measure_text_px(
    text: str,
    fontsize_pt: float,
    dpi: float = 300.0,
    bold: bool = False,
    renderer: Any = None,
    fontprops: Any = None,
) -> tuple[float, float, str]:
    """Measure multi-line text pixel extent via Matplotlib renderer, Pillow font metrics, or heuristic fallback."""
    lines = [ln for ln in str(text or "").splitlines() if ln.strip()] or [""]
    if renderer is not None and fontprops is not None:
        try:
            max_w = 0.0
            total_h = 0.0
            for ln in lines:
                w, h, _ = renderer.get_text_width_height_descent(ln, fontprops, ismath=False)
                max_w = max(max_w, float(w))
                total_h += float(h) * 1.25
            return max_w, max(total_h, fontsize_pt * dpi / 72.0), "matplotlib_renderer"
        except Exception:
            pass
    px_size = max(8, int(round(fontsize_pt * dpi / 72.0)))
    pil_font = _load_pil_font(px_size, bold=bold)
    if pil_font is not None:
        try:
            max_w = 0.0
            total_h = 0.0
            for ln in lines:
                bb = pil_font.getbbox(ln)
                max_w = max(max_w, float(bb[2] - bb[0]))
                total_h += float(max(bb[3] - bb[1], px_size)) * 1.25
            return max_w, max(total_h, float(px_size)), "pillow_font"
        except Exception:
            pass
    factor = 0.62 if bold else 0.56
    char_px = fontsize_pt * (dpi / 72.0) * factor
    max_w = max((_display_width_units(ln) * char_px for ln in lines), default=0.0)
    total_h = len(lines) * fontsize_pt * (dpi / 72.0) * 1.28
    return max_w, total_h, "heuristic_estimate"


def _resolve_error_mode(chart: dict[str, Any]) -> str:
    raw = chart.get("error_bar_definition")
    if raw is None or str(raw).strip() == "":
        raw = chart.get("error_bar")
    if raw is None or str(raw).strip() == "":
        raw = chart.get("error_mode")
    mode = str(raw if raw is not None else "none").strip().lower()
    if mode in ("t", "t_ci95", "t95", "ci_95"):
        return "ci95"
    return mode or "none"


def _compute_error_summary(values: list[float], error_mode: str) -> dict[str, Any]:
    """Compute mean/median and explicit SD/SE/t-CI95/IQR endpoints safely for n=1 and zero-dispersion groups."""
    n = len(values)
    mean_v = statistics.fmean(values)
    sd_v = statistics.stdev(values) if n >= 2 else None
    se_v = (sd_v / math.sqrt(n)) if (sd_v is not None) else None
    edef = error_mode.lower()
    if edef == "none":
        return {
            "n": n, "mean": mean_v, "estimate": mean_v, "sd": sd_v, "se": se_v,
            "error_mode": edef, "definition": edef, "error": 0.0,
            "err_low": None, "err_high": None, "t_critical": None,
            "state": "none", "note": "no error bar requested",
        }
    if n < 2:
        return {
            "n": n, "mean": mean_v, "estimate": mean_v, "sd": None, "se": None,
            "error_mode": edef, "definition": edef, "error": None,
            "err_low": None, "err_high": None, "t_critical": None,
            "state": "one_observation",
            "note": "one_observation: n=1 cannot estimate dispersion; drawn without error bar",
        }
    if edef == "iqr":
        q1, q2, q3 = statistics.quantiles(values, n=4, method="inclusive")
        zero_disp = (q3 - q1) <= 0.0
        return {
            "n": n, "mean": mean_v, "estimate": q2, "sd": sd_v, "se": se_v,
            "error_mode": edef, "definition": edef, "error": [q2 - q1, q3 - q2],
            "err_low": q1, "err_high": q3, "t_critical": None,
            "state": "zero_dispersion" if zero_disp else "drawn",
            "note": (f"zero_dispersion: all n={n} observations have identical quartiles (IQR=0)"
                     if zero_disp else f"iqr (Q1..Q3 around median, n={n})"),
        }
    assert sd_v is not None and se_v is not None
    t_crit: float | None = None
    if edef == "se":
        delta = se_v
    elif edef == "ci95":
        t_crit = _t_crit_95(n - 1)
        delta = t_crit * se_v
    else:
        delta = sd_v
    if not math.isfinite(delta):
        delta = 0.0
    zero_disp = delta == 0.0
    if zero_disp:
        note = f"zero_dispersion: all n={n} observations identical (SD=0; zero-length {edef} bar)"
    elif edef == "ci95" and t_crit is not None:
        note = f"ci95 via Student-t (df={n - 1}, t_crit={t_crit:.4f}, n={n})"
    else:
        note = f"{edef} error bar (n={n})"
    return {
        "n": n, "mean": mean_v, "estimate": mean_v, "sd": sd_v, "se": se_v,
        "error_mode": edef, "definition": edef, "error": delta,
        "err_low": mean_v - delta, "err_high": mean_v + delta, "t_critical": t_crit,
        "state": "zero_dispersion" if zero_disp else "drawn",
        "note": note,
    }


def _format_error_caption(res: dict[str, Any], is_cjk: bool = False) -> str:
    ledger = res.get("error_bar_ledger") or []
    if not ledger:
        return ""
    one_obs = sum(1 for r in ledger if r.get("state") == "one_observation")
    zero_d = sum(1 for r in ledger if r.get("state") == "zero_dispersion")
    parts: list[str] = []
    if one_obs:
        parts.append(f"{one_obs} group(s) have n=1 (drawn without error bars; dispersion not estimable)."
                     + (f" 有 {one_obs} 组仅 n=1，未绘制误差线。" if is_cjk else ""))
    if zero_d:
        parts.append(f"{zero_d} group(s) have zero dispersion (SD=0; zero-length error interval)."
                     + (f" 有 {zero_d} 组零离散（SD=0）。" if is_cjk else ""))
    return " ".join(parts)


def _format_corr_caption(res: dict[str, Any], is_cjk: bool = False) -> str:
    ledger = res.get("pairwise_n_ledger") or {}
    if not ledger:
        return ""
    insuf = len(ledger.get("insufficient_n_pairs") or [])
    const_p = len(ledger.get("constant_variable_pairs") or [])
    parts: list[str] = []
    if insuf:
        parts.append(f"{insuf} pair(s) omitted (r=null, reason=insufficient_n, pairwise n<3)."
                     + (f" {insuf} 对变量有效配对 n<3（insufficient_n）。" if is_cjk else ""))
    if const_p:
        parts.append(f"{const_p} pair(s) undefined (r=null, reason=constant_variable)."
                     + (f" {const_p} 对含常量列（constant_variable）。" if is_cjk else ""))
    return " ".join(parts)


def _boxes_collide(b1: tuple[float, float, float, float], b2: tuple[float, float, float, float], tol: float = 1.5) -> bool:
    return (b1[0] + tol < b2[2] - tol) and (b2[0] + tol < b1[2] - tol) and (b1[1] + tol < b2[3] - tol) and (b2[1] + tol < b1[3] - tol)


def _apply_measured_layout(
    fig: Any,
    ax: Any,
    chart: dict[str, Any],
    ctype: str,
    basename: str,
    meta: dict[str, Any],
    stats_artist: Any = None,
) -> dict[str, Any]:
    """Measure title, subtitle, axis labels, ticks, and legend extents to wrap & size layout with zero clipping."""
    try:
        from matplotlib.font_manager import FontProperties  # type: ignore
    except Exception:
        FontProperties = None  # type: ignore

    dpi = float(fig.dpi)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()

    # 1. Wrap overly long legend labels and reposition legend cleanly if crowded or colliding
    leg = ax.get_legend()
    legend_wrapped = False
    top_leg = bool(meta.pop("_top_legend", False))
    leg_h_pt = 0.0
    if leg is not None:
        leg_texts = list(leg.get_texts())
        orig_labels = [t.get_text() for t in leg_texts]
        wrapped_labels = []
        for lb in orig_labels:
            if _display_width_units(lb) > 32:
                wrapped_labels.append("\n".join(_wrap_cjk_aware(lb, 30)))
                legend_wrapped = True
            else:
                wrapped_labels.append(lb)
        if legend_wrapped:
            for t, wlb in zip(leg_texts, wrapped_labels):
                t.set_text(wlb)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        leg_bb = leg.get_window_extent(renderer)
        ax_bb = ax.get_window_extent(renderer)
        collides_stats = False
        if stats_artist is not None:
            st_bb = stats_artist.get_window_extent(renderer)
            collides_stats = _boxes_collide((leg_bb.x0, leg_bb.y0, leg_bb.x1, leg_bb.y1), (st_bb.x0, st_bb.y0, st_bb.x1, st_bb.y1))
        overflows_ax = (leg_bb.width > ax_bb.width * 0.45) or (leg_bb.height > ax_bb.height * 0.45)
        if top_leg or collides_stats or overflows_ax or legend_wrapped or len(orig_labels) > 4:
            handles = getattr(leg, "legend_handles", None) or getattr(leg, "legendHandles", None)
            if handles:
                leg_title = leg.get_title().get_text() if leg.get_title() else ""
                max_item_px = max((_measure_text_px(lb, 8.2, dpi, False, renderer, FontProperties(size=8.2) if FontProperties else None)[0] for lb in wrapped_labels), default=60.0) + 60.0
                avail_px = max(fig.get_figwidth() * dpi * 0.88, max_item_px)
                if max_item_px > fig.get_figwidth() * dpi * 0.85:
                    fig.set_figwidth(min(20.0, max(fig.get_figwidth(), (max_item_px + 180.0) / dpi)))
                    avail_px = fig.get_figwidth() * dpi * 0.88
                ncol = max(1, min(len(handles), int(avail_px // max(90.0, max_item_px))))
                leg.remove()
                leg = ax.legend(
                    handles, wrapped_labels, frameon=False, fontsize=8.2,
                    title=leg_title or None, loc="lower center",
                    bbox_to_anchor=(0.5, 1.02), ncol=ncol,
                )
                top_leg = True
                fig.canvas.draw()
                renderer = fig.canvas.get_renderer()
                leg_bb = leg.get_window_extent(renderer)
                leg_h_pt = (leg_bb.height * 72.0 / dpi) + 6.0

    # 2. Measure and wrap title + optional subtitle with exact non-overlapping point offsets
    raw_title = str(chart.get("title") or basename).strip()
    raw_subtitle = str(chart.get("subtitle") or "").strip()
    fp_title = FontProperties(size=11.0, weight="bold") if FontProperties else None
    t_w_px, _, measurer = _measure_text_px(raw_title, 11.0, dpi, True, renderer, fp_title)
    fig_w_px = fig.get_figwidth() * dpi
    if t_w_px > fig_w_px * 0.90:
        avg_unit_px = max(1.0, t_w_px / max(1.0, _display_width_units(raw_title)))
        target_units = max(24.0, (fig_w_px * 0.86) / avg_unit_px)
        title_lines = _wrap_cjk_aware(raw_title, target_units)
    else:
        title_lines = [raw_title]
    wrapped_title = "\n".join(title_lines)
    wt_w_px, wt_h_px, _ = _measure_text_px(wrapped_title, 11.0, dpi, True, renderer, fp_title)
    if wt_w_px > fig.get_figwidth() * dpi * 0.92:
        fig.set_figwidth(min(20.0, max(fig.get_figwidth(), (wt_w_px + 220.0) / dpi)))

    sub_h_pt = 0.0
    subtitle_artist = None
    if raw_subtitle:
        fp_sub = FontProperties(size=9.0, weight="normal") if FontProperties else None
        s_w_px, _, _ = _measure_text_px(raw_subtitle, 9.0, dpi, False, renderer, fp_sub)
        if s_w_px > fig.get_figwidth() * dpi * 0.88:
            avg_s = max(1.0, s_w_px / max(1.0, _display_width_units(raw_subtitle)))
            sub_lines = _wrap_cjk_aware(raw_subtitle, max(28.0, (fig.get_figwidth() * dpi * 0.84) / avg_s))
        else:
            sub_lines = [raw_subtitle]
        wrapped_sub = "\n".join(sub_lines)
        _, sh_px, _ = _measure_text_px(wrapped_sub, 9.0, dpi, False, renderer, fp_sub)
        sub_h_pt = (sh_px * 72.0 / dpi) + 6.0
        sub_offset_pt = (leg_h_pt + 6.0) if top_leg else 6.0
        subtitle_artist = ax.annotate(
            wrapped_sub, xy=(0.5, 1.0), xycoords="axes fraction",
            xytext=(0, sub_offset_pt), textcoords="offset points",
            ha="center", va="bottom", fontsize=9.0, color="#475569", annotation_clip=False,
        )

    title_pad_pt = (leg_h_pt + 6.0 if top_leg else 0.0) + (sub_h_pt + 6.0 if raw_subtitle else 0.0) + 10.0
    ax.set_title(wrapped_title, fontsize=11.0, fontweight="bold", pad=title_pad_pt)

    # 3. Measure and wrap overly long axis labels
    raw_xl = str(chart.get("x_label") or chart.get("x_col") or "").strip()
    raw_yl = str(chart.get("y_label") or chart.get("y_col") or "").strip()
    fp_ax = FontProperties(size=9.5) if FontProperties else None
    xl_w_px, _, _ = _measure_text_px(raw_xl, 9.5, dpi, False, renderer, fp_ax)
    if xl_w_px > fig.get_figwidth() * dpi * 0.82:
        avg_x = max(1.0, xl_w_px / max(1.0, _display_width_units(raw_xl)))
        raw_xl = "\n".join(_wrap_cjk_aware(raw_xl, max(24.0, (fig.get_figwidth() * dpi * 0.78) / avg_x)))
    yl_w_px, _, _ = _measure_text_px(raw_yl, 9.5, dpi, False, renderer, fp_ax)
    if yl_w_px > fig.get_figheight() * dpi * 0.78:
        avg_y = max(1.0, yl_w_px / max(1.0, _display_width_units(raw_yl)))
        raw_yl = "\n".join(_wrap_cjk_aware(raw_yl, max(20.0, (fig.get_figheight() * dpi * 0.74) / avg_y)))
    ax.set_xlabel(raw_xl, fontsize=9.5)
    ax.set_ylabel(raw_yl, fontsize=9.5)

    # Expand figure height if multi-line title + subtitle + top legend require extra vertical room
    extra_top_in = (title_pad_pt + (wt_h_px * 72.0 / dpi)) / 72.0
    if extra_top_in > 0.75:
        fig.set_figheight(min(16.0, max(fig.get_figheight(), fig.get_figheight() + extra_top_in - 0.55)))

    if ctype != "heatmap_corr":
        ax.grid(axis="y", linestyle="--", alpha=0.25)

    # 4. Tick layout solver with real glyph-extent collision checks
    if ctype in ("bar_with_error", "point_summary", "box", "violin"):
        ticks = [t for t in ax.get_xticklabels() if t.get_text()]
        fig.set_figwidth(max(fig.get_figwidth(), min(20.0, max(6.8, len(ticks) * 0.85))))
        positions = ax.get_xticks()
        original = [t.get_text() for t in ticks]

        def _wrap_tick(t: str) -> str:
            name, sep, count = t.rpartition("\n")
            if not sep:
                name, count = t, ""
            lines = _wrap_cjk_aware(name, 14)
            return ("\n".join(lines) + sep + count) if len(lines) <= 3 else t

        for angle, wrapped, fs_tick in (
            (0, False, 8.5), (0, True, 8.5), (30, False, 8.5), (55, False, 8.2),
            (90, False, 8.0), (90, True, 7.2), (90, False, 6.6), (90, False, 6.2),
        ):
            ax.set_xticks(positions)
            ticks = ax.set_xticklabels([_wrap_tick(t) for t in original] if wrapped else original, fontsize=fs_tick)
            for label in ticks:
                label.set_rotation(angle)
                label.set_ha("right" if angle and angle != 90 else "center")
                label.set_rotation_mode("default")
                label.set_va("top")
            fig.tight_layout(pad=1.08)
            fig.canvas.draw()
            rects = [t.get_window_extent(fig.canvas.get_renderer()) for t in ticks]
            if (
                rects
                and all(fig.bbox.contains(*xy) for r in rects for xy in r.get_points())
                and all(r.y1 < ax.bbox.y0 for r in rects)
                and ax.bbox.height > fig.bbox.height * 0.32
                and not any(r.expanded(1.02, 1.0).overlaps(q) for j, r in enumerate(rects) for q in rects[:j])
            ):
                meta["tick_layout"] = {
                    "angle": angle, "wrapped": wrapped, "fontsize": fs_tick,
                    "checked": len(ticks), "overlap": False,
                    "clearance_px": round(float(min(ax.bbox.y0 - r.y1 for r in rects)), 2),
                }
                break
        else:
            raise ValueError("Category labels overlap or extend outside canvas. Split the panel or use approved shorter labels.")
    else:
        fig.tight_layout(pad=1.08)
        fig.canvas.draw()
        if ctype in ("line", "scatter", "histogram"):
            xt = [t for t in ax.get_xticklabels() if t.get_visible() and t.get_text().strip()]
            rects = [t.get_window_extent(fig.canvas.get_renderer()) for t in xt]
            if any(r.expanded(1.02, 1.0).overlaps(q) for j, r in enumerate(rects) for q in rects[:j]):
                for label in xt:
                    label.set_rotation(35)
                    label.set_ha("right")
                fig.tight_layout(pad=1.08)
                fig.canvas.draw()

    # 5. Dynamic canvas-fit pass so tightbbox sits comfortably inside fig.bbox before saving
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    tb = fig.get_tightbbox(renderer)
    if tb is not None:
        over_w = max(0.0, tb.x1 - fig.bbox.x1) + max(0.0, fig.bbox.x0 - tb.x0)
        over_h = max(0.0, tb.y1 - fig.bbox.y1) + max(0.0, fig.bbox.y0 - tb.y0)
        if over_w > 4.0 or over_h > 4.0:
            new_w = min(20.0, fig.get_figwidth() + (over_w + 24.0) / dpi)
            new_h = min(16.0, fig.get_figheight() + (over_h + 24.0) / dpi)
            fig.set_size_inches(new_w, new_h, forward=True)
            try:
                fig.tight_layout(pad=1.08)
            except Exception:
                pass
            fig.canvas.draw()

    return {
        "measurer": measurer,
        "title_lines": len(title_lines),
        "has_subtitle": bool(raw_subtitle),
        "legend_wrapped": legend_wrapped,
        "top_legend": top_leg,
        "subtitle_artist": subtitle_artist,
        "stats_artist": stats_artist,
    }


def _audit_rendered_figure(
    fig: Any,
    ax: Any,
    png_p: pathlib.Path,
    svg_p: pathlib.Path,
    layout_info: dict[str, Any],
) -> dict[str, Any]:
    """Post-render audit: text-box collision check, SVG XML integrity, and exported PNG border ink audit."""
    renderer = fig.canvas.get_renderer()
    named_boxes: list[tuple[str, tuple[float, float, float, float]]] = []

    def _add_box(name: str, artist: Any) -> None:
        if artist is None:
            return
        try:
            if hasattr(artist, "get_visible") and not artist.get_visible():
                return
            if hasattr(artist, "get_text") and not str(artist.get_text() or "").strip():
                return
            bb = artist.get_window_extent(renderer)
            if bb is not None and bb.width > 0 and bb.height > 0:
                named_boxes.append((name, (float(bb.x0), float(bb.y0), float(bb.x1), float(bb.y1))))
        except Exception:
            pass

    _add_box("title", ax.title)
    _add_box("subtitle", layout_info.get("subtitle_artist"))
    _add_box("xlabel", ax.xaxis.label)
    _add_box("ylabel", ax.yaxis.label)
    _add_box("legend", ax.get_legend())
    _add_box("stats_box", layout_info.get("stats_artist"))

    xt_boxes = []
    for idx, t in enumerate(ax.get_xticklabels()):
        if t.get_visible() and t.get_text().strip():
            bb = t.get_window_extent(renderer)
            if bb.width > 0 and bb.height > 0:
                xt_boxes.append((f"xtick_{idx}", (float(bb.x0), float(bb.y0), float(bb.x1), float(bb.y1))))
    yt_boxes = []
    for idx, t in enumerate(ax.get_yticklabels()):
        if t.get_visible() and t.get_text().strip():
            bb = t.get_window_extent(renderer)
            if bb.width > 0 and bb.height > 0:
                yt_boxes.append((f"ytick_{idx}", (float(bb.x0), float(bb.y0), float(bb.x1), float(bb.y1))))

    collision_pairs: list[list[str]] = []
    for i in range(len(named_boxes)):
        n1, b1 = named_boxes[i]
        for j in range(i + 1, len(named_boxes)):
            n2, b2 = named_boxes[j]
            if _boxes_collide(b1, b2, tol=1.5):
                collision_pairs.append([n1, n2])
    for i in range(len(xt_boxes)):
        for j in range(i + 1, len(xt_boxes)):
            if _boxes_collide(xt_boxes[i][1], xt_boxes[j][1], tol=1.0):
                collision_pairs.append([xt_boxes[i][0], xt_boxes[j][0]])
    for i in range(len(yt_boxes)):
        for j in range(i + 1, len(yt_boxes)):
            if _boxes_collide(yt_boxes[i][1], yt_boxes[j][1], tol=1.0):
                collision_pairs.append([yt_boxes[i][0], yt_boxes[j][0]])
    for nm, b1 in named_boxes:
        if nm == "xlabel":
            for tn, tb in xt_boxes:
                if _boxes_collide(b1, tb, tol=1.5):
                    collision_pairs.append([nm, tn])
        elif nm == "ylabel":
            for tn, tb in yt_boxes:
                if _boxes_collide(b1, tb, tol=1.5):
                    collision_pairs.append([nm, tn])

    svg_valid = False
    if svg_p.is_file():
        try:
            root = ET.fromstring(svg_p.read_text(encoding="utf-8"))
            vb = str(root.get("viewBox") or "").split()
            svg_valid = (len(vb) == 4 and all(math.isfinite(float(v)) for v in vb) and float(vb[2]) > 0 and float(vb[3]) > 0)
        except Exception:
            svg_valid = False

    border_ink = 0
    off_canvas_ink = 0
    margins_px = {"left": 0, "top": 0, "right": 0, "bottom": 0}
    canvas_size_px = [0, 0]
    min_margin_px = 0
    pil_checked = False
    pil = try_import_optional("PIL.Image")
    if pil is not None and png_p.is_file():
        try:
            from PIL import Image, ImageChops  # type: ignore
            with Image.open(png_p) as im_raw:
                rgba = im_raw.convert("RGBA")
                w, h = rgba.size
                canvas_size_px = [w, h]
                px = rgba.load()
                def _is_ink(c: tuple[int, int, int, int]) -> bool:
                    return c[3] > 0 and (255 - c[0] > 12 or 255 - c[1] > 12 or 255 - c[2] > 12)
                for x in range(w):
                    if _is_ink(px[x, 0]):
                        border_ink += 1
                    if h > 1 and _is_ink(px[x, h - 1]):
                        border_ink += 1
                for y in range(1, max(1, h - 1)):
                    if _is_ink(px[0, y]):
                        border_ink += 1
                    if w > 1 and _is_ink(px[w - 1, y]):
                        border_ink += 1
                bg = Image.new("RGB", (w, h), (255, 255, 255))
                diff = ImageChops.difference(rgba.convert("RGB"), bg).convert("L")
                mask = diff.point(lambda v: 255 if v > 12 else 0)
                bb = mask.getbbox()
                if bb is not None:
                    margins_px = {"left": int(bb[0]), "top": int(bb[1]), "right": int(w - bb[2]), "bottom": int(h - bb[3])}
                    min_margin_px = min(margins_px.values())
                off_canvas_ink = border_ink
                pil_checked = True
        except Exception:
            pass

    return {
        "measurer": layout_info.get("measurer", "matplotlib_renderer"),
        "passed": bool(border_ink == 0 and off_canvas_ink == 0 and len(collision_pairs) == 0 and svg_valid),
        "off_canvas_ink_pixels": off_canvas_ink,
        "border_ink_pixels": border_ink,
        "label_collisions": len(collision_pairs),
        "collision_pairs": collision_pairs[:10],
        "min_margin_px": min_margin_px,
        "margins_px": margins_px,
        "canvas_size_px": canvas_size_px,
        "pil_border_audited": pil_checked,
        "title_lines": layout_info.get("title_lines", 1),
        "has_subtitle": layout_info.get("has_subtitle", False),
        "legend_wrapped": layout_info.get("legend_wrapped", False),
        "svg_valid": svg_valid,
    }


def _render_chart(chart: dict[str, Any], rows: list[dict[str, Any]], output_dir: pathlib.Path) -> dict[str, Any]:
    basename = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(chart.get("basename") or chart.get("chart_id") or "figure"))
    svg_p = output_dir / f"{basename}.svg"
    png_p = output_dir / f"{basename}.png"
    pdf_p = output_dir / f"{basename}.pdf"

    fig=None
    meta: dict[str, Any] = {}
    stats_artist = None
    def fail(msg):return {"exported":[],"plotted_points":0,"backend":"failed","error":msg}
    kind=chart.get("chart_type","")
    edef_req = _resolve_error_mode(chart)
    required={"line":["x_col","y_col"],"scatter":["x_col","y_col"],"box":["y_col"],"violin":["y_col"],"bar_with_error":["y_col"],"point_summary":["y_col"]}
    if kind not in VALID_CHART_TYPES or kind=="passthrough":return fail("Unsupported chart")
    if any(not chart.get(k) for k in required.get(kind,[])):return fail("Missing axis mapping")
    if not rows or any(chart.get(k) and chart[k] not in rows[0] for k in ["x_col","y_col","group_col"]):
        return fail("Missing input column or empty table")
    if kind=="histogram" and (chart.get("group_col") or bool(chart.get("x_col"))==bool(chart.get("y_col"))):
        return fail("Supply one histogram variable. Split grouped data into separate panels.")
    if kind not in ("bar_with_error","point_summary","line","box","violin") and edef_req!="none":
        return fail("Error bars supported for bar_with_error, point_summary, line (with replicates), box/violin (iqr)")
    if kind in ("box","violin") and edef_req not in ("none","iqr"):
        return fail("Box/violin charts only accept error_bar_definition='iqr' or 'none'")
    
    mpl = try_import_optional("matplotlib")
    if mpl is None:
        if chart.get("group_col") or chart.get("chart_type") not in ("scatter","histogram"):
            return {"exported":[],"plotted_points":0,"backend":"failed","error":"matplotlib required"}
        return _render_pure_svg_fallback(chart, rows, svg_p)

    try:
        mpl.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore

        plt.rcParams["svg.fonttype"] = "none"
        plt.rcParams["pdf.fonttype"] = 42
        plt.rcParams["axes.spines.top"] = False
        plt.rcParams["axes.spines.right"] = False

        ctype = str(chart.get("chart_type") or "scatter").lower()
        xcol, ycol, gcol = str(chart.get("x_col") or ""), str(chart.get("y_col") or ""), str(chart.get("group_col") or "")
        from matplotlib import font_manager
        tags="".join(str(chart.get(k) or "") for k in ("title","subtitle","x_label","y_label"))+xcol+ycol+gcol+"".join(str(v) for v in chart.get("columns",[]))
        for fld in {gcol, xcol if ctype in ("bar_with_error","point_summary","box","violin","line") else ""}:
            if fld and fld in rows[0]:tags+="".join({str(r.get(fld,"")) for r in rows})
        if re.search(r"[\u3400-\u9fff]",tags):
            names={f.name for f in font_manager.fontManager.ttflist}
            family=next((s for s in ("Noto Sans CJK SC","Noto Serif CJK SC","Microsoft YaHei","SimHei","SimSun","WenQuanYi Zen Hei","WenQuanYi Micro Hei","Droid Sans Fallback","PingFang SC") if s in names),None)
            if not family:raise ValueError("Install a CJK font before rendering Chinese text")
            plt.rcParams["font.family"]=[family,"DejaVu Sans"]
        else:plt.rcParams["font.family"]=["DejaVu Sans"]
        mpl.rcParams["svg.hashsalt"]="research-v2"
        plt.rcParams["text.parse_math"]=False
        fig, ax = plt.subplots(figsize=(6.8, 4.4), dpi=300)
        plotted = 0

        if ctype == "scatter" and xcol and ycol:
            by_g: dict[str, tuple[list[float], list[float]]] = {}
            all_xs: list[float] = []
            all_ys: list[float] = []
            for r in rows:
                xv, yv = _to_float(r.get(xcol)), _to_float(r.get(ycol))
                if xv is not None and yv is not None:
                    g = str(r.get(gcol, "All")) if gcol else "All"
                    by_g.setdefault(g, ([], []))
                    by_g[g][0].append(xv)
                    by_g[g][1].append(yv)
                    all_xs.append(xv)
                    all_ys.append(yv)
                    plotted += 1
            stat_notes: list[str] = []
            meta["plot_data"] = []
            for i, (g, (xs, ys)) in enumerate(sorted(by_g.items())):
                col_c = OKABE_ITO[i % len(OKABE_ITO)]
                ax.scatter(xs, ys, label=f"{g} (n={len(xs)})", color=col_c, marker=MARKERS[i % len(MARKERS)], alpha=0.78, s=26, edgecolors="white", linewidths=0.4)
                mx, my = statistics.fmean(xs), statistics.fmean(ys)
                sxx = sum((a - mx) ** 2 for a in xs)
                syy = sum((b - my) ** 2 for b in ys)
                r_val = (sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / math.sqrt(sxx * syy)) if (sxx > 0 and syy > 0) else None
                rho_val = _spearman_r(xs, ys) if (len(xs) >= 3 and sxx > 0 and syy > 0) else None
                r2 = (r_val * r_val) if r_val is not None else None
                p_val = _t_sf_two_sided_approx(r_val * math.sqrt((len(xs) - 2) / max(1e-15, 1.0 - r2)), len(xs) - 2) if (r_val is not None and r2 is not None and len(xs) > 2) else None
                meta["plot_data"].append({
                    "group": g, "n": len(xs), "x_mean": round(mx, 4), "y_mean": round(my, 4),
                    "pearson_r": round(r_val, 4) if r_val is not None else None,
                    "spearman_rho": round(rho_val, 4) if rho_val is not None else None,
                    "r2": round(r2, 4) if r2 is not None else None, "p_value": p_val,
                })
                if chart.get("show_trendline") and len(xs) >= 3 and sxx > 0 and syy > 0 and r_val is not None and r2 is not None and rho_val is not None and p_val is not None:
                    slope = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / sxx
                    intercept = my - slope * mx
                    xlo, xhi = min(xs), max(xs)
                    grid_x = [xlo + (xhi - xlo) * k / 40.0 for k in range(41)]
                    grid_y = [slope * gx + intercept for gx in grid_x]
                    ax.plot(grid_x, grid_y, color=col_c, linestyle="--", linewidth=1.4, alpha=0.9)
                    if len(xs) >= 4:
                        sse = sum((b - (slope * a + intercept)) ** 2 for a, b in zip(xs, ys))
                        s_err = math.sqrt(max(0.0, sse / (len(xs) - 2)))
                        tc = _t_crit_95(len(xs) - 2)
                        band = [tc * s_err * math.sqrt(1.0 / len(xs) + ((gx - mx) ** 2) / sxx) for gx in grid_x]
                        ax.fill_between(grid_x, [gy - bd for gy, bd in zip(grid_y, band)], [gy + bd for gy, bd in zip(grid_y, band)], color=col_c, alpha=0.14, linewidth=0)
                    meta.setdefault("trendlines", []).append({
                        "group": g, "slope": round(slope, 6), "intercept": round(intercept, 6),
                        "pearson_r": round(r_val, 4), "spearman_rho": round(rho_val, 4), "r2": round(r2, 4), "p_value": p_val, "n": len(xs),
                    })
                    prefix = f"{g} (n={len(xs)}): " if len(by_g) > 1 else f"n={len(xs)}: "
                    stat_notes.append(f"{prefix}r={r_val:.3f}, \u03c1={rho_val:.3f}, R\u00b2={r2:.3f}, p={p_val:.2g}")
            if chart.get("log_x") and all_xs and min(all_xs) > 0:
                ax.set_xscale("log")
            if chart.get("log_y") and all_ys and min(all_ys) > 0:
                ax.set_yscale("log")
            xl_c, yl_c = ax.get_xlim(), ax.get_ylim()
            st_loc = ""
            if stat_notes and len(stat_notes) <= 3:
                st_loc = _pick_clear_corner(all_xs, all_ys, xl_c, yl_c, ("upper left", "upper right", "lower right", "lower left"))
                tx, ty, ha, va = {"upper left": (0.02, 0.97, "left", "top"), "upper right": (0.98, 0.97, "right", "top"), "lower left": (0.02, 0.04, "left", "bottom"), "lower right": (0.98, 0.04, "right", "bottom")}[st_loc]
                stats_artist = ax.text(tx, ty, "\n".join(stat_notes), transform=ax.transAxes, va=va, ha=ha, fontsize=7.5,
                                       bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "edgecolor": "#CBD5E1", "alpha": 0.9})
            if len(by_g) > 1:
                leg_loc = _pick_clear_corner(all_xs, all_ys, xl_c, yl_c, ("lower right", "upper right", "lower left", "upper left"), exclude=st_loc)
                ax.legend(frameon=False, fontsize=8.5, loc=leg_loc)
        elif ctype in ("box", "violin") and ycol:
            grouped_2way = bool(xcol and gcol and xcol != gcol)
            if grouped_2way:
                by_xg: dict[tuple[str, str], list[float]] = {}
                xs_set, gs_set = [], []
                for r in rows:
                    yv = _to_float(r.get(ycol))
                    xv_s, gv_s = str(r.get(xcol, "")).strip(), str(r.get(gcol, "")).strip()
                    if yv is not None and xv_s and gv_s:
                        by_xg.setdefault((xv_s, gv_s), []).append(yv)
                        if xv_s not in xs_set: xs_set.append(xv_s)
                        if gv_s not in gs_set: gs_set.append(gv_s)
                        plotted += 1
                x_labels = _smart_sort_labels(xs_set)
                g_labels = _resolve_group_order(chart, gs_set)
                width = 0.72 / max(1, len(g_labels))
                meta["plot_data"] = []
                for gi, gl in enumerate(g_labels):
                    offset = (gi - (len(g_labels) - 1) / 2.0) * width
                    pos_list, dat_list = [], []
                    for xi, xl in enumerate(x_labels):
                        vs = by_xg.get((xl, gl), [])
                        if vs:
                            pos_list.append(xi + offset)
                            dat_list.append(vs)
                            q1, q2, q3 = statistics.quantiles(vs, n=4, method="inclusive") if len(vs) >= 2 else (vs[0], vs[0], vs[0])
                            meta["plot_data"].append({"x": xl, "group": gl, "n": len(vs), "median": q2, "q1": q1, "q3": q3})
                    if dat_list:
                        bp = ax.boxplot(dat_list, positions=pos_list, widths=width * 0.82, patch_artist=True, manage_ticks=False)
                        col_c = OKABE_ITO[gi % len(OKABE_ITO)]
                        for patch in bp["boxes"]:
                            patch.set_facecolor(col_c)
                            patch.set_alpha(0.68)
                        ax.plot([], [], color=col_c, linewidth=6, alpha=0.68, label=gl)
                ax.set_xticks(range(len(x_labels)))
                ax.set_xticklabels([f"{xl}\n(n={sum(len(by_xg.get((xl, g), [])) for g in g_labels)})" for xl in x_labels], fontsize=8.5)
                if len(g_labels) > 3 or len(x_labels) > 6:
                    ax.legend(frameon=False, fontsize=8.2, title=gcol, loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=min(5, len(g_labels)))
                    meta["_top_legend"] = True
                else:
                    ax.legend(frameon=False, fontsize=8.5, title=gcol)
            else:
                by_g_v: dict[str, list[float]] = {}
                for r in rows:
                    yv = _to_float(r.get(ycol))
                    if yv is not None:
                        g = str(r.get(gcol or xcol, "All")) if (gcol or xcol) else "All"
                        by_g_v.setdefault(g, []).append(yv)
                labels = _resolve_group_order(chart, list(by_g_v.keys()))
                plotted = sum(len(by_g_v[k]) for k in labels)
                data = [by_g_v[k] for k in labels]
                meta["plot_data"] = []
                for k in labels:
                    vs = by_g_v[k]
                    q1, q2, q3 = statistics.quantiles(vs, n=4, method="inclusive") if len(vs) >= 2 else (vs[0], vs[0], vs[0])
                    meta["plot_data"].append({"group": k, "n": len(vs), "mean": statistics.fmean(vs), "sd": statistics.stdev(vs) if len(vs) > 1 else 0.0, "median": q2, "q1": q1, "q3": q3})
                if ctype == "violin":
                    kde_d, kde_p, kde_i = [], [], []
                    for j_i, k in enumerate(labels):
                        vs = by_g_v[k]
                        if len(vs) >= 2 and min(vs) < max(vs):
                            kde_d.append(vs); kde_p.append(j_i + 1); kde_i.append(j_i)
                    if kde_d:
                        vp = ax.violinplot(kde_d, positions=kde_p, showmeans=False, showmedians=False, showextrema=False)
                        for body, oi in zip(vp["bodies"], kde_i):
                            body.set_facecolor(OKABE_ITO[oi % len(OKABE_ITO)])
                            body.set_edgecolor("#0F172A")
                            body.set_alpha(0.65)
                            body.set_zorder(2)
                    if chart.get("show_points"):
                        for j, k in enumerate(labels, 1):
                            vs = sorted(by_g_v[k])
                            ax.scatter([j + 0.20 * ((z * 0.618034) % 1 - 0.5) for z in range(len(vs))], vs, s=13, facecolor="white", edgecolor="#1b2736", linewidth=0.6, alpha=0.68, zorder=3)
                    for j, k in enumerate(labels, 1):
                        vs = by_g_v[k]
                        q1, q2, q3 = statistics.quantiles(vs, n=4, method="inclusive") if len(vs) >= 2 else (vs[0], vs[0], vs[0])
                        if q3 > q1:
                            ax.vlines(j, q1, q3, color="#0F172A", linewidth=3.4, zorder=5)
                        else:
                            ax.hlines(q2, j - 0.16, j + 0.16, color="#0F172A", linewidth=2.0, zorder=5)
                        ax.scatter([j], [q2], color="white", edgecolor="#0F172A", linewidth=1.1, s=34, marker="D", zorder=6)
                    ax.set_xticks(range(1, len(labels) + 1))
                    ax.set_xticklabels([f"{k}\n(n={len(by_g_v[k])})" for k in labels], fontsize=8.5)
                else:
                    try:
                        bp = ax.boxplot(data, tick_labels=[f"{k}\n(n={len(by_g_v[k])})" for k in labels], patch_artist=True)
                    except TypeError:
                        bp = ax.boxplot(data, labels=[f"{k}\n(n={len(by_g_v[k])})" for k in labels], patch_artist=True)
                    for i, patch in enumerate(bp["boxes"]):
                        patch.set_facecolor(OKABE_ITO[i % len(OKABE_ITO)])
                        patch.set_alpha(0.65)
                    if chart.get("show_points"):
                        for j, k in enumerate(labels, 1):
                            vs = sorted(by_g_v[k])
                            ax.scatter([j + 0.22 * ((z * 0.618034) % 1 - 0.5) for z in range(len(vs))], vs, s=14, facecolor="white", edgecolor="#1b2736", linewidth=0.65, alpha=0.75, zorder=4)
                all_bv = [v for k in labels for v in by_g_v[k]]
                gstats = _compute_group_omnibus_and_posthoc(labels, by_g_v)
                if gstats:
                    meta["group_stats"] = gstats
                    if chart.get("annotate_stats", True) and 2 <= len(labels) <= 4 and all_bv:
                        _draw_sig_brackets(ax, labels, gstats, max(all_bv), min(all_bv), zero_base=False, x_pos=[float(j) for j in range(1, len(labels) + 1)])
        elif ctype in ("bar_with_error", "point_summary") and ycol:
            edef = edef_req
            if edef not in VALID_ERROR_DEFS:
                raise ValueError("Undefined uncertainty measure")
            is_bar = (ctype == "bar_with_error")
            grouped_2way = bool(xcol and gcol and xcol != gcol)
            miss_toks = (chart.get("missing_tokens_by_column") or {}).get(ycol)
            meta["plot_data"] = []
            meta["error_bar_ledger"] = []
            if grouped_2way:
                by_xg_b: dict[tuple[str, str], list[float]] = {}
                present_xg: dict[tuple[str, str], int] = {}
                xs_set, gs_set = [], []
                for r in rows:
                    xv_s, gv_s = str(r.get(xcol, "") or "").strip(), str(r.get(gcol, "") or "").strip()
                    if not xv_s or not gv_s:
                        continue
                    key = (xv_s, gv_s)
                    present_xg[key] = present_xg.get(key, 0) + 1
                    if xv_s not in xs_set:
                        xs_set.append(xv_s)
                    if gv_s not in gs_set:
                        gs_set.append(gv_s)
                    yv = _parse_value(r.get(ycol), miss_toks)
                    if yv is not None:
                        by_xg_b.setdefault(key, []).append(yv)
                        plotted += 1
                def _order_axis(vals: list[str], explicit_order: Any, axis_idx: int) -> list[str]:
                    if isinstance(explicit_order, list):
                        keep = {pair[axis_idx] for pair in by_xg_b} | {str(v).strip() for v in explicit_order}
                        vals = [v for v in vals if v in keep]
                    return _resolve_group_order({"group_order": explicit_order}, vals)
                x_labels = _order_axis(xs_set, chart.get("x_order"), 0)
                g_labels = _order_axis(gs_set, chart.get("group_order"), 1)
                width = 0.78 / max(1, len(g_labels))
                total_combos = len(x_labels) * len(g_labels)
                if is_bar:
                    ax.axhline(0, color="#45556A", linewidth=0.9)
                    ax.set_axisbelow(True)
                for gi, gl in enumerate(g_labels):
                    offset = (gi - (len(g_labels) - 1) / 2.0) * width
                    xs_pos, centers = [], []
                    e_xs, e_ys, e_vals = [], [], []
                    col_c = OKABE_ITO[gi % len(OKABE_ITO)]
                    for xi, xl in enumerate(x_labels):
                        vs = by_xg_b.get((xl, gl), [])
                        if not vs:
                            src_cnt = present_xg.get((xl, gl), 0)
                            meta.setdefault("empty_cells", []).append({
                                "x": xl, "group": gl, "n": 0, "source_rows": src_cnt,
                                "reason": "no_valid_value" if src_cnt else "unobserved",
                            })
                            if is_bar:
                                if total_combos <= 36:
                                    ax.annotate("NA", (xi + offset, 0), xytext=(0, 3), textcoords="offset points",
                                                ha="center", va="bottom", fontsize=7, color="#475569", annotation_clip=False)
                                else:
                                    meta["gap_labels_omitted"] = True
                            continue
                        es = _compute_error_summary(vs, edef)
                        xs_pos.append(xi + offset)
                        centers.append(es["estimate"])
                        if es["state"] in ("drawn", "zero_dispersion") and es["error"] is not None:
                            e_xs.append(xi + offset)
                            e_ys.append(es["estimate"])
                            e_vals.append(es["error"])
                        if chart.get("show_points"):
                            ax.scatter([xi + offset + (width * 0.35) * ((z * 0.618034) % 1 - 0.5) for z in range(len(vs))],
                                       sorted(vs), s=14, marker=MARKERS[gi % len(MARKERS)], facecolor="white",
                                       edgecolor="#1b2736", linewidth=0.6, zorder=4)
                        meta["plot_data"].append({"x": xl, "group": gl, **es})
                        if edef != "none":
                            meta["error_bar_ledger"].append({
                                "x": xl, "group": gl, "n": es["n"], "mean": es["mean"],
                                "err_low": es["err_low"], "err_high": es["err_high"],
                                "error_mode": edef, "state": es["state"], "note": es["note"],
                            })
                    if is_bar:
                        ax.bar(xs_pos, centers, width=width * 0.9, color=col_c,
                               hatch=HATCHES[gi % len(HATCHES)], edgecolor="#0F172A", linewidth=0.75, label=gl)
                    elif xs_pos:
                        ax.scatter(xs_pos, centers, s=46, color=col_c, marker=MARKERS[gi % len(MARKERS)],
                                   edgecolor="#0F172A", linewidth=0.8, zorder=5, label=gl)
                    if e_xs:
                        yerr_arg = list(zip(*e_vals)) if edef == "iqr" else e_vals
                        ax.errorbar(e_xs, e_ys, yerr=yerr_arg, fmt="none", ecolor="#0F172A", elinewidth=1.15, capsize=3.0, zorder=4)
                ax.set_xticks(range(len(x_labels)))
                ax.set_xticklabels([f"{xl}\n(n={sum(len(by_xg_b.get((xl, g), [])) for g in g_labels)})" for xl in x_labels], fontsize=8.5)
                if len(g_labels) > 3 or len(x_labels) > 6:
                    ax.legend(frameon=False, fontsize=8.2, title=gcol, loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=min(5, len(g_labels)))
                    meta["_top_legend"] = True
                else:
                    ax.legend(frameon=False, fontsize=8.5, title=gcol)
                if is_bar:
                    low, high = ax.get_ylim()
                    ax.set_ylim(min(0, low), max(0, high))
            else:
                by_g_v = {}
                for r in rows:
                    yv = _parse_value(r.get(ycol), miss_toks)
                    if yv is not None:
                        g = str(r.get(gcol or xcol, "All")) if (gcol or xcol) else "All"
                        by_g_v.setdefault(g, []).append(yv)
                labels = _resolve_group_order(chart, list(by_g_v.keys()))
                plotted = sum(len(by_g_v[k]) for k in labels)
                centers = []
                e_xs, e_ys, e_vals = [], [], []
                for idx_k, k in enumerate(labels):
                    vs = by_g_v[k]
                    es = _compute_error_summary(vs, edef)
                    centers.append(es["estimate"])
                    if es["state"] in ("drawn", "zero_dispersion") and es["error"] is not None:
                        e_xs.append(idx_k)
                        e_ys.append(es["estimate"])
                        e_vals.append(es["error"])
                    meta["plot_data"].append({
                        "group": k, "center": "median" if edef == "iqr" else "mean", **es,
                    })
                    if edef != "none":
                        meta["error_bar_ledger"].append({
                            "group": k, "n": es["n"], "mean": es["mean"],
                            "err_low": es["err_low"], "err_high": es["err_high"],
                            "error_mode": edef, "state": es["state"], "note": es["note"],
                        })
                xs_idx = list(range(len(labels)))
                if is_bar:
                    ax.axhline(0, color="#45556A", linewidth=0.9)
                    ax.set_axisbelow(True)
                    ax.bar(xs_idx, centers, color=[OKABE_ITO[i % len(OKABE_ITO)] for i in xs_idx], edgecolor="#0F172A", linewidth=0.8)
                else:
                    for i, cx in enumerate(xs_idx):
                        ax.scatter([cx], [centers[i]], s=54, color=OKABE_ITO[i % len(OKABE_ITO)],
                                   marker=MARKERS[i % len(MARKERS)], edgecolor="#0F172A", linewidth=0.85, zorder=5)
                if e_xs:
                    yerr_arg = list(zip(*e_vals)) if edef == "iqr" else e_vals
                    ax.errorbar(e_xs, e_ys, yerr=yerr_arg, fmt="none", ecolor="#0F172A", elinewidth=1.2, capsize=4.0, zorder=4)
                ax.set_xticks(xs_idx)
                ax.set_xticklabels([f"{k}\n(n={len(by_g_v[k])})" for k in labels], fontsize=8.5)
                if chart.get("show_points"):
                    for j, k in enumerate(labels):
                        vs = sorted(by_g_v[k])
                        ax.scatter([j + 0.24 * ((z * 0.618034) % 1 - 0.5) for z in range(len(vs))], vs, s=18, facecolor="white", edgecolor="#1b2736", linewidth=0.8, zorder=4)
                low, high = ax.get_ylim()
                if is_bar:
                    ax.set_ylim(min(0, low), max(0, high))
                gstats = _compute_group_omnibus_and_posthoc(labels, by_g_v)
                if gstats:
                    meta["group_stats"] = gstats
                    if chart.get("annotate_stats", True) and 2 <= len(labels) <= 4:
                        hi_vals = [pd["err_high"] if pd["err_high"] is not None else pd["estimate"] for pd in meta["plot_data"]]
                        d_max = max(hi_vals) if hi_vals else high
                        lo_vals = [pd["err_low"] if pd["err_low"] is not None else pd["estimate"] for pd in meta["plot_data"]]
                        d_min = min(0.0, low) if is_bar else min(lo_vals, default=low)
                        _draw_sig_brackets(ax, labels, gstats, d_max, d_min, zero_base=is_bar, x_pos=[float(i) for i in xs_idx])
        elif ctype == "line" and xcol and ycol:
            curves: dict[str, dict[float, list[float | None]]] = {}
            meta["plot_data"] = []
            meta["error_bar_ledger"] = []
            edef = edef_req
            miss_toks = (chart.get("missing_tokens_by_column") or {}).get(ycol)
            has_num_x = any(_to_float(row.get(xcol)) is not None for row in rows)
            x_tick_labels: list[str] = []
            x_label_map: dict[float, str] = {}
            if has_num_x:
                for row in rows:
                    x, y = _to_float(row.get(xcol)), _parse_value(row.get(ycol), miss_toks)
                    if x is None:
                        continue
                    group = str(row[gcol]) if gcol and row[gcol] not in (None, "") else ("(missing)" if gcol else "All")
                    curves.setdefault(group, {}).setdefault(x, []).append(y)
            else:
                raw_xs = [str(row.get(xcol, "")).strip() for row in rows if row.get(xcol) not in (None, "") and str(row.get(xcol, "")).strip()]
                uniq_x = list(dict.fromkeys(raw_xs))
                ordered_x = _smart_sort_labels(uniq_x) if (uniq_x and all(_parse_date_ord(u) is not None for u in uniq_x)) else uniq_x
                x_idx_m = {lbl: float(idx) for idx, lbl in enumerate(ordered_x)}
                x_tick_labels = ordered_x
                x_label_map = {float(idx): lbl for idx, lbl in enumerate(ordered_x)}
                for row in rows:
                    xr = str(row.get(xcol, "")).strip()
                    if not xr or xr not in x_idx_m:
                        continue
                    group = str(row[gcol]) if gcol and row[gcol] not in (None, "") else ("(missing)" if gcol else "All")
                    curves.setdefault(group, {}).setdefault(x_idx_m[xr], []).append(_parse_value(row.get(ycol), miss_toks))
            all_lx, all_ly = [], []
            for i, (group, buckets) in enumerate(sorted(curves.items())):
                pts = []
                band_lo, band_hi, band_x = [], [], []
                bar_ex, bar_ey, bar_elo, bar_ehi = [], [], [], []
                valid_band = 0
                grp_n = 0
                for x, raw in sorted(buckets.items()):
                    vs = [v for v in raw if v is not None]
                    grp_n += len(vs)
                    if len(vs) > 1 and chart.get("replicates") not in ("mean", "median"):
                        raise ValueError(f"Repeated x={x_label_map.get(x, x)} in {group}. Set replicates to mean/median or group by trajectory.")
                    y = None
                    lo_b = hi_b = None
                    es: dict[str, Any] | None = None
                    if vs:
                        es = _compute_error_summary(vs, edef)
                        y = statistics.median(vs) if (chart.get("replicates") == "median" or edef == "iqr") else es["mean"]
                        if edef != "none" and es["state"] in ("drawn", "zero_dispersion") and es["err_low"] is not None and es["err_high"] is not None:
                            lo_b, hi_b = es["err_low"], es["err_high"]
                            bar_ex.append(x); bar_ey.append(y); bar_elo.append(max(0.0, y - lo_b)); bar_ehi.append(max(0.0, hi_b - y))
                        if edef != "none":
                            meta["error_bar_ledger"].append({
                                "group": group, "x": x_label_map.get(x, x), "n": es["n"], "mean": es["mean"],
                                "err_low": es["err_low"], "err_high": es["err_high"],
                                "error_mode": edef, "state": es["state"], "note": es["note"],
                            })
                    meta["plot_data"].append({
                        "group": group, "x": x_label_map.get(x, x), "y": y,
                        "mean": es["mean"] if es else None, "n": len(vs), "missing": len(raw) - len(vs),
                        "ribbon_lo": lo_b, "ribbon_hi": hi_b,
                        "err_low": lo_b, "err_high": hi_b,
                        "error_mode": edef, "state": es["state"] if es else "empty",
                        "note": es["note"] if es else "no valid observations",
                    })
                    plotted += int(y is not None)
                    pts.append((x, y if y is not None else math.nan))
                    if y is not None:
                        all_lx.append(x); all_ly.append(y)
                    band_x.append(x)
                    if lo_b is not None and hi_b is not None:
                        band_lo.append(lo_b); band_hi.append(hi_b); valid_band += 1
                    else:
                        band_lo.append(math.nan); band_hi.append(math.nan)
                col_c = OKABE_ITO[i % len(OKABE_ITO)]
                lbl_g = f"{group} (n={grp_n})" if (gcol and grp_n > 0) else group
                ax.plot(*zip(*pts), label=lbl_g, linewidth=1.8, markersize=5.2, color=col_c,
                        linestyle=["-", "--", "-.", ":"][i % 4], marker=MARKERS[i % len(MARKERS)], markeredgecolor="white", markeredgewidth=0.5)
                if valid_band >= 2 and chart.get("error_style") != "bars":
                    ax.fill_between(band_x, band_lo, band_hi, color=col_c, alpha=0.16, linewidth=0)
                if bar_ex and (chart.get("error_style") == "bars" or valid_band == 1):
                    ax.errorbar(bar_ex, bar_ey, yerr=[bar_elo, bar_ehi], fmt="none", ecolor=col_c, elinewidth=1.1, capsize=3.0, zorder=4)
            if x_tick_labels:
                step = max(1, math.ceil(len(x_tick_labels) / 14))
                tpos = list(range(0, len(x_tick_labels), step))
                ax.set_xticks(tpos)
                ax.set_xticklabels([x_tick_labels[k] for k in tpos], rotation=35 if len(tpos) > 5 else 0, ha="right" if len(tpos) > 5 else "center", fontsize=8.2)
            elif chart.get("log_x") and all_lx and min(all_lx) > 0:
                ax.set_xscale("log")
            if chart.get("log_y") and all_ly and min(all_ly) > 0:
                ax.set_yscale("log")
            if gcol and curves:
                leg_loc = _pick_clear_corner(all_lx, all_ly, ax.get_xlim(), ax.get_ylim(), ("lower right", "upper left", "upper right", "lower left"))
                ax.legend(frameon=False, fontsize=8.5, loc=leg_loc)
        elif ctype == "heatmap_corr":
            miss_map = chart.get("missing_tokens_by_column") if isinstance(chart.get("missing_tokens_by_column"), dict) else {}
            num_cols = [c for c in (list(rows[0].keys()) if rows else []) if (not _ID_NAME_RE.match(c.strip())) and sum(1 for r in rows if _parse_value(r.get(c), miss_map.get(c)) is not None) >= max(2, len(rows) * 0.8)][:18]
            if chart.get("columns"):
                num_cols = list(chart["columns"])
            if not 2 <= len(num_cols) <= 18 or len(set(num_cols)) != len(num_cols) or set(num_cols) - set(rows[0]):
                raise ValueError("Choose 2 to 18 different numeric variables")
            counts: list[list[int]] = []
            reason_mat: list[list[str]] = []
            col_vals_cache = {c: [_parse_value(r.get(c), miss_map.get(c)) for r in rows] for c in num_cols}
            col_valid_n = {c: sum(1 for v in col_vals_cache[c] if v is not None) for c in num_cols}
            col_const = {c: (len({v for v in col_vals_cache[c] if v is not None}) <= 1 and col_valid_n[c] >= 2) for c in num_cols}
            n_v = len(num_cols)
            f_sz = 7.5 if n_v <= 10 else (6.3 if n_v <= 14 else 5.5)
            fig.set_size_inches(max(6.8, 1.9 + n_v * 0.76), max(5.8, 1.8 + n_v * 0.66))
            mat: list[list[float]] = []
            pair_rows: list[dict[str, Any]] = []
            for idx_i, c1 in enumerate(num_cols):
                row_c: list[float] = []
                counts.append([])
                reason_mat.append([])
                v1_list = col_vals_cache[c1]
                for idx_j, c2 in enumerate(num_cols):
                    v2_list = col_vals_cache[c2]
                    pairs = [(a, b) for a, b in zip(v1_list, v2_list) if a is not None and b is not None]
                    pair_n = len(pairs)
                    counts[-1].append(pair_n)
                    const_pair: list[str] = []
                    if pair_n < 3:
                        r_num = math.nan
                        pair_status = "not_computable"
                        pair_reason = "insufficient_n"
                    else:
                        xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
                        mx, my = statistics.fmean(xs), statistics.fmean(ys)
                        sxx = sum((a - mx) ** 2 for a in xs)
                        syy = sum((b - my) ** 2 for b in ys)
                        if sxx <= 0.0:
                            const_pair.append(c1)
                        if syy <= 0.0 and c2 not in const_pair:
                            const_pair.append(c2)
                        if const_pair:
                            r_num = math.nan
                            pair_status = "not_computable"
                            pair_reason = "constant_variable"
                        else:
                            num = sum((a - mx) * (b - my) for a, b in pairs)
                            r_num = max(-1.0, min(1.0, num / math.sqrt(sxx * syy)))
                            pair_status = "computed"
                            pair_reason = "ok"
                    row_c.append(r_num)
                    reason_mat[-1].append(pair_reason)
                    if idx_j > idx_i:
                        r_out = round(r_num, 4) if math.isfinite(r_num) else None
                        pair_rows.append({
                            "var1": c1, "var2": c2, "r": r_out, "pearson_r": r_out,
                            "pair_n": pair_n, "n": pair_n, "total_rows": len(rows),
                            "missing_pairs": len(rows) - pair_n,
                            "status": pair_status, "reason": pair_reason,
                            "constant_columns": const_pair,
                        })
                mat.append(row_c)
            meta.update(
                columns=num_cols,
                pair_counts=counts,
                correlations=[[round(v, 6) if math.isfinite(v) else None for v in a] for a in mat],
                plot_data=pair_rows,
                pairwise_n_ledger={
                    "columns": num_cols,
                    "total_rows": len(rows),
                    "column_valid_n": col_valid_n,
                    "constant_columns": [c for c in num_cols if col_const[c]],
                    "pair_counts_matrix": counts,
                    "reason_matrix": reason_mat,
                    "pairs": pair_rows,
                    "insufficient_n_pairs": [p for p in pair_rows if p["reason"] == "insufficient_n"],
                    "constant_variable_pairs": [p for p in pair_rows if p["reason"] == "constant_variable"],
                },
            )
            cmap = plt.get_cmap("cividis")
            cmap = cmap.with_extremes(bad="#E2E8F0") if hasattr(cmap, "with_extremes") else cmap
            im = ax.imshow(mat, cmap=cmap, vmin=-1, vmax=1, aspect="equal")
            for i, a in enumerate(mat):
                for j, v in enumerate(a):
                    rsn = reason_mat[i][j]
                    if math.isfinite(v):
                        label = f"{v:.2f}"
                        t_col = _best_cell_text_color(cmap(max(0.0, min(1.0, (v + 1.0) / 2.0))))
                    elif rsn == "constant_variable":
                        label = "const"
                        t_col = "#334155"
                    else:
                        label = "NA(n<3)"
                        t_col = "#334155"
                    ax.text(j, i, label + "\n" + f"n={counts[i][j]}", ha="center", va="center", fontsize=f_sz, linespacing=1.05,
                            color=t_col, fontweight="bold" if (i == j or (math.isfinite(v) and abs(v) >= 0.6)) else "normal")
            ax.set_xticks([k - 0.5 for k in range(1, n_v)], minor=True)
            ax.set_yticks([k - 0.5 for k in range(1, n_v)], minor=True)
            ax.grid(which="minor", color="white", linestyle="-", linewidth=0.6)
            ax.tick_params(which="minor", bottom=False, left=False)
            try:
                from mpl_toolkits.axes_grid1 import make_axes_locatable  # type: ignore
                cax = make_axes_locatable(ax).append_axes("right", size="4.2%", pad=0.14)
                fig.colorbar(im, cax=cax, label="Pearson r")
            except Exception:
                fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Pearson r")
            ax.set_xticks(range(n_v))
            ax.set_xticklabels(num_cols, rotation=42, ha="right", fontsize=max(7.0, f_sz + 0.5))
            ax.set_yticks(range(n_v))
            ax.set_yticklabels(num_cols, fontsize=max(7.0, f_sz + 0.5))
            plotted = sum(any(col_vals_cache[c][idx_r] is not None for c in num_cols) for idx_r in range(len(rows)))
        else:
            vals = [x for x in (_to_float(r.get(xcol or ycol)) for r in rows) if x is not None]
            if vals:
                ax.hist(vals, bins=min(25, max(8, int(math.sqrt(len(vals))))), color=OKABE_ITO[0], edgecolor="white", alpha=0.85)
                med = statistics.median(vals)
                mu = statistics.fmean(vals)
                sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
                ax.axvline(med, color="#D55E00", linestyle="--", linewidth=1.4, label=f"Median={med:.3g}")
                stats_artist = ax.text(0.97, 0.95, f"n={len(vals)}\nmean={mu:.3g} (SD={sd:.3g})\nmedian={med:.3g}", transform=ax.transAxes,
                                       ha="right", va="top", fontsize=8, bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "edgecolor": "#CBD5E1", "alpha": 0.9})
                ax.legend(frameon=False, fontsize=8, loc="upper left")
                meta["plot_data"] = [{"n": len(vals), "mean": mu, "sd": sd, "median": med, "min": min(vals), "max": max(vals)}]
                plotted = len(vals)

        if not plotted:
            raise ValueError("No valid points")
        meta["source_rows"] = len(rows)
        layout_info = _apply_measured_layout(fig, ax, chart, ctype, basename, meta, stats_artist=stats_artist)
        import warnings
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message="Glyph .*missing.*")
            fig.canvas.draw()
        fig.savefig(str(svg_p), format="svg", bbox_inches="tight", pad_inches=0.14)
        fig.savefig(str(pdf_p), format="pdf", bbox_inches="tight", pad_inches=0.14)
        fig.savefig(str(png_p), format="png", dpi=300, bbox_inches="tight", pad_inches=0.14)
        meta["layout_audit"] = _audit_rendered_figure(fig, ax, png_p, svg_p, layout_info)
        plt.close(fig)
        return {**meta, "exported": [svg_p.name, pdf_p.name, png_p.name], "plotted_points": plotted, "backend": "matplotlib"}
    except Exception as exc:
        if fig is not None:
            plt.close(fig)
        return {"exported": [], "plotted_points": 0, "backend": "failed", "error": str(exc)}


def _emit_verify_data_viz_py(output_dir: pathlib.Path) -> None:
    script = '''#!/usr/bin/env python3
"""Independent verification CLI for publication-grade research data visualizations (v5.0.0).

Usage:
  python3 verify_data_viz.py [--output-dir .] [--input-dir /input] [--report path.json]
"""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse, hashlib, json, pathlib, xml.etree.ElementTree as ET


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify exported SVG/PNG/PDF figures, captions, provenance audit, validation.passed, and input SHA-256 immutability.")
    ap.add_argument("--output-dir", default=str(pathlib.Path(__file__).resolve().parent))
    ap.add_argument("--input-dir", default="")
    ap.add_argument("--report", default="")
    args = ap.parse_args()
    od = pathlib.Path(args.output_dir)

    ops = json.loads((od / "operations-log.json").read_text(encoding="utf-8"))
    aud = json.loads((od / "data-provenance-audit.json").read_text(encoding="utf-8"))
    val = json.loads((od / "validation.json").read_text(encoding="utf-8")) if (od / "validation.json").is_file() else {}
    errors = []

    if val and val.get("passed") is not True:
        errors.append(f"validation.json passed={val.get('passed')!r}")
    if not (od / "figure-captions.md").is_file():
        errors.append("figure-captions.md missing")
    exported_figs = aud.get("exported_figures") or []
    if not exported_figs:
        errors.append("No figures exported")
    for f in exported_figs:
        p = od / f
        if not p.is_file() or p.stat().st_size == 0:
            errors.append(f"Exported figure missing or empty: {f}")
        elif aud.get("asset_sha256", dict()).get(f) != sha256_file(p):
            errors.append("Figure changed: " + f)
        elif p.suffix.lower() == ".svg":
            try:
                ET.fromstring(p.read_text(encoding="utf-8"))
            except Exception as exc:
                errors.append(f"Invalid SVG XML in {f}: {exc}")

    if args.input_dir:
        in_dir = pathlib.Path(args.input_dir)
        for it in ops.get("input_manifest") or []:
            p = in_dir / it["source_rel"]
            if not p.exists() or sha256_file(p) != it["sha256"]:
                errors.append(f"Input mutated or missing: {it['source_rel']}")

    payload = {"passed": not errors, "exported_figures": len(exported_figs), "errors": errors, "soft_warnings": len(val.get("warnings") or [])}
    if args.report:
        rp = pathlib.Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(f"VERIFY_DATA_VIZ | passed={payload['passed']} | exported_figures={len(exported_figs)} | errors={len(errors)} | soft_warnings={payload['soft_warnings']}")
    for e in errors[:10]:
        print(f"  ERROR: {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    write_text_lf(output_dir / "verify_data_viz.py", script)


def cmd_build(args: argparse.Namespace) -> int:
    spec = read_json_strict(pathlib.Path(args.spec))
    case_path = pathlib.Path(args.case)
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_obj = read_json_strict(case_path) if case_path.exists() else {}
    m_index = read_json_strict(pathlib.Path(args.index)) if pathlib.Path(args.index).exists() else {}
    answer_md = pathlib.Path(args.answer_file).read_text(encoding="utf-8", errors="replace") if (args.answer_file and pathlib.Path(args.answer_file).exists()) else ""
    cid = str(case_obj.get("case_id", spec.get("case_id", "UNKNOWN_CASE")))

    warnings: list[str] = []
    checks: dict[str, str] = {}

    charts = list(spec.get("charts") or [])
    chart_issues = 0
    prov_issues = 0
    encoding_issues = 0
    exported_files: list[str] = []
    caption_lines: list[str] = [f"# Publication Figure Captions — `{cid}`", ""]
    stats_rows: list[dict[str, Any]] = []
    chart_audits: list[dict[str, Any]] = []

    if not charts:
        chart_issues += 1
        warnings.append("[charts] charts[] is empty; must render real figures from /input/ data")

    used=set()
    for ch in charts:
        if not isinstance(ch, dict):
            continue
        chid = str(ch.get("chart_id") or "fig")
        name=re.sub(r"[^A-Za-z0-9_.-]+","_",str(ch.get("basename") or chid)).casefold()
        if name in used:raise ValueError("Duplicate chart filename: "+name)
        used.add(name)
        ctype = str(ch.get("chart_type") or "").strip().lower()
        srel = str(ch.get("source_rel") or "").strip()
        tname = str(ch.get("table_name") or "").strip()
        edef = _resolve_error_mode(ch)

        if ctype not in VALID_CHART_TYPES:
            chart_issues += 1
            warnings.append(f"[charts:{chid}] invalid chart_type {ctype!r}")
        if edef not in VALID_ERROR_DEFS:
            encoding_issues += 1
            warnings.append(f"[charts:{chid}] invalid error_bar_definition {edef!r}")
        if ctype == "bar_with_error" and ch.get("truncated_baseline") is True:
            encoding_issues += 1
            warnings.append(f"[charts:{chid}] truncated_baseline=True violates bar-chart zero-baseline integrity")
        if ch.get("colorblind_safe_palette") is False:
            encoding_issues += 1
            warnings.append(f"[charts:{chid}] colorblind_safe_palette=False violates publication accessibility")
        for req_f in ("title", "x_label", "y_label", "figure_caption"):
            if not str(ch.get(req_f) or "").strip():
                encoding_issues += 1
                warnings.append(f"[charts:{chid}] missing required label/caption field {req_f!r}")

        cols, rows, err = _load_table_rows(input_dir, srel, tname)
        if err:
            prov_issues += 1
            warnings.append(f"[provenance:{chid}] failed to load {srel!r} (table={tname!r}): {err}")
            continue

        actual_n = len(rows)
        rep_n = int(ch.get("reported_n") or 0)
        if rep_n != actual_n:
            prov_issues += 1
            warnings.append(f"[provenance:{chid}] reported_n={rep_n} != actual source row_count={actual_n} in {srel!r}")

        res = _render_chart(ch, rows, output_dir) if ctype != "passthrough" else {"exported": list(ch.get("passthrough_files") or []), "plotted_points": actual_n, "backend": "passthrough"}
        if ctype=="passthrough" and any(pathlib.Path(f).name!=f or not (output_dir/f).is_file() or not (output_dir/f).stat().st_size for f in res["exported"]):
            res={"exported":[],"plotted_points":0,"backend":"failed","error":"Missing external figure"}
        if not res["exported"] or not res["plotted_points"]:
            chart_issues += 1
            warnings.append(f"{chid}: no usable plot: {res.get('error','empty series')}")
        exported_files.extend(res["exported"])
        stats_rows.append({
            "chart_id": chid,
            "source_rel": srel,
            "table_name": tname,
            "chart_type": ctype,
            "actual_rows": actual_n,
            "plotted_points": res["plotted_points"],
            "error_bar_definition": edef,
            "backend": res["backend"],
            "exported_files": ";".join(res["exported"]),
        })
        chart_audits.append({**ch, "actual_rows": actual_n, "export_result": res})
        stat_cap = ""
        if res.get("group_stats"):
            gs = res["group_stats"]
            stat_cap += f" | *Omnibus*: Kruskal-Wallis H={gs['h_stat']} (df={gs['df']}, p={gs['p_value']:.3g})"
        if res.get("trendlines"):
            t0 = res["trendlines"][0]
            stat_cap += f" | *Trendline*: r={t0.get('pearson_r')}, rho={t0.get('spearman_rho')}, R^2={t0.get('r2')}, p={t0.get('p_value'):.3g}"
        is_cjk_cap = bool(re.search(r"[\u3400-\u9fff]", f"{ch.get('title', '')}{ch.get('figure_caption', '')}"))
        extra_caps = [
            _format_gap_caption(res, is_cjk=is_cjk_cap),
            _format_error_caption(res, is_cjk=is_cjk_cap),
            _format_corr_caption(res, is_cjk=is_cjk_cap),
        ]
        base_cap = str(ch.get("figure_caption") or "").strip()
        full_cap = " ".join([p for p in [base_cap] + extra_caps if p]).strip()
        units_txt = str(ch.get("units_note") or "").strip() or ", ".join(filter(None, [str(ch.get("x_label") or "").strip(), str(ch.get("y_label") or "").strip()])) or "as labeled"
        caption_lines.extend([
            f"## {chid}: {ch.get('title', '')}",
            "",
            full_cap,
            f"- *Source*: `{srel}`" + (f" (table `{tname}`)" if tname else "") + f" | *Source rows*: {actual_n} | *Effective plotted n*: {res['plotted_points']} | *Units*: {units_txt} | *Error bars*: `{edef}`{stat_cap} | *Files*: `{', '.join(res['exported'])}`",
            "",
        ])

    write_text_lf(output_dir / "figure-captions.md", "\n".join(caption_lines))

    # Emit figure_data_summary.csv (1-to-1 verifiable plotted data + empty_cell summary across ALL chart types)
    fd_rows: list[dict[str, Any]] = []
    for ca in chart_audits:
        er = ca.get("export_result") or {}
        pd_kind = "heatmap_corr_pair" if ca.get("chart_type") == "heatmap_corr" else "plot_data"
        for pd_item in (er.get("plot_data") or []):
            if isinstance(pd_item, dict):
                fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": pd_kind, "summary_json": json.dumps(_sanitize_json_finite(pd_item), ensure_ascii=False)})
        for eb_item in (er.get("error_bar_ledger") or []):
            if isinstance(eb_item, dict):
                fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "error_bar", "summary_json": json.dumps(_sanitize_json_finite(eb_item), ensure_ascii=False)})
        for ec_item in (er.get("empty_cells") or []):
            if isinstance(ec_item, dict):
                fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "empty_cell", "summary_json": json.dumps(_sanitize_json_finite(ec_item), ensure_ascii=False)})
        for tr_item in (er.get("trendlines") or []):
            fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "trendline", "summary_json": json.dumps(_sanitize_json_finite(tr_item), ensure_ascii=False)})
        if er.get("group_stats"):
            fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "group_stats", "summary_json": json.dumps(_sanitize_json_finite(er["group_stats"]), ensure_ascii=False)})
        if er.get("layout_audit"):
            fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "layout_audit", "summary_json": json.dumps(_sanitize_json_finite(er["layout_audit"]), ensure_ascii=False)})
    fbuf = io.StringIO()
    fw = csv.DictWriter(fbuf, fieldnames=["chart_id", "chart_type", "detail_kind", "summary_json"])
    fw.writeheader()
    fw.writerows(fd_rows)
    write_text_lf(output_dir / "figure_data_summary.csv", fbuf.getvalue())

    png_exported = [f for f in exported_files if f.lower().endswith(".png")]
    acc_audit = _build_accessibility_audit(output_dir, work_dir, png_exported)
    write_json_lf(output_dir / "accessibility-audit.json", acc_audit)
    comp_name = _compose_multipanel_figure(output_dir, png_exported)
    if comp_name and comp_name not in exported_files:
        exported_files.append(comp_name)

    contract = extract_contract_schema(case_obj)
    raw_contract = case_obj.get("output_contract", {}) if isinstance(case_obj, dict) else {}
    req_files_raw = raw_contract.get("required_files", contract.get("required_files", [])) if isinstance(raw_contract, dict) else []
    req_files_norm = required_names(req_files_raw)
    req_files_list = req_files_norm if isinstance(req_files_norm, list) else []
    extra_artifacts: list[str] = []
    if "accessibility_audit.json" in req_files_list:
        write_json_lf(output_dir / "accessibility_audit.json", acc_audit)
        extra_artifacts.append("accessibility_audit.json")
    if any(isinstance(rf, str) and (rf == "figures" or rf.startswith("figures/")) for rf in req_files_list):
        fig_dir = output_dir / "figures"
        fig_dir.mkdir(parents=True, exist_ok=True)
        for ef in exported_files:
            sf = output_dir / ef
            if sf.is_file() and ef != "figure_composite.png":
                shutil.copyfile(sf, fig_dir / ef)
        extra_artifacts.append("figures/")

    # Support explicit file_map aliasing safely within output_dir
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
                shutil.copyfile(src_p, dst_p)
                if dst_clean.lower().endswith((".png", ".svg", ".pdf")):
                    if dst_clean not in exported_files:
                        exported_files.append(dst_clean)
                elif dst_clean not in extra_artifacts:
                    extra_artifacts.append(dst_clean)

    # Emit reproducible plotting script
    for source in [pathlib.Path(__file__),pathlib.Path(__file__).with_name("core_guardrails.py")]:
        shutil.copyfile(source,output_dir/source.name)
    write_text_lf(output_dir/"plot_repro.py",'"""Usage: python3 plot_repro.py INPUT NEW_DIRECTORY. Recompute from the source snapshot configuration."""\nimport sys,json\nfrom pathlib import Path\nsys.dont_write_bytecode=True\nroot=Path(__file__).resolve().parent\ninp=Path(sys.argv[1]) if len(sys.argv)>1 else Path("/input")\ndest=Path(sys.argv[2]) if len(sys.argv)>2 else root/"recomputed"\nimport hashlib\nfor rec in json.loads((root/"operations-log.json").read_text(encoding="utf8"))["input_manifest"]:\n    source=inp/rec["source_rel"]\n    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest()!=rec["sha256"]:raise ValueError("Input changed: "+str(source))\ndest.mkdir(exist_ok=False,parents=True)\nspec=json.loads((root/"viz-spec.snapshot.json").read_text(encoding="utf8"))\nimport viz_engine as engine\nfor ch in spec["charts"]:\n    if ch.get("chart_type")=="passthrough":raise ValueError("externally produced chart requires its own source script")\n    cols,rows,error=engine._load_table_rows(inp,ch["source_rel"],ch.get("table_name",""))\n    if error:raise ValueError(error)\n    result=engine._render_chart(ch,rows,dest)\n    if not result["exported"] or not result["plotted_points"]:raise ValueError(result)\n    for f in result["exported"]:\n        if f.endswith(".png") and hashlib.sha256((dest/f).read_bytes()).digest()!=hashlib.sha256((root/f).read_bytes()).digest():raise ValueError("Image differs from previous render: "+f)\n    print(ch["chart_id"],result["plotted_points"],result["exported"])\n')
    write_json_lf(output_dir / "viz-spec.snapshot.json", spec)

    # Overclaim & unreadable quarantine
    overclaims = _has_unnegated_overclaim(f"{spec.get('executive_summary', '')}\n{' '.join(caption_lines)}\n{answer_md}")
    if overclaims:
        warnings.append(f"[overclaim] unnegated dataset-relabeling or approval overclaim(s): {overclaims[:5]}")

    indexed_inv = list(m_index.get("inventory") or [])
    exc_list = list(spec.get("exceptions") or [])
    exc_rels = {str(e.get("source_rel") or "") for e in exc_list if isinstance(e, dict)}
    unreadable_set = {u["source_rel"] for u in (m_index.get("unreadable_files") or [])}
    missing_unr = sorted(unreadable_set - exc_rels)
    if missing_unr:
        warnings.append(f"[exceptions] unreadable file(s) omitted from exceptions[]: {missing_unr}")

    layout_per_chart: list[dict[str, Any]] = []
    layout_issues = 0
    for ca in chart_audits:
        la = (ca.get("export_result") or {}).get("layout_audit")
        if isinstance(la, dict):
            layout_per_chart.append({"chart_id": ca.get("chart_id", ""), **la})
            if not la.get("passed", True):
                layout_issues += 1
                warnings.append(
                    f"[layout:{ca.get('chart_id', '')}] off_canvas_ink={la.get('off_canvas_ink_pixels', 0)}, "
                    f"collisions={la.get('label_collisions', 0)}, svg_valid={la.get('svg_valid')}"
                )
    layout_summary = {
        "charts_audited": len(layout_per_chart),
        "all_passed": layout_issues == 0,
        "total_off_canvas_ink_pixels": sum(int(x.get("off_canvas_ink_pixels") or 0) for x in layout_per_chart),
        "total_border_ink_pixels": sum(int(x.get("border_ink_pixels") or 0) for x in layout_per_chart),
        "total_label_collisions": sum(int(x.get("label_collisions") or 0) for x in layout_per_chart),
        "per_chart": layout_per_chart,
    }

    checks["chart_selection_and_rendering"] = "PASS" if chart_issues == 0 else "WARN"
    checks["source_data_rowcount_reconciliation"] = "PASS" if prov_issues == 0 else "WARN"
    checks["encoding_baseline_and_accessibility"] = "PASS" if encoding_issues == 0 else "WARN"
    checks["measured_layout_and_zero_clipping"] = "PASS" if layout_issues == 0 else "WARN"
    checks["no_relabel_or_approval_overclaim"] = "PASS" if not overclaims else "WARN"
    checks["unreadable_quarantine_honesty"] = "PASS" if not missing_unr else "WARN"

    sbuf = io.StringIO()
    sw = csv.DictWriter(sbuf, fieldnames=["chart_id", "source_rel", "table_name", "chart_type", "actual_rows", "plotted_points", "error_bar_definition", "backend", "exported_files"])
    sw.writeheader()
    sw.writerows(stats_rows)
    write_text_lf(output_dir / "viz-summary-stats.csv", sbuf.getvalue())

    write_json_lf(output_dir / "data-provenance-audit.json", _sanitize_json_finite({
        "engine_version": ENGINE_VERSION,
        "case_id": cid,
        "cleaning_rules": list(spec.get("cleaning_rules") or []),
        "exported_figures": exported_files,
        "asset_sha256": {rel: sha256_file(output_dir / rel) for rel in exported_files if (output_dir / rel).is_file()},
        "layout_audit": layout_summary,
        "chart_audits": chart_audits,
    }))
    write_json_lf(output_dir / "operations-log.json", {
        "engine_version": ENGINE_VERSION,
        "case_id": cid,
        "input_manifest": [{"source_rel": r["source_rel"], "sha256": r["sha256"]} for r in indexed_inv],
        "files_total": len(indexed_inv),
        "exported_figures_count": len(exported_files),
        "change_log": list(spec.get("change_log") or []),
        "exceptions": exc_list,
    })
    _emit_verify_data_viz_py(output_dir)

    exec_sum = str(spec.get("executive_summary") or answer_md.strip()[:1200] or (
        f"Rendered {len(charts)} publication-grade figure(s) ({len(exported_files)} exported asset file(s)) "
        f"directly from verified local /input/ CSV/SQLite tables with Okabe-Ito colorblind-safe palettes and standalone captions."
    )).strip()

    artifacts = [
        "result.json",
        "figure-captions.md",
        "viz-summary-stats.csv",
        "figure_data_summary.csv",
        "accessibility-audit.json",
        "data-provenance-audit.json",
        "viz-spec.snapshot.json",
        "plot_repro.py",
        "operations-log.json",
        "verify_data_viz.py",
        "validation.json",
    ] + extra_artifacts + exported_files

    # Check output_contract.required_files cleanly
    file_warnings: list[str] = []
    if not isinstance(req_files_norm, list):
        file_warnings.append("output_contract.required_files must be a list of filenames")
    else:
        pending_files = {"result.json", "validation.json", "verify_data_viz.py"}
        for item in req_files_list:
            if not isinstance(item, str) or not item.strip():
                file_warnings.append(f"Invalid required filename: {item!r}")
                continue
            nm = item.strip()
            p_req = output_dir / nm
            if nm in pending_files or nm in artifacts or p_req.is_file() or (p_req.is_dir() and any(p_req.iterdir())):
                if nm not in artifacts and nm not in pending_files:
                    artifacts.append(nm)
                continue
            file_warnings.append(f"Missing required output: {item}")
    for fe in file_warnings:
        warnings.append(f"[required_files] {fe}")
    checks["required_output_files"] = "PASS" if not file_warnings else "WARN"

    status_enum = parse_status_enum(contract)
    mapped_status = map_status_to_enum(str(spec.get("status") or "answered"), status_enum)

    stat_annotations = []
    for ca in chart_audits:
        er = ca.get("export_result") or {}
        if er.get("group_stats"):
            stat_annotations.append({"chart_id": ca.get("chart_id", ""), "kind": "group_stats", **er["group_stats"]})
        if er.get("trendlines"):
            stat_annotations.append({"chart_id": ca.get("chart_id", ""), "kind": "trendlines", "series": er["trendlines"]})

    rendered_charts = sum(1 for ca in chart_audits if (ca.get("export_result") or {}).get("exported"))

    raw_result: dict[str, Any] = {
        "case_id": cid,
        "status": mapped_status,
        "scope_boundary": spec.get("scope_boundary", ""),
        "executive_summary": exec_sum,
        "answer_markdown": answer_md.strip() or "\n".join(caption_lines[:120]),
        "cleaning_rules": list(spec.get("cleaning_rules") or []),
        "figures": [{"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "actual_rows": ca.get("actual_rows", 0), "exported_files": (ca.get("export_result") or {}).get("exported", [])} for ca in chart_audits],
        "charts": chart_audits,
        "statistical_annotations": stat_annotations,
        "accessibility": acc_audit,
        "layout_audit": layout_summary,
        "exported_figures": exported_files,
        "asset_sha256": {rel: sha256_file(output_dir / rel) for rel in exported_files if (output_dir / rel).is_file()},
        "sources": [{"source_id": r["source_rel"], "sha256": r["sha256"]} for r in indexed_inv],
        "uncertainties": list(spec.get("uncertainties") or []),
        "uncertainty": list(spec.get("uncertainties") or []),
        "exceptions": exc_list,
        "change_log": list(spec.get("change_log") or []),
        "artifacts": artifacts,
        "quality_scorecard": {
            "checks_passed": sum(1 for v in checks.values() if v == "PASS"),
            "checks_total": len(checks),
            "charts_rendered": rendered_charts,
            "exported_figures_count": len(exported_files),
            "warnings_count": len(warnings),
        },
    }
    protected_keys = {"case_id", "exported_figures", "asset_sha256"}
    for extra_key in ("contract_fields", "result_extra"):
        extra_map = spec.get(extra_key)
        if isinstance(extra_map, dict):
            for k, v in extra_map.items():
                if k not in protected_keys:
                    raw_result[k] = v

    # Zero self-sabotage: soft WARN never demotes a valid rendered run to partial!
    fatal_incomplete = bool(rendered_charts == 0 or file_warnings)
    if fatal_incomplete:
        raw_result["status"] = map_status_to_enum("partial", status_enum)

    final_result = adapt_result_to_contract(_sanitize_json_finite(raw_result), case_obj)
    write_json_lf(output_dir / "result.json", final_result)
    clear_checkpoint_marker(work_dir)

    hc = validate_harness_contract(output_dir / "result.json", case_path if case_path.exists() else None, work_dir, harness_contract=True)
    for ce in hc["errors"]:
        warnings.append(f"[contract] {ce}")
    checks["harness_output_contract"] = "PASS" if hc["valid"] else "WARN"
    if not hc["valid"]:
        raw_result["status"] = map_status_to_enum("partial", status_enum)
        write_json_lf(output_dir / "result.json", adapt_result_to_contract(_sanitize_json_finite(raw_result), case_obj))

    contract_valid = bool(not file_warnings and hc["valid"])
    val = {
        "passed": bool(rendered_charts > 0 and contract_valid),
        "engine_version": ENGINE_VERSION,
        "case_id": cid,
        "status": "PASS" if not warnings else "WARN",
        "checks": checks,
        "charts_rendered": rendered_charts,
        "exported_figures_count": len(exported_files),
        "layout_audit": layout_summary,
        "warnings": warnings,
        "artifacts": artifacts,
    }
    write_json_lf(output_dir / "validation.json", val)
    print(f"BUILD {'PASS' if not warnings else 'NEEDS_FIX'} | passed={val['passed']} | case_id={cid} | charts={rendered_charts} | exported={len(exported_files)} | warnings={len(warnings)}")
    if warnings:
        for w in warnings[:10]:
            print(f"  [{'STRICT FAIL' if args.strict else 'FIX'}]: {w}")
    if args.strict and warnings:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=f"Publication-Grade Research Data Visualization & Provenance Audit Engine (v{ENGINE_VERSION})")
    sub = p.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init", help="Profile CSV/TSV/JSON and SQLite databases; dump 32 KB digest and starter.")
    p_init.add_argument("--case", required=True)
    p_init.add_argument("--input", required=True)
    p_init.add_argument("--work", required=True)
    p_init.add_argument("--output", required=True)
    p_init.set_defaults(func=cmd_init)

    p_bld = sub.add_parser("build", help="Render publication SVG/PNG/PDF charts from actual /input/ data and verify row counts, baselines, accessibility, and captions.")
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
