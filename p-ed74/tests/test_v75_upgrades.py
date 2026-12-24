#!/usr/bin/env python3
"""Targeted v7.5.0 regression tests for figure-series-style-unifier (G01)."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "series_style_engine.py"


def run_eng(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(ENGINE), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40,
    )


class TestV75SeriesUpgrades(unittest.TestCase):
    def test_01_symbol_fidelity_zero_overlap_and_role_palette(self) -> None:
        """01-03 scenario: supplied <symbol> preserves original colors/rx/stroke, no icon-text overlap, no fill==stroke, marker syncs."""
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            sdir = inp / "series"
            sdir.mkdir(parents=True)

            # Supplied tube icon with distinct blue body/cap & small rx=3
            (sdir / "sample_tube.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 60">'
                '<rect id="cap" x="12" y="2" width="16" height="10" rx="3" fill="#3d85c6" stroke="#1c4587" stroke-width="1.5"/>'
                '<rect id="body" x="10" y="12" width="20" height="42" rx="4" fill="#6fa8dc" stroke="#1c4587" stroke-width="1.5"/>'
                '</svg>',
                encoding="utf-8",
            )
            # Series panel with card+icon+bottom text, marker arrow, pastel card fill, and dark gray text
            (sdir / "series_a.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="300" viewBox="0 0 600 300">'
                '<defs><marker id="arr" markerWidth="10" markerHeight="10" refX="8" refY="4" orient="auto">'
                '<path d="M0,0 L8,4 L0,8 z" fill="#ff00aa"/></marker></defs>'
                '<rect width="100%" height="100%" fill="#f0f0f0"/>'
                '<g id="sample_tube">'
                '  <rect x="30" y="40" width="140" height="150" rx="4" fill="#eef5fc" stroke="#2266aa" stroke-width="2"/>'
                '  <circle cx="100" cy="95" r="28" fill="#cc3333" stroke="#991111" stroke-width="2"/>'
                '  <text x="100" y="175" font-size="14" fill="#333333" text-anchor="middle">Sample Tube</text>'
                '</g>'
                '<line id="arrow_1" x1="170" y1="115" x2="290" y2="115" stroke="#888888" stroke-width="2" marker-end="url(#arr)"/>'
                '<rect id="card_b" x="300" y="40" width="160" height="150" rx="5" fill="#e87a1e" stroke="#d9751b" stroke-width="2"/>'
                '<text x="380" y="120" font-size="14" fill="#444444" text-anchor="middle">Output 10 ml at 37 C</text>'
                '</svg>',
                encoding="utf-8",
            )
            (sdir / "style.json").write_text(json.dumps({
                "font": "DejaVu Sans",
                "palette": {"primary": "#2F5D8A", "secondary": "#D9822B", "accent": "#3F8F73", "background": "#FBFCFE"},
                "stroke_width": 2,
                "corner_radius": 8,
            }), encoding="utf-8")
            (sdir / "assets_map.json").write_text(json.dumps({
                "objects": {"sample_tube": {"file": "sample_tube.svg", "labels": ["Sample Tube"]}},
                "required_counts": {"series_a": {"sample_tube": 1}},
            }), encoding="utf-8")
            # Reversed header + multi-alias + canonical-containing-source + unit normalization
            (sdir / "terms.csv").write_text(
                "canonical,aliases\n"
                "mL,ml; ML\n"
                "°C,C\n"
                "PBS buffer,PBS\n",
                encoding="utf-8",
            )
            (inp / "case.json").write_text(json.dumps({
                "case_id": "G01_V75_TEST",
                "output_contract": {
                    "series_a": {"type": "path", "required": True, "value": "series_a.svg"},
                    "style_config": {"type": "path", "required": True, "value": "style_config.json"},
                },
            }), encoding="utf-8")

            r_init = run_eng("init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out))
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            digest = (wk / "corpus-digest.md").read_text(encoding="utf-8")
            self.assertIn("slots=", digest)
            self.assertIn("font_sizes=", digest)

            spec_p = wk / "series-spec.starter.json"
            r_bld = run_eng("build", "--spec", str(spec_p), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out), "--strict")
            self.assertEqual(r_bld.returncode, 0, r_bld.stdout + r_bld.stderr)

            svg_out = (out / "series_a.svg").read_text(encoding="utf-8")
            root_el = ET.fromstring(svg_out)

            # 1. Supplied <symbol> preserved original blue colors & small rx=3 (NOT turned green or ovaled to rx=8!)
            sym = next((e for e in root_el.iter() if e.tag.split("}")[-1] == "symbol"), None)
            self.assertIsNotNone(sym)
            self.assertEqual(sym.get("overflow"), "visible")
            sym_xml = ET.tostring(sym, encoding="unicode")
            self.assertIn("#3d85c6", sym_xml.lower())
            self.assertIn("#6fa8dc", sym_xml.lower())
            self.assertIn('rx="3"', sym_xml)

            # 2. Card rect preserved inside #sample_tube AND icon placed strictly above bottom text (zero overlap!)
            st_cfg = json.loads((out / "style_config.json").read_text(encoding="utf-8"))
            ca = st_cfg["consistency_audit"]
            self.assertTrue(ca["visual_geometry_audit"]["passed"], ca["visual_geometry_audit"])
            self.assertEqual(ca["off_palette_colors_by_panel"], {})
            self.assertTrue(ca["asset_count_audit"]["passed"], ca["asset_count_audit"])

            # 3. Terms unit normalization (10 ml -> 10 mL, 37 C -> 37 °C) succeeded cleanly without panel_check crash!
            self.assertIn("10 mL at 37 °C", svg_out)
            self.assertEqual(ca["remaining_source_terms"], {})

            # 4. Marker arrowhead synced to connector color (not #ff00aa!)
            m_path = next(e for e in root_el.iter() if e.tag.split("}")[-1] == "marker").find("{http://www.w3.org/2000/svg}path")
            self.assertNotEqual(m_path.get("fill").lower(), "#ff00aa")

            # 5. Reusable configs are genuinely populated (not empty dicts!)
            self.assertTrue(len(st_cfg["color_remapping"]) >= 2)
            am_cfg = json.loads((out / "asset_mapping.json").read_text(encoding="utf-8"))
            self.assertIn("series_a.svg", am_cfg["asset_bindings"])

    def test_02_external_image_svg_inlined_and_pbs_idempotent(self) -> None:
        """External <image href='icon.svg'/> auto-inlines cleanly and PBS -> PBS buffer never double-replaces."""
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "icon.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#2f5d8a"/></svg>',
                encoding="utf-8",
            )
            (inp / "series_a.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200" viewBox="0 0 400 200">'
                '<rect width="400" height="200" fill="#ffffff"/>'
                '<image id="ic1" x="20" y="20" width="48" height="48" href="icon.svg"/>'
                '<text x="100" y="50" font-size="14" fill="#222222">Wash with PBS and PBS buffer</text>'
                '</svg>',
                encoding="utf-8",
            )
            (inp / "style.json").write_text(json.dumps({"font_family": "DejaVu Sans", "background": "#FFFFFF", "primary": "#2F5D8A"}), encoding="utf-8")
            (inp / "terms.csv").write_text("source,target\nPBS,PBS buffer\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "G01_INLINE_PBS"}), encoding="utf-8")

            self.assertEqual(run_eng("init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out)).returncode, 0)
            spec = json.loads((wk / "series-spec.starter.json").read_text(encoding="utf-8"))
            spec["target_svgs"] = ["series_a.svg"]
            (wk / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
            r_bld = run_eng("build", "--spec", str(wk / "spec.json"), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out), "--strict")
            self.assertEqual(r_bld.returncode, 0, r_bld.stdout + r_bld.stderr)

            out_svg = (out / "series_a.svg").read_text(encoding="utf-8")
            self.assertIn("Wash with PBS buffer and PBS buffer", out_svg)
            self.assertNotIn("PBS buffer buffer", out_svg)
            self.assertIn("<symbol", out_svg)
            st_cfg = json.loads((out / "style_config.json").read_text(encoding="utf-8"))
            self.assertEqual(st_cfg["consistency_audit"]["remaining_source_terms"], {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
