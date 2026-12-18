#!/usr/bin/env python3
"""Targeted v5.0.0 unit tests for figure-text-bilingual-fixer:
1. Clean 3-step championship CLI (init, composite/guard-composite, build) with ZERO prompt/observations clutter.
2. Single-font cmap-proven U+2212 minus & micro fallback (zero tofu boxes, zero cross-font mixing) + strict build pass.
3. Composite per-box metrics, outside_changed_pixels == 0, protected_boxes drift, dual report filename tolerance,
   optional-field resilience, boolean validation.json passed, atomic unit wrap, and /app/output hygiene.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "label_fix_guard.py"
TYPESET = SKILL_DIR / "scripts" / "typeset.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import typeset as ts


def _make_fig(path: Path) -> None:
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
    im = Image.new("RGB", (560, 220), (246, 248, 250))
    d = ImageDraw.Draw(im)
    d.line((250, 110, 330, 110), fill=(20, 95, 145), width=4)
    d.polygon([(326, 102), (344, 110), (326, 118)], fill=(20, 95, 145))
    d.rectangle([20, 40, 230, 120], outline=(90, 105, 120), width=1)
    d.text((40, 70), "Old Shift", fill=(20, 30, 45))
    d.rectangle([360, 40, 540, 120], outline=(90, 105, 120), width=1)
    d.text((385, 70), "Old Rate", fill=(20, 30, 45))
    im.save(path, dpi=(150, 150))


class TestBilingualFixerV5Upgrades(unittest.TestCase):
    def test_clean_3step_cli_has_zero_prompt_or_observations_clutter(self):
        r = subprocess.run(
            [sys.executable, "-B", str(ENGINE), "--help"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out_help = r.stdout + r.stderr
        for cmd in ("init", "composite", "guard-composite", "build"):
            self.assertIn(cmd, out_help)
        self.assertNotIn("prompt", out_help.lower())
        self.assertNotIn("observations", out_help.lower())
        guard_src = ENGINE.read_text(encoding="utf-8")
        self.assertNotIn("observations.json", guard_src)
        self.assertNotIn("cmd_prompt", guard_src)

    def test_single_font_cmap_symbol_fallback_u2212_and_micro_end_to_end(self):
        # Direct helper check: preserves U+2212 when present; falls back ONLY when missing in single font cmap
        full_cmap = {ord(c) for c in "0123456789.-−µμm ()p<"}
        t_keep, fb_keep = ts._apply_single_font_symbol_fallback("−5.0 µm", full_cmap)
        self.assertEqual(t_keep, "−5.0 µm")
        self.assertEqual(fb_keep, [])

        no_u2212_no_u00b5 = full_cmap - {0x2212, 0x00B5}
        t_fb, fb_list = ts._apply_single_font_symbol_fallback("−5.0 µm", no_u2212_no_u00b5)
        self.assertEqual(t_fb, "-5.0 μm")
        self.assertEqual(len(fb_list), 2)
        self.assertEqual(fb_list[0]["from"], "\u2212")
        self.assertEqual(fb_list[0]["to"], "-")

        # End-to-end Track B typeset + strict build with simulated single font lacking U+2212 & U+00B5
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_fig(inp / "original.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "G04_V5_CMAP"}), encoding="utf-8")

            disc = ts.discover_fonts()
            lat = disc.get("recommended_latin") or disc.get("recommended_cjk")
            self.assertIsNotNone(lat)
            font_path = str(lat["path"])
            font_idx = int(lat.get("font_index", 0))
            real_cmap = ts._font_cmap(font_path, font_idx)
            # Only test U+2212 fallback if ASCII '-' is present; also test micro swap if Greek mu is in real_cmap
            sim_cmap = set(real_cmap) if real_cmap is not None else {ord(c) for c in "0123456789.- mW()p<"}
            sim_cmap.discard(0x2212)
            want_text = "−12.5 mW (p < 0.001)"
            if 0x03BC in sim_cmap:
                sim_cmap.discard(0x00B5)
                want_text = "−12.5 µm (p < 0.001)"

            spec = {
                "case_id": "G04_V5_CMAP",
                "edit_mode": "typeset",
                "typeset_report": "layout.json",
                "requested_language_mode": "en",
                "font_file": font_path,
                "font_index": font_idx,
                "min_px": 10,
                "max_px": 20,
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "labels": [
                    {
                        "label_id": "LBL01",
                        "original_text": "Old Shift",
                        "expected_text": want_text,
                        "box": [25, 45, 225, 115],
                        "background": "auto",
                        "verified_in_figure": True,
                    }
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            with mock.patch.object(ts, "_font_cmap", return_value=sim_cmap):
                res_ts = ts.compose(inp / "original.png", spec, out / "figure.png")
            (work / "layout.json").write_text(json.dumps(res_ts, ensure_ascii=False, indent=2), encoding="utf-8")

            reg = res_ts["regions"][0]
            self.assertEqual(reg["glyph_check"], "cmap_symbol_fallback")
            self.assertTrue(any(f["from"] == "\u2212" and f["to"] == "-" for f in reg.get("symbol_fallbacks", [])))
            self.assertNotIn("\u2212", reg["text"])
            self.assertIn("-12.5", reg["text"])

            # Strict build accepts single-font documented symbol fallback seamlessly
            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertIs(val["passed"], True)

    def test_3step_composite_per_box_metrics_protected_drift_dual_report_and_hygiene(self):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_fig(inp / "original.png")

            # Simulated model edit with global drift + updates in both boxes
            with Image.open(inp / "original.png") as raw:
                ed = raw.convert("RGB").point(lambda v: max(0, v - 6))
            d = ImageDraw.Draw(ed)
            d.rectangle([25, 45, 225, 115], fill=(240, 242, 244))
            d.text((38, 70), "10 mA cm-2 (n = 12)", fill=(15, 25, 40))
            d.rectangle([365, 45, 535, 115], fill=(240, 242, 244))
            d.text((385, 70), "95% CI", fill=(15, 25, 40))
            ed.save(work / "model_edited.png")

            (inp / "case.json").write_text(json.dumps({"case_id": "G04_V5_3STEP"}), encoding="utf-8")
            (inp / "terms.json").write_text(
                json.dumps({"terms": [{"source": "Old Shift", "target": "10 mA cm⁻² (n = 12)"}, {"source": "Old Rate", "target": "95% CI"}]}),
                encoding="utf-8",
            )

            # Step 1: init
            r1 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)

            spec = {
                "case_id": "G04_V5_3STEP",
                "edit_mode": "model_composite",
                "composite_report": "composite-report.json",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[245, 95, 350, 125]],
                "labels": [
                    {"label_id": "LBL01", "original_text": "Old Shift", "expected_text": "10 mA cm⁻² (n = 12)", "box": [25, 45, 225, 115], "verified_in_figure": True},
                    {"label_id": "LBL02", "original_text": "Old Rate", "expected_text": "95% CI", "box": [365, 45, 535, 115], "verified_in_figure": True},
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            # Step 2: composite (custom report-name composite_report.json -> BOTH hyphen & underscore reports written!)
            r2 = subprocess.run(
                [
                    sys.executable, "-B", str(ENGINE), "composite",
                    "--source", str(inp / "original.png"), "--edited", str(work / "model_edited.png"),
                    "--spec", str(sp), "--output", str(out / "figure.png"), "--work", str(work),
                    "--feather", "3", "--tone-match", "--report-name", "composite_report.json",
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertTrue((work / "composite_report.json").is_file())
            self.assertTrue((work / "composite-report.json").is_file())
            crep = json.loads((work / "composite_report.json").read_text(encoding="utf-8"))
            self.assertEqual(crep["outside_changed_pixels"], 0)
            self.assertEqual(len(crep["per_box_metrics"]), 2)
            self.assertTrue(all(m_b["changed_pixels"] > 0 for m_b in crep["per_box_metrics"]))
            self.assertTrue(crep["protected_drift"]["zero_drift"])
            self.assertEqual(crep["protected_drift"]["after_changed_pixels"], 0)
            self.assertGreater(crep["protected_drift"]["raw_changed_pixels"], 0)

            # Remove hyphenated copy to prove build tolerates composite-report.json -> composite_report.json fallback!
            (work / "composite-report.json").unlink()
            # Plant wrong-language stray file in /app/output to verify hygiene cleanup
            (out / "figure_bilingual.png").write_bytes((work / "model_edited.png").read_bytes())

            # Step 3: build + verify
            r3 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            self.assertFalse((out / "figure_bilingual.png").exists())
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertIs(val["passed"], True)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")

            rv = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True)
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)

            # Minimal spec omitting optional fields never crashes and always emits bool passed in validation.json
            min_spec = {
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "labels": spec["labels"],
            }
            sp_min = work / "min-spec.json"
            sp_min.write_text(json.dumps(min_spec, ensure_ascii=False), encoding="utf-8")
            r_min = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp_min), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_min.returncode, 0, r_min.stdout + r_min.stderr)
            val_min = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertIsInstance(val_min["passed"], bool)
            self.assertTrue(val_min["passed"])


if __name__ == "__main__":
    unittest.main()
