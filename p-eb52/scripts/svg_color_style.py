#!/usr/bin/env python3
"""Full 148 CSS named colors, exact alpha multiplicative compositing, and single-pass term replacement (v10.0.0)."""
from __future__ import annotations

import csv
import io
import math
import re
from pathlib import Path
from typing import Any

# Complete W3C CSS Color Module Level 4 (148 named colors)
CSS_NAMED_COLORS: dict[str, str] = {
    "aliceblue": "#f0f8ff", "antiquewhite": "#faebd7", "aqua": "#00ffff", "aquamarine": "#7fffd4",
    "azure": "#f0ffff", "beige": "#f5f5dc", "bisque": "#ffe4c4", "black": "#000000",
    "blanchedalmond": "#ffebcd", "blue": "#0000ff", "blueviolet": "#8a2be2", "brown": "#a52a2a",
    "burlywood": "#deb887", "cadetblue": "#5f9ea0", "chartreuse": "#7fff00", "chocolate": "#d2691e",
    "coral": "#ff7f50", "cornflowerblue": "#6495ed", "cornsilk": "#fff8dc", "crimson": "#dc143c",
    "cyan": "#00ffff", "darkblue": "#00008b", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b",
    "darkgray": "#a9a9a9", "darkgreen": "#006400", "darkgrey": "#a9a9a9", "darkkhaki": "#bdb76b",
    "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f", "darkorange": "#ff8c00", "darkorchid": "#9932cc",
    "darkred": "#8b0000", "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f", "darkslateblue": "#483d8b",
    "darkslategray": "#2f4f4f", "darkslategrey": "#2f4f4f", "darkturquoise": "#00ced1", "darkviolet": "#9400d3",
    "deeppink": "#ff1493", "deepskyblue": "#00bfff", "dimgray": "#696969", "dimgrey": "#696969",
    "dodgerblue": "#1e90ff", "firebrick": "#b22222", "floralwhite": "#fffaf0", "forestgreen": "#228b22",
    "fuchsia": "#ff00ff", "gainsboro": "#dcdcdc", "ghostwhite": "#f8f8ff", "gold": "#ffd700",
    "goldenrod": "#daa520", "gray": "#808080", "green": "#008000", "greenyellow": "#adff2f",
    "grey": "#808080", "honeydew": "#f0fff0", "hotpink": "#ff69b4", "indianred": "#cd5c5c",
    "indigo": "#4b0082", "ivory": "#fffff0", "khaki": "#f0e68c", "lavender": "#e6e6fa",
    "lavenderblush": "#fff0f5", "lawngreen": "#7cfc00", "lemonchiffon": "#fffacd", "lightblue": "#add8e6",
    "lightcoral": "#f08080", "lightcyan": "#e0ffff", "lightgoldenrodyellow": "#fafad2", "lightgray": "#d3d3d3",
    "lightgreen": "#90ee90", "lightgrey": "#d3d3d3", "lightpink": "#ffb6c1", "lightsalmon": "#ffa07a",
    "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa", "lightslategray": "#778899", "lightslategrey": "#778899",
    "lightsteelblue": "#b0c4de", "lightyellow": "#ffffe0", "lime": "#00ff00", "limegreen": "#32cd32",
    "linen": "#faf0e6", "magenta": "#ff00ff", "maroon": "#800000", "mediumaquamarine": "#66cdaa",
    "mediumblue": "#0000cd", "mediumorchid": "#ba55d3", "mediumpurple": "#9370db", "mediumseagreen": "#3cb371",
    "mediumslateblue": "#7b68ee", "mediumspringgreen": "#00fa9a", "mediumturquoise": "#48d1cc", "mediumvioletred": "#c71585",
    "midnightblue": "#191970", "mintcream": "#f5fffa", "mistyrose": "#ffe4e1", "moccasin": "#ffe4b5",
    "navajowhite": "#ffdead", "navy": "#000080", "oldlace": "#fdf5e6", "olive": "#808000",
    "olivedrab": "#6b8e23", "orange": "#ffa500", "orangered": "#ff4500", "orchid": "#da70d6",
    "palegoldenrod": "#eee8aa", "palegreen": "#98fb98", "paleturquoise": "#afeeee", "palevioletred": "#db7093",
    "papayawhip": "#ffefd5", "peachpuff": "#ffdab9", "peru": "#cd853f", "pink": "#ffc0cb",
    "plum": "#dda0dd", "powderblue": "#b0e0e6", "purple": "#800080", "rebeccapurple": "#663399",
    "red": "#ff0000", "rosybrown": "#bc8f8f", "royalblue": "#4169e1", "saddlebrown": "#8b4513",
    "salmon": "#fa8072", "sandybrown": "#f4a460", "seagreen": "#2e8b57", "seashell": "#fff5ee",
    "sienna": "#a0522d", "silver": "#c0c0c0", "skyblue": "#87ceeb", "slateblue": "#6a5acd",
    "slategray": "#708090", "slategrey": "#708090", "snow": "#fffafa", "springgreen": "#00ff7f",
    "steelblue": "#4682b4", "tan": "#d2b48c", "teal": "#008080", "thistle": "#d8bfd8",
    "tomato": "#ff6347", "turquoise": "#40e0d0", "violet": "#ee82ee", "wheat": "#f5deb3",
    "white": "#ffffff", "whitesmoke": "#f5f5f5", "yellow": "#ffff00", "yellowgreen": "#9acd32",
}


