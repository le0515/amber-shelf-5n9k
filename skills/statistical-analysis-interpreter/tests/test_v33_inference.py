import unittest, sys, tempfile, json, math
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stats_engine as e


class MatchedMethods(unittest.TestCase):
    def test_signed_rank_sensitivity_preserves_primary_and_excludes_zeros(self):
        diff = [0, 1, -1, 2, 3, 4]
        r, err, _ = self.calc({"x": [0] * len(diff), "y": diff}, "paired_t", x_col="x")
        self.assertFalse(err)
        w = r["wilcoxon"]
        self.assertEqual((w["n_nonzero"], w["zero_count"], w["statistic"]), (5, 1, 1.5))
        self.assertAlmostEqual(w["p_value"], 6 / 32)  # empty subset or either tied smallest rank, both tails
        self.assertEqual((r["recommended_test"], r["n_pairs"]), ("paired_t", 6))
        self.assertAlmostEqual(r["primary_p_value"], e._t_sf_two_sided(r["t_stat"], 5))
        self.assertIsNone(e._signed_rank([0, 0])["p_value"])
        self.assertEqual(e._signed_rank([1, -1] * 40)["p_value"], 1)
        self.assertAlmostEqual(e._signed_rank([1, 2, 3, 4, 5, 6])["p_value"], 2 / 64)

    def calc(self, content, kind, **kw):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            f = "trial.csv" if isinstance(content, str) else "trial.json"
            (p / f).write_text(
                content if isinstance(content, str) else json.dumps(content), encoding="utf8"
            )
            return e._run_analysis(
                dict(analysis_type=kind, source_rel=f, analysis_id="T", y_col="y", **kw), p
            )

    def test_ordinary_anova_stays_ordinary(self):
        data = [[1, 2, 3, 4, 5, 190], [2, 4, 6, 8, 10, 12], [3, 4, 4, 5, 6, 7]]
        full = [{"group": g, "y": v} for g, vals in enumerate(data) for v in vals]
        kw = dict(group_col="group", primary_test="one_way_anova")
        a, err, _ = self.calc(full, "multi_group_comparison", **kw)
        self.assertFalse(err)
        b, _, _ = self.calc({"rows": [x for x in full if x["y"] != 190]}, "multi_group_comparison", **kw)
        sn = a["sensitivity_without_iqr_outliers"]
        self.assertEqual(sn["primary_test"], "one_way_anova")
        self.assertAlmostEqual(sn["primary_p_trimmed"], b["primary_p_value"], places=12)
        self.assertNotAlmostEqual(sn["primary_p_trimmed"], sn["p_kw_trimmed"])

    def test_undefined_trimmed_variance(self):
        rows = [
            dict(g=g, y=v)
            for g, vs in enumerate([[1, 1, 1, 1, 1, 50], [2, 3, 3, 4, 4, 5], [4, 5, 6, 6, 7, 8]])
            for v in vs
        ]
        r, err, _ = self.calc(rows, "multi_group_comparison", group_col="g", primary_test="welch_anova")
        self.assertFalse(err)
        sn = r["sensitivity_without_iqr_outliers"]
        self.assertIsNone(sn["primary_p_trimmed"])
        self.assertIsNone(sn["significance_robust_alpha05"])
        self.assertTrue(sn["reason"])

    def test_posthoc_with_constant_groups(self):
        rows = [
            dict(g=g, y=v) for g, vs in enumerate([[1] * 6, [2] * 6, [1, 3, 4, 5, 7, 8]]) for v in vs
        ]
        r, err, _ = self.calc(rows, "multi_group_comparison", group_col="g")
        self.assertFalse(err)
        first = r["pairwise_posthoc"][0]
        self.assertIsNone(first["p_welch_holm"])
        self.assertIsNone(first["cohen_d"])
        self.assertGreater(first["p_mwu_holm"], 0)

    def test_small_trimmed_spearman(self):
        r, err, _ = self.calc(
            {"x": [1, 2, 3, 4, 5, 6, 7, 99], "y": [1, 2, 3, 4, 5, 6, 7, -100]},
            "correlation",
            x_col="x",
            primary_test="spearman",
        )
        self.assertFalse(err)
        sn = r["sensitivity_without_iqr_outliers"]
        self.assertAlmostEqual(sn["primary_p_trimmed"], 2 / math.factorial(7))
        self.assertTrue(sn["direction_consistent"])
        self.assertEqual(sn["spearman_method"], "exact_absolute_permutation")

    def test_long_pairs_match_by_id(self):
        s = "id,t,y\nb,post,8\na,pre,3\nc,pre,2\nb,pre,5\na,post,5\nd,post,-99\n,pre,5\nc,followup,8\n"
        kw = dict(
            condition_col="t",
            before_level="pre",
            after_level="post",
            pair_id="id",
            missing_tokens_by_column={"y": [-99]},
            units={"y": "mg"},
            practical_threshold=2,
        )
        r, err, _ = self.calc(s, "paired_t", **kw)
        self.assertFalse(err)
        self.assertEqual((r["n_pairs"], r["excluded_pairs"], r["mean_diff"]), (2, 2, 2.5))
        self.assertEqual(
            (r["included_source_rows"], r["excluded_rows"], r["source_row_count"]), (4, 4, 8)
        )
        self.assertEqual(r["practical_assessment"]["interval_relation"], "overlaps a threshold")
        self.assertTrue(self.calc(s + "a,pre,4\n", "paired_t", **kw)[1])

    def test_paired_units_and_independence(self):
        self.assertTrue(
            self.calc("x,y\n1,2\n2,4\n", "paired_t", x_col="x", units={"x": "mg", "y": "g"})[1]
        )
        self.assertTrue(
            self.calc("id,x,y\n1,1,2\n1,2,4\n2,3,7\n2,4,8\n", "correlation", x_col="x", unit_id="id")[1]
        )

    def test_families_adjust_separately(self):
        rows = [
            dict(family_id=g, primary_p_value=p, status="ok", inferential=True)
            for g, p in zip("AAAB", [0.02, 0.04, 0.4, 0.04])
        ]
        e._apply_holm_bonferroni(rows)
        self.assertEqual([r["multiple_testing_m"] for r in rows], [3, 3, 3, 1])
        self.assertEqual([r["p_value_holm"] for r in rows], [0.06, 0.08, 0.4, 0.04])
        self.assertAlmostEqual(rows[1]["p_value_bh"], 0.06)
        self.assertEqual(rows[3]["p_value_bh"], 0.04)

    def test_hc3_simple_linear_and_leverage(self):
        x = [0, 1, 2, 3, 4, 5]
        y = [2, 3, 4, 8, 8, 13]
        r, err, _ = self.calc(dict(x=x, y=y), "ols_regression", x_cols=["x"])
        self.assertFalse(err)
        a, b = r["coefficients"]
        sxx = sum((t - 2.5) ** 2 for t in x)
        ss = sum(
            (
                (t - 2.5)
                / sxx
                * (v - a["estimate"] - b["estimate"] * t)
                / (1 - 1 / 6 - (t - 2.5) ** 2 / sxx)
            )
            ** 2
            for t, v in zip(x, y)
        )
        self.assertAlmostEqual(b["se_hc3"], math.sqrt(ss), 12)
        r, err, _ = self.calc(dict(x=[0, 0, 0, 0, 0, 1], y=y), "ols_regression", x_cols=["x"])
        self.assertFalse(r["hc3"]["available"])

    def test_malformed_table_and_denominators(self):
        self.assertTrue(self.calc([{"x": 1, "y": 3}, {"y": 4}], "descriptive")[1])
        self.assertTrue(self.calc({"x": [1, 2], "y": [4]}, "descriptive")[1])
        r, err, _ = self.calc("x,y\n1,2\n2,3\n3,1e-400\n4,\n", "correlation", x_col="x")
        self.assertFalse(err)
        self.assertEqual((r["n_included"], r["excluded_rows"]), (2, 2))
        self.assertEqual(r["field_audit"]["y"], dict(missing=1, invalid_numeric=1))


if __name__ == "__main__":
    unittest.main()
