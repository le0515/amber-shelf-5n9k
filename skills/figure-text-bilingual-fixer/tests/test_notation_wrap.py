#!/usr/bin/env python3
"""Verify non-splittable scientific notation, compound units, p-values, and CI wrapping."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from typeset import layout


class Measure:
    def textlength(self, text, font=None):
        return len(text)


class NotationWrapTests(unittest.TestCase):
    def wrap(self, value, lead="Reading "):
        return layout(Measure(), None, lead + value, len(value) + 1)

    def test_power_and_unit(self):
        for s in ("1.20×10⁻³ mW", "2.4 × 10⁻³ mW", "1.20 × 10⁺⁵ Pa", "3.6 × 10^-2 mV"):
            with self.subTest(s=s):
                self.assertIn(s, self.wrap(s))

    def test_compound_units(self):
        for s in ("5.0 × 10⁻³ mol L⁻¹", "10 mA cm⁻²"):
            with self.subTest(s=s):
                self.assertIn(s, self.wrap(s))

    def test_statistical_thresholds_and_ci(self):
        for s in ("p < 0.001", "P ≤ 0.05", "p = .002", "p >= 0.975", "95% CI", "n = 6"):
            with self.subTest(s=s):
                self.assertIn(s, self.wrap(s, "Test "))

    def test_plain_text_and_manual_breaks(self):
        self.assertEqual(layout(Measure(), None, "Group A and Group B", 8), "Group A\nand\nGroup B")
        s = "Yield 2.4 × 10⁻³ mW\np < 0.001"
        self.assertEqual(layout(Measure(), None, s, 65), s)

    def test_uncertainty_and_existing_units(self):
        for s in ("18.3 ± 0.5 mW", "7 +/- 2 mg", "35 °C"):
            with self.subTest(s=s):
                self.assertIn(s, self.wrap(s))

    def test_oversized_tokens_still_wrap_losslessly(self):
        s = "Reading 2.4 × 10⁻³ mW"
        wrapped = layout(Measure(), None, s, 8)
        self.assertTrue(all(len(q) <= 8 for q in wrapped.splitlines()))
        self.assertEqual("".join(wrapped.split()), "".join(s.split()))


if __name__ == "__main__":
    unittest.main()