def parse_color(raw: str | None) -> tuple[int, int, int, float] | None:
    """Parse any CSS color (#rgb/#rrggbb/#rrggbbaa, rgb(), rgba(), hsl(), 148 CSS names) into (r,g,b,a)."""
    if not raw:
        return None
    s = raw.strip().lower()
    if s in ("none", "transparent", "currentcolor", "inherit") or s.startswith("url("):
        return None
    if s in CSS_NAMED_COLORS:
        s = CSS_NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3 and all(c in "0123456789abcdef" for c in h):
            return int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 1.0
        if len(h) == 4 and all(c in "0123456789abcdef" for c in h):
            return int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), int(h[3] * 2, 16) / 255.0
        if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0
        if len(h) == 8 and all(c in "0123456789abcdef" for c in h):
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16) / 255.0
        return None
    m = re.match(r"^rgba?\(\s*([^)]+)\s*\)$", s)
    if m:
        parts = [p.strip() for p in re.split(r"[\s,/]+", m.group(1)) if p.strip()]
        if len(parts) in (3, 4):
            def _chan(v: str) -> int:
                if v.endswith("%"):
                    return max(0, min(255, int(round(float(v[:-1]) * 2.55))))
                return max(0, min(255, int(round(float(v)))))
            r, g, b = _chan(parts[0]), _chan(parts[1]), _chan(parts[2])
            a = float(parts[3][:-1]) / 100.0 if (len(parts) == 4 and parts[3].endswith("%")) else (float(parts[3]) if len(parts) == 4 else 1.0)
            return r, g, b, max(0.0, min(1.0, a))
    m_hsl = re.match(r"^hsla?\(\s*([^)]+)\s*\)$", s)
    if m_hsl:
        parts = [p.strip() for p in re.split(r"[\s,/]+", m_hsl.group(1)) if p.strip()]
        if len(parts) in (3, 4):
            h = (float(parts[0].rstrip("deg")) % 360.0) / 360.0
            sat = float(parts[1].rstrip("%")) / 100.0
            lig = float(parts[2].rstrip("%")) / 100.0
            a = float(parts[3]) if len(parts) == 4 else 1.0
            c = (1.0 - abs(2.0 * lig - 1.0)) * sat
            x = c * (1.0 - abs((h * 6.0) % 2.0 - 1.0))
            m0 = lig - c / 2.0
            sect = int(h * 6.0) % 6
            r1, g1, b1 = [(c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x)][sect]
            return int(round((r1 + m0) * 255)), int(round((g1 + m0) * 255)), int(round((b1 + m0) * 255)), max(0.0, min(1.0, a))
    return None


