import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stat_core as sc


class TestOlsCorrCatPaired(unittest.TestCase):
    def test_ols_hc3_cook_reset(self):
        xs = [float(i) for i in range(1, 21)]
        ys = [2.0 + 3.0 * x + (0.2 if i % 2 else -0.2) for i, x in enumerate(xs)]
        res = sc.ols_regression(ys, {"x": xs})
        self.assertGreater(res["r2"], 0.99)
        slope = [c for c in res["coefficients"] if c["term"] == "x"][0]
        self.assertAlmostEqual(slope["estimate"], 3.0, places=2)
        self.assertLess(slope["p_hc3"], 1e-6)
        self.assertIsNotNone(res["reset2_p"])

    def test_correlation_pearson_and_spearman(self):
        x = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        y = [2.1, 3.9, 6.2, 7.8, 10.1, 12.2, 13.9, 16.1, 18.0, 20.3]
        p = sc.correlation_test(x, y, method="pearson")
        s = sc.correlation_test(x, y, method="spearman")
        self.assertGreater(p["r"], 0.99)
        self.assertGreater(s["r"], 0.99)
        self.assertLess(p["p"], 1e-5)

    def test_categorical_chi2_and_fisher(self):
        a = ["T"] * 12 + ["C"] * 12
        b = ["Y"] * 10 + ["N"] * 2 + ["Y"] * 2 + ["N"] * 10
        chi = sc.categorical_test(a, b, method="chi_square")
        fis = sc.categorical_test(a, b, method="fisher")
        self.assertLess(chi["p"], 0.01)
        self.assertLess(fis["p"], 0.01)
        self.assertGreater(chi["cramers_v"], 0.5)

    def test_paired_t_and_wilcoxon(self):
        pre = [10.0, 12.0, 11.5, 13.0, 14.0, 12.5, 11.0, 15.0]
        post = [13.2, 15.1, 14.8, 16.5, 17.1, 15.8, 14.2, 18.0]
        pt = sc.paired_test(post, pre, method="paired_t")
        wx = sc.paired_test(post, pre, method="wilcoxon")
        self.assertLess(pt["p"], 0.001)
        self.assertLess(wx["p"], 0.05)


if __name__ == "__main__":
    unittest.main()
