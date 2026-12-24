import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stat_core as sc


class TestTwoGroupAndZeroVariance(unittest.TestCase):
    def test_welch_t_known_values(self):
        a = [4, 7, 11, 13, 15, 18, 21, 23, 24]
        b = [8, 12, 15, 19, 20, 24, 30, 31, 33, 35]
        res = sc.two_group_test(a, b, "A", "B", method="welch_t", contrast="B-A")
        self.assertEqual(res["n_A"], 9)
        self.assertEqual(res["n_B"], 10)
        self.assertAlmostEqual(res["difference"], res["mean_B"] - res["mean_A"], places=8)
        self.assertGreater(res["t"], 1.5)
        self.assertTrue(0.0 < res["p"] < 0.2)
        self.assertLess(res["ci_low"], res["difference"])
        self.assertGreater(res["ci_high"], res["difference"])
        self.assertGreater(res["cohen_d"], 0.5)
        self.assertGreater(res["hedges_g"], 0.5)

    def test_zero_variance_returns_clean_nulls(self):
        a = [12.0] * 7
        b = [12.0] * 8
        res = sc.two_group_test(a, b, "A", "B", method="welch_t", contrast="B-A")
        self.assertTrue(res["zero_variance"])
        self.assertEqual(res["difference"], 0.0)
        for k in ("t", "df", "p", "cohen_d", "hedges_g", "ci_low", "ci_high"):
            self.assertIsNone(res[k])

    def test_single_constant_group_still_computes_welch(self):
        a = [5.0] * 6
        b = [7.0, 8.0, 9.0, 10.0, 11.0, 12.0]
        res = sc.two_group_test(a, b, "A", "B", method="welch_t", contrast="B-A")
        self.assertFalse(res["zero_variance"])
        self.assertTrue(math.isfinite(res["t"]))
        self.assertAlmostEqual(res["df"], 5.0, places=6)
        self.assertLess(res["p"], 0.01)

    def test_mann_whitney_rank_biserial(self):
        a = [1.0, 2.0, 2.5, 3.0, 4.0, 5.0]
        b = [10.0, 12.0, 15.0, 18.0, 20.0, 25.0]
        res = sc.two_group_test(a, b, "A", "B", method="mann_whitney", contrast="B-A")
        self.assertLess(res["p"], 0.01)
        self.assertAlmostEqual(res["rank_biserial"], 1.0, places=6)
        self.assertGreater(res["hodges_lehmann"], 5.0)


if __name__ == "__main__":
    unittest.main()