def composite_rgba(fg: tuple[int, int, int, float], effective_alpha: float = 1.0, bg: tuple[int, int, int] = (255, 255, 255)) -> str:
    """Exact multiplicative alpha compositing over background -> #rrggbb."""
    a = max(0.0, min(1.0, fg[3] * effective_alpha))
    r = int(round(fg[0] * a + bg[0] * (1.0 - a)))
    g = int(round(fg[1] * a + bg[1] * (1.0 - a)))
    b = int(round(fg[2] * a + bg[2] * (1.0 - a)))
    return f"#{r:02x}{g:02x}{b:02x}"


def normalize_hex(raw: str | None, effective_alpha: float = 1.0, bg: tuple[int, int, int] = (255, 255, 255)) -> str | None:
    parsed = parse_color(raw)
    if parsed is None:
        return None
    if parsed[3] * effective_alpha >= 0.999:
        return f"#{parsed[0]:02x}{parsed[1]:02x}{parsed[2]:02x}"
    return composite_rgba(parsed, effective_alpha=effective_alpha, bg=bg)


def is_neutral_color(hex_color: str) -> bool:
    p = parse_color(hex_color)
    if not p:
        return True
    return max(p[0], p[1], p[2]) - min(p[0], p[1], p[2]) <= 24


def color_luminance(hex_color: str) -> float:
    p = parse_color(hex_color)
    if not p:
        return 1.0
    def _lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(p[0]) + 0.7152 * _lin(p[1]) + 0.0722 * _lin(p[2])


def load_terms_map(terms_csv: Path | None = None, extra_terms: dict[str, str] | None = None) -> dict[str, str]:
    """Load canonical term map from terms.csv (handling reversed headers & ;/| multi-aliases) + JSON dict."""
    mapping: dict[str, str] = {}
    if terms_csv and terms_csv.exists():
        txt = terms_csv.read_text(encoding="utf-8-sig")
        rows = list(csv.reader(io.StringIO(txt)))
        if rows:
            hdr = [h.strip().lower() for h in rows[0]]
            start_i = 0
            src_col, dst_col = 0, 1
            if len(hdr) >= 2 and any(k in hdr[0] for k in ("source", "old", "alias", "from", "target", "canonical", "new", "to")):
                start_i = 1
                if any(k in hdr[0] for k in ("target", "canonical", "new", "to", "preferred")):
                    src_col, dst_col = 1, 0
            for r in rows[start_i:]:
                if len(r) < 2:
                    continue
                raw_src, raw_dst = r[src_col].strip(), r[dst_col].strip()
                if not raw_src or not raw_dst:
                    continue
                for alias in re.split(r"[;|]", raw_src):
                    al = alias.strip()
                    if al and al != raw_dst:
                        mapping[al] = raw_dst
    if extra_terms:
        for k, v in extra_terms.items():
            if str(k).strip() and str(v).strip() and str(k).strip() != str(v).strip():
                mapping[str(k).strip()] = str(v).strip()
    return mapping


def replace_terms_single_pass(text: str, term_map: dict[str, str]) -> tuple[str, int]:
    """Single-pass longest-first substitution preventing chained double-replacement."""
    if not text or not term_map:
        return text, 0
    keys = sorted(term_map.keys(), key=len, reverse=True)
    # Use word boundary when key starts/ends with ASCII word chars, else exact literal match
    alts = []
    for k in keys:
        esc = re.escape(k)
        if re.match(r"^[A-Za-z0-9]", k):
            esc = r"(?<![A-Za-z0-9_])" + esc
        if re.search(r"[A-Za-z0-9]$", k):
            esc = esc + r"(?![A-Za-z0-9_])"
        alts.append(esc)
    pat = re.compile("|".join(alts))
    count = 0

    def _sub(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return term_map[m.group(0)]

    return pat.sub(_sub, text), count
