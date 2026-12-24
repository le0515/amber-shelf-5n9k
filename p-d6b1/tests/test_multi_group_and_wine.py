import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stat_core as sc


class TestMultiGroupAndWineCoded(unittest.TestCase):
    def test_wine_style_integer_coded_group_protected(self):
        rows = []
        for i in range(15):
            rows.append({"cultivar": 1, "alcohol": 13.7 + 0.05 * i, "proline": 1100 + 10 * i})
            rows.append({"cultivar": 2, "alcohol": 12.2 + 0.04 * i, "proline": 520 + 8 * i})
            rows.append({"cultivar": 3, "alcohol": 13.1 + 0.03 * i, "proline": 640 + 7 * i})
        cols = ["cultivar", "alcohol", "proline"]
        roles = sc.infer_column_roles(cols, rows)
        self.assertEqual(roles["cultivar"], "categorical_coded")
        self.assertEqual(roles["alcohol"], "numeric")

    def test_three_group_anova_and_holm_posthoc(self):
        groups = {
            "1": [13.5, 13.8, 14.0, 13.7, 13.9, 14.1, 13.6],
            "2": [12.1, 12.3, 12.0, 12.4, 12.2, 12.5, 11.9],
            "3": [13.0, 13.1, 13.2, 12.9, 13.3, 13.0, 13.1],
        }
        res = sc.multi_group_test(groups, method="anova")
        self.assertLess(res["p"], 1e-4)
        self.assertGreater(res["effect_size"], 0.7)
        self.assertEqual(len(res["posthoc"]), 3)
        for pw in res["posthoc"]:
            self.assertGreaterEqual(pw["p_holm"], pw["p_raw"])

    def test_kruskal_and_welch_anova(self):
        groups = {
            "G1": [1.0, 1.2, 1.5, 1.8, 2.0, 2.1],
            "G2": [5.0, 5.5, 6.0, 6.2, 7.0, 18.0],
            "G3": [12.0, 13.0, 14.0, 15.0, 16.0, 17.0],
        }
        kr = sc.multi_group_test(groups, method="kruskal")
        wa = sc.multi_group_test(groups, method="welch_anova")
        self.assertLess(kr["p"], 0.01)
        self.assertLess(wa["p"], 0.01)
        self.assertEqual(len(kr["posthoc"]), 3)


if __name__ == "__main__":
    unittest.main()
