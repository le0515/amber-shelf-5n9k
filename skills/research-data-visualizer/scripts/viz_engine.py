#!/usr/bin/env python3
"""Profile CSV, JSON and SQLite data, render reproducible charts and verify the plotted values."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from importlib.util import find_spec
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

ENGINE_VERSION = "4.1.1"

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

VALID_CHART_TYPES = {"scatter", "box", "violin", "bar_with_error", "line", "histogram", "heatmap_corr", "passthrough"}
VALID_ERROR_DEFS = {"sd", "se", "ci95", "iqr", "none"}

_ID_NAME_RE = re.compile(r"^(?:id|row_?id|sample_?id|record_?id|obs_?id|subject_?id|item_?id|index|idx|seq|pk)$", re.I)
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


def _mask_missing(rows, markers):
    """Apply declared missing codes once per chart, copying only affected records."""
    masked = list(rows)
    for col, tokens in markers.items():
        labels = {str(t).strip().casefold() for t in tokens}
        nums = {_to_float(t) for t in tokens} - {None}
        for i, row in enumerate(masked):
            value = row.get(col)
            if str(value).strip().casefold() in labels or (nums and _to_float(value) in nums):
                if row is rows[i]:
                    masked[i] = row.copy()
                masked[i][col] = ""
    return masked


def _trend_caption(lines):
    return " | *Trendline*: " + " · ".join(
        f"{t['group']} (n={t['n']}) r={t['pearson_r']}, rho={t['spearman_rho']}, "
        f"R^2={t['r2']}, p={t['p_value']:.3g}" for t in lines)


def _group_samples(rows, chart, group, outcome):
    samples = {}
    for row in rows:
        value = _to_float(row.get(outcome))
        if value is not None:
            label = str(row.get(group, "(missing)")) if group else "All"
            samples.setdefault(label, []).append(value)
    labels = _resolve_group_order(chart, list(samples))
    return samples, labels, sum(map(len, samples.values()))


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
        "matplotlib_available": find_spec("matplotlib") is not None,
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


def _render_chart(chart: dict[str, Any], rows: list[dict[str, Any]], output_dir: pathlib.Path) -> dict[str, Any]:
    basename = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(chart.get("basename") or chart.get("chart_id") or "figure"))
    svg_p = output_dir / f"{basename}.svg"
    png_p = output_dir / f"{basename}.png"
    pdf_p = output_dir / f"{basename}.pdf"

    fig=None
    meta={}
    def fail(msg):return {"exported":[],"plotted_points":0,"backend":"failed","error":msg}
    kind=chart.get("chart_type","")
    required={"line":["x_col","y_col"],"scatter":["x_col","y_col"],"box":["y_col"],"violin":["y_col"],"bar_with_error":["y_col"]}
    if kind not in VALID_CHART_TYPES or kind=="passthrough":return fail("Unsupported chart")
    if any(not chart.get(k) for k in required.get(kind,[])):return fail("Missing axis mapping")
    if not rows or any(chart.get(k) and chart[k] not in rows[0] for k in ["x_col","y_col","group_col"]):
        return fail("Missing input column or empty table")
    markers = chart.get("missing_tokens_by_column")
    if markers:
        if not isinstance(markers, dict) or any(c not in rows[0] or not isinstance(v, list) for c, v in markers.items()):
            return fail("missing_tokens_by_column must map source columns to lists")
        rows = _mask_missing(rows, markers)
        group = chart.get("group_col")
        if group and markers.get(group):
            # A masked grouping key cannot define a separate experimental group.
            rows = [r for r in rows if r.get(group) is not None and str(r[group]).strip()]
            if not rows:
                return fail("No valid grouping keys after applying declared missing codes")
    if kind=="histogram" and (chart.get("group_col") or bool(chart.get("x_col"))==bool(chart.get("y_col"))):
        return fail("Supply one histogram variable. Split grouped data into separate panels.")
    if kind not in ("bar_with_error","line","box","violin") and chart.get("error_bar_definition","none")!="none":
        return fail("Error bars supported for bar_with_error, line (with replicates), box/violin (iqr)")
    if kind in ("box","violin") and chart.get("error_bar_definition","none") not in ("none","iqr"):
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
        tags="".join(str(chart.get(k) or "") for k in ("title","x_label","y_label"))+xcol+ycol+gcol+"".join(str(v) for v in chart.get("columns",[]))
        for fld in {gcol, xcol if ctype in ("bar_with_error","box","violin","line") else ""}:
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
                ax.text(tx, ty, "\n".join(stat_notes), transform=ax.transAxes, va=va, ha=ha, fontsize=7.5,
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
                    xv_s, gv_s = (str(r[c]).strip() if r.get(c) is not None else "" for c in (xcol, gcol))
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
                by_g_v, labels, plotted = _group_samples(rows, chart, gcol or xcol, ycol)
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
        elif ctype == "bar_with_error" and ycol:
            edef = str(chart.get("error_bar_definition") or "none").lower()
            if edef not in VALID_ERROR_DEFS: raise ValueError("Undefined uncertainty measure")
            grouped_2way = bool(xcol and gcol and xcol != gcol)
            if grouped_2way:
                by_xg_b: dict[tuple[str, str], list[float]] = {}
                present_xg: dict[tuple[str, str], int] = {}
                xs_set, gs_set = [], []
                for r in rows:
                    xv_s, gv_s = (str(r[c]).strip() if r.get(c) is not None else "" for c in (xcol, gcol))
                    if not xv_s or not gv_s:
                        continue
                    key = (xv_s, gv_s)
                    present_xg[key] = present_xg.get(key, 0) + 1
                    if xv_s not in xs_set:
                        xs_set.append(xv_s)
                    if gv_s not in gs_set:
                        gs_set.append(gv_s)
                    yv = _to_float(r.get(ycol))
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
                meta["plot_data"] = []
                ax.axhline(0, color="#45556A", linewidth=0.9)
                ax.set_axisbelow(True)
                for gi, gl in enumerate(g_labels):
                    offset = (gi - (len(g_labels) - 1) / 2.0) * width
                    xs_pos, bar_vals, bar_errs = [], [], []
                    for xi, xl in enumerate(x_labels):
                        vs = by_xg_b.get((xl, gl), [])
                        if not vs:
                            src_cnt = present_xg.get((xl, gl), 0)
                            meta.setdefault("empty_cells", []).append({
                                "x": xl, "group": gl, "n": 0, "source_rows": src_cnt,
                                "reason": "no_valid_value" if src_cnt else "unobserved",
                            })
                            if total_combos <= 36:
                                ax.annotate("NA", (xi + offset, 0), xytext=(0, 3), textcoords="offset points",
                                            ha="center", va="bottom", fontsize=7, color="#475569", annotation_clip=False)
                            else:
                                meta["gap_labels_omitted"] = True
                            continue
                        if len(vs) == 1 and edef != "none":
                            raise ValueError(f"{xl}/{gl}: n=1 cannot estimate uncertainty. Display raw values.")
                        m_v = statistics.median(vs) if edef == "iqr" else statistics.fmean(vs)
                        sd_v = statistics.stdev(vs) if len(vs) > 1 else 0.0
                        if edef == "iqr":
                            q1, q2, q3 = statistics.quantiles(vs, n=4, method="inclusive")
                            e_v: Any = [q2 - q1, q3 - q2]
                        elif edef == "se": e_v = sd_v / math.sqrt(len(vs))
                        elif edef == "ci95": e_v = _t_crit_95(len(vs) - 1) * sd_v / math.sqrt(len(vs))
                        elif edef == "none": e_v = 0.0
                        else: e_v = sd_v
                        xs_pos.append(xi + offset)
                        bar_vals.append(m_v)
                        bar_errs.append(e_v)
                        if chart.get("show_points"):
                            ax.scatter([xi + offset + (width * 0.35) * ((z * 0.618034) % 1 - 0.5) for z in range(len(vs))],
                                       sorted(vs), s=14, marker=MARKERS[gi % len(MARKERS)], facecolor="white",
                                       edgecolor="#1b2736", linewidth=0.6, zorder=4)
                        meta["plot_data"].append({"x": xl, "group": gl, "n": len(vs), "estimate": m_v, "error": e_v, "definition": edef})
                    yerr_arg = list(zip(*bar_errs)) if (edef == "iqr" and bar_errs) else (bar_errs if edef != "none" else None)
                    ax.bar(xs_pos, bar_vals, width=width * 0.9, yerr=yerr_arg, capsize=3, color=OKABE_ITO[gi % len(OKABE_ITO)],
                           hatch=HATCHES[gi % len(HATCHES)], edgecolor="#0F172A", linewidth=0.75, label=gl)
                ax.set_xticks(range(len(x_labels)))
                ax.set_xticklabels([f"{xl}\n(n={sum(len(by_xg_b.get((xl, g), [])) for g in g_labels)})" for xl in x_labels], fontsize=8.5)
                if len(g_labels) > 3 or len(x_labels) > 6:
                    ax.legend(frameon=False, fontsize=8.2, title=gcol, loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=min(5, len(g_labels)))
                    meta["_top_legend"] = True
                else:
                    ax.legend(frameon=False, fontsize=8.5, title=gcol)
                low, high = ax.get_ylim()
                ax.set_ylim(min(0, low), max(0, high))
            else:
                by_g_v, labels, plotted = _group_samples(rows, chart, gcol or xcol, ycol)
                means = [statistics.fmean(by_g_v[k]) for k in labels]
                errs = []
                for k in labels:
                    vs = by_g_v[k]
                    if len(vs)==1 and edef!="none":raise ValueError(f"{k}: n=1 cannot estimate uncertainty. Display raw values.")
                    if edef=="iqr":
                        q1,q2,q3=statistics.quantiles(vs,n=4,method="inclusive")
                        means[len(errs)]=q2
                        errs.append([q2-q1,q3-q2])
                        continue
                    sd = statistics.stdev(vs) if len(vs) > 1 else 0.0
                    if edef == "se":
                        errs.append(sd / math.sqrt(len(vs)))
                    elif edef == "ci95":
                        errs.append(_t_crit_95(len(vs) - 1) * sd / math.sqrt(len(vs)) if len(vs) > 1 else 0.0)
                    elif edef == "none":
                        errs.append(0.0)
                    else:
                        errs.append(sd)
                meta["plot_data"]=[dict(group=k,n=len(by_g_v[k]),estimate=v,error=e,center="median" if edef=="iqr" else "mean",definition=edef)
                                    for k,v,e in zip(labels,means,errs)]
                if edef=="iqr":errs=list(zip(*errs))
                ax.axhline(0,color="#45556A",linewidth=0.9)
                ax.set_axisbelow(True)
                xs_idx = list(range(len(labels)))
                ax.bar(xs_idx, means, yerr=errs if edef != "none" else None, capsize=4, color=[OKABE_ITO[i % len(OKABE_ITO)] for i in xs_idx], edgecolor="#0F172A", linewidth=0.8)
                ax.set_xticks(xs_idx)
                ax.set_xticklabels([f"{k}\n(n={len(by_g_v[k])})" for k in labels], fontsize=8.5)
                if chart.get("show_points"):
                    for j,k in enumerate(labels):
                        vs=sorted(by_g_v[k])
                        ax.scatter([j+0.24*((z*0.618034)%1-0.5) for z in range(len(vs))],vs,s=18,facecolor="white",edgecolor="#1b2736",linewidth=.8,zorder=4)
                low, high = ax.get_ylim()
                ax.set_ylim(min(0, low), max(0, high))
                gstats = _compute_group_omnibus_and_posthoc(labels, by_g_v)
                if gstats:
                    meta["group_stats"] = gstats
                    if chart.get("annotate_stats", True) and 2 <= len(labels) <= 4:
                        e_hi_l = [e[1] if isinstance(e, list) else float(e) for e in [pd["error"] for pd in meta["plot_data"]]]
                        d_max = max(m + eh for m, eh in zip(means, e_hi_l)) if means else high
                        _draw_sig_brackets(ax, labels, gstats, d_max, min(0.0, low), zero_base=True, x_pos=[float(i) for i in xs_idx])
        elif ctype == "line" and xcol and ycol:
            curves: dict[str, dict[float, list[float | None]]] = {}
            meta["plot_data"] = []
            edef = str(chart.get("error_bar_definition") or "none").lower()
            has_num_x = any(_to_float(row.get(xcol)) is not None for row in rows)
            x_tick_labels: list[str] = []
            x_label_map: dict[float, str] = {}
            if has_num_x:
                for row in rows:
                    x, y = _to_float(row.get(xcol)), _to_float(row.get(ycol))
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
                    curves.setdefault(group, {}).setdefault(x_idx_m[xr], []).append(_to_float(row.get(ycol)))
            all_lx, all_ly = [], []
            for i, (group, buckets) in enumerate(sorted(curves.items())):
                pts = []
                band_lo, band_hi, band_x = [], [], []
                valid_band = 0
                grp_n = 0
                for x, raw in sorted(buckets.items()):
                    vs = [v for v in raw if v is not None]
                    grp_n += len(vs)
                    if len(vs) > 1 and chart.get("replicates") not in ("mean", "median"):
                        raise ValueError(f"Repeated x={x_label_map.get(x, x)} in {group}. Set replicates to mean/median or group by trajectory.")
                    y = (statistics.median(vs) if chart.get("replicates") == "median" else statistics.fmean(vs)) if vs else None
                    lo_b = hi_b = None
                    if y is not None and edef != "none" and len(vs) >= 2:
                        if edef == "iqr":
                            q1, _, q3 = statistics.quantiles(vs, n=4, method="inclusive")
                            lo_b, hi_b = q1, q3
                        else:
                            sd_v = statistics.stdev(vs)
                            delta = sd_v if edef == "sd" else (sd_v / math.sqrt(len(vs)) if edef == "se" else _t_crit_95(len(vs) - 1) * sd_v / math.sqrt(len(vs)))
                            lo_b, hi_b = y - delta, y + delta
                    meta["plot_data"].append(dict(group=group, x=x_label_map.get(x, x), y=y, n=len(vs), missing=len(raw) - len(vs), ribbon_lo=lo_b, ribbon_hi=hi_b))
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
                if valid_band >= 2:
                    ax.fill_between(band_x, band_lo, band_hi, color=col_c, alpha=0.16, linewidth=0)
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
            num_cols = list(chart.get("columns") or [
                c for c in rows[0] if not _ID_NAME_RE.match(c.strip())
                and sum(_to_float(r.get(c)) is not None for r in rows) >= max(2, len(rows) * 0.8)
            ][:18])
            if not 2 <= len(num_cols) <= 18 or len(set(num_cols)) != len(num_cols) or set(num_cols) - set(rows[0]):
                raise ValueError("Choose 2 to 18 different numeric variables")
            counts = []
            n_v = len(num_cols)
            f_sz = 7.5 if n_v <= 10 else (6.3 if n_v <= 14 else 5.5)
            fig.set_size_inches(max(6.8, 1.9 + n_v * 0.76), max(5.8, 1.8 + n_v * 0.66))
            mat = []
            pair_rows = []
            values = {c: [_to_float(r.get(c)) for r in rows] for c in num_cols}
            for idx_i, c1 in enumerate(num_cols):
                row_c = []
                counts.append([])
                for idx_j, c2 in enumerate(num_cols):
                    if idx_j < idx_i:
                        counts[-1].append(counts[idx_j][idx_i])
                        row_c.append(mat[idx_j][idx_i])
                        continue
                    pairs = [(a, b) for a, b in zip(values[c1], values[c2]) if a is not None and b is not None]
                    counts[-1].append(len(pairs))
                    if len(pairs) > 2:
                        xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
                        mx, my = statistics.fmean(xs), statistics.fmean(ys)
                        num = sum((a - mx) * (b - my) for a, b in pairs)
                        den = math.sqrt(sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys))
                        row_c.append(num / den if den > 0 else math.nan)
                    else:
                        row_c.append(math.nan)
                    if idx_j > idx_i:
                        pair_rows.append({"var1": c1, "var2": c2, "pearson_r": round(row_c[-1], 4) if math.isfinite(row_c[-1]) else None, "pair_n": len(pairs)})
                mat.append(row_c)
            meta.update(columns=num_cols, pair_counts=counts, correlations=[[round(v, 6) if math.isfinite(v) else None for v in a] for a in mat], plot_data=pair_rows)
            cmap = plt.get_cmap("cividis")
            cmap = cmap.with_extremes(bad="#E2E8F0") if hasattr(cmap, "with_extremes") else cmap
            im = ax.imshow(mat, cmap=cmap, vmin=-1, vmax=1, aspect="equal")
            for i, a in enumerate(mat):
                for j, v in enumerate(a):
                    label = f"{v:.2f}" if math.isfinite(v) else "NA"
                    t_col = _best_cell_text_color(cmap(max(0.0, min(1.0, (v + 1.0) / 2.0)))) if math.isfinite(v) else "#334155"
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
            plotted = sum(any(v is not None for v in row) for row in zip(*values.values()))
        else:
            vals = [x for x in (_to_float(r.get(xcol or ycol)) for r in rows) if x is not None]
            if vals:
                ax.hist(vals, bins=min(25, max(8, int(math.sqrt(len(vals))))), color=OKABE_ITO[0], edgecolor="white", alpha=0.85)
                med = statistics.median(vals)
                mu = statistics.fmean(vals)
                sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
                ax.axvline(med, color="#D55E00", linestyle="--", linewidth=1.4, label=f"Median={med:.3g}")
                ax.text(0.97, 0.95, f"n={len(vals)}\nmean={mu:.3g} (SD={sd:.3g})\nmedian={med:.3g}", transform=ax.transAxes,
                        ha="right", va="top", fontsize=8, bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "edgecolor": "#CBD5E1", "alpha": 0.9})
                ax.legend(frameon=False, fontsize=8, loc="upper left")
                meta["plot_data"] = [{"n": len(vals), "mean": mu, "sd": sd, "median": med, "min": min(vals), "max": max(vals)}]
                plotted = len(vals)

        if not plotted:raise ValueError("No valid points")
        meta["source_rows"]=len(rows)
        import textwrap
        raw_title = str(chart.get("title") or basename)
        wrapped_title = "\n".join(textwrap.wrap(raw_title, width=64, break_on_hyphens=False)) if len(raw_title) > 68 else raw_title
        top_leg = bool(meta.pop("_top_legend", False))
        ax.set_title(wrapped_title, fontsize=11, fontweight="bold", pad=28 if top_leg else 10)
        ax.set_xlabel(str(chart.get("x_label") or xcol), fontsize=9.5)
        ax.set_ylabel(str(chart.get("y_label") or ycol), fontsize=9.5)
        if ctype!="heatmap_corr":ax.grid(axis="y",linestyle="--",alpha=0.25)
        if ctype in ("bar_with_error","box","violin"):
            ticks=[t for t in ax.get_xticklabels() if t.get_text()]
            fig.set_figwidth(max(6.8,min(20.0,len(ticks)*0.85)))
            positions=ax.get_xticks()
            original=[t.get_text() for t in ticks]
            def wrap(t):
                name,sep,count=t.rpartition("\n")
                lines=textwrap.wrap(name,width=13,break_long_words=False,break_on_hyphens=False,
                                    replace_whitespace=False,drop_whitespace=True)
                return "\n".join(lines)+sep+count if len(lines)<=3 else t
            for angle,wrapped,fs_tick in ((0,False,8.5),(0,True,8.5),(30,False,8.5),(55,False,8.2),(90,False,8.0),(90,True,7.2),(90,False,6.6),(90,False,6.2)):
                ax.set_xticks(positions)
                ticks=ax.set_xticklabels([wrap(t) for t in original] if wrapped else original,fontsize=fs_tick)
                for label in ticks:
                    label.set_rotation(angle)
                    label.set_ha("right" if angle and angle!=90 else "center")
                    label.set_rotation_mode("default")
                    label.set_va("top")
                fig.tight_layout()
                fig.canvas.draw()
                rects=[t.get_window_extent(fig.canvas.get_renderer()) for t in ticks]
                if (all(fig.bbox.contains(*xy) for r in rects for xy in r.get_points())
                    and all(r.y1<ax.bbox.y0 for r in rects) and ax.bbox.height>fig.bbox.height*.32
                    and not any(r.expanded(1.02,1).overlaps(q) for j,r in enumerate(rects) for q in rects[:j])):
                    meta["tick_layout"]={"angle":angle,"wrapped":wrapped,"fontsize":fs_tick,"checked":len(ticks),"overlap":False,"clearance_px":round(float(min(ax.bbox.y0-r.y1 for r in rects)),2)}
                    break
            else:raise ValueError("Category labels overlap or extend outside canvas. Split the panel or use approved shorter labels.")
        else:fig.tight_layout()
        import warnings
        with warnings.catch_warnings():
            warnings.filterwarnings("error",message="Glyph .*missing.*")
            fig.canvas.draw()
        fig.savefig(str(svg_p), format="svg", bbox_inches="tight", pad_inches=0.12)
        fig.savefig(str(pdf_p), format="pdf", bbox_inches="tight", pad_inches=0.12)
        fig.savefig(str(png_p), format="png", dpi=300, bbox_inches="tight", pad_inches=0.12)
        plt.close(fig)
        return {**meta,"exported": [svg_p.name, pdf_p.name, png_p.name], "plotted_points": plotted, "backend": "matplotlib"}
    except Exception as exc:
        if fig is not None:plt.close(fig)

        return {"exported":[],"plotted_points":0,"backend":"failed","error":str(exc)}


def _emit_verify_data_viz_py(output_dir: pathlib.Path) -> None:
    script = '''#!/usr/bin/env python3
"""Independent verification CLI for publication-grade research data visualizations (v4.1.1).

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
        edef = str(ch.get("error_bar_definition") or "none").strip().lower()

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
            stat_cap += _trend_caption(res["trendlines"])
        is_cjk_cap = bool(re.search(r"[\u3400-\u9fff]", f"{ch.get('title', '')}{ch.get('figure_caption', '')}"))
        gap_cap = _format_gap_caption(res, is_cjk=is_cjk_cap)
        base_cap = str(ch.get("figure_caption") or "").strip()
        full_cap = f"{base_cap} {gap_cap}".strip() if gap_cap else base_cap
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
        for ec_item in (er.get("empty_cells") or []):
            if isinstance(ec_item, dict):
                fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "empty_cell", "summary_json": json.dumps(_sanitize_json_finite(ec_item), ensure_ascii=False)})
        for tr_item in (er.get("trendlines") or []):
            fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "trendline", "summary_json": json.dumps(_sanitize_json_finite(tr_item), ensure_ascii=False)})
        if er.get("group_stats"):
            fd_rows.append({"chart_id": ca.get("chart_id", ""), "chart_type": ca.get("chart_type", ""), "detail_kind": "group_stats", "summary_json": json.dumps(_sanitize_json_finite(er["group_stats"]), ensure_ascii=False)})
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

    checks["chart_selection_and_rendering"] = "PASS" if chart_issues == 0 else "WARN"
    checks["source_data_rowcount_reconciliation"] = "PASS" if prov_issues == 0 else "WARN"
    checks["encoding_baseline_and_accessibility"] = "PASS" if encoding_issues == 0 else "WARN"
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
