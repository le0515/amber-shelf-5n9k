import sys, tempfile, unittest, math
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import stats_engine as engine


class ScientificCases(unittest.TestCase):
    def compute(self, kind, rows, **spec):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path/"sample.csv").write_text("x,y\n"+"".join(f"{x},{y}\n" for x,y in rows),encoding="utf8")
            opts = dict(source_rel="sample.csv", y_col="y",analysis_type=kind,**spec)
            if kind in ("descriptive","multi_group_comparison","two_group_comparison"):
                opts["group_col"] = "x"
            else:
                opts["x_col"]="x"
            r,errs,w = engine._run_analysis(opts,path)
            self.assertEqual(errs,[])
            return r

    def test_column_specific_markers_and_units(self):
        r = self.compute("descriptive",[("NA",1),("NA",3),("B",-999.0),("C","bad")],
                         missing_tokens_by_column={"x":[],"y":[-999]},units={"y":"mg"})
        self.assertEqual(r["by_group"]["NA"]["mean"],2)
        self.assertEqual(r["field_audit"]["y"],dict(missing=1,invalid_numeric=1))
        self.assertEqual(r["excluded_rows"],2)
        self.assertEqual(r["units"],{"y":"mg"})

    def test_missing_marker_before_pairing(self):
        r = self.compute("paired_t",[(1,3),(-999,2),(2,3),(3,-999)],missing_tokens=[-999])
        self.assertEqual((r["n_pairs"],r["mean_diff"],r["excluded_pairs"]),(2,1.5,2))
        self.assertIn("Cohen",r["primary_effect_size"])

    def test_preserve_micro_endpoints(self):
        r = self.compute("two_group_comparison",zip("AAABBB",[1e-9,2e-9,3e-9,4e-9,5e-9,6e-9]))
        self.assertEqual(r["stats_a"]["median"],2e-9)
        self.assertAlmostEqual(r["welch_t"]["mean_diff"],-3e-9,places=20)
        self.assertLess(r["welch_t"]["ci95_diff"][1],0)

    def test_spearman_four_perfect_pairs(self):
        r = self.compute("correlation",enumerate([4,3,2,1]),primary_test="spearman")
        self.assertEqual(r["spearman"]["permutations"],24)
        self.assertEqual(r["primary_p_value"],2/24)
        self.assertEqual(r["spearman"]["rho"],-1)

    def test_spearman_ties_count_labeled_pairs(self):
        r=self.compute("correlation",zip([1,1,2,2],[1,1,2,2]),primary_test="spearman")
        self.assertEqual(r["spearman"]["extreme_permutations"],8)
        self.assertAlmostEqual(r["primary_p_value"],1/3)

    def test_group_with_zero_or_one_response(self):
        for v in ["NA",42]:
            r=self.compute("multi_group_comparison",zip("AABBC",[1,2,2,4,v]))
            self.assertEqual(r["status"],"insufficient_sample")
            self.assertIn("C",r["group_counts"])
            self.assertFalse(r["inferential"])

    def test_undefined_variance_not_in_holm_family(self):
        r=self.compute("multi_group_comparison",zip("AABBCC",[1]*6))
        z=self.compute("ols_regression",enumerate([1]*8))
        p=self.compute("ols_regression",enumerate(range(7)))
        t=self.compute("paired_t",[(1,3),(2,3),(5,4)])
        engine._apply_holm_bonferroni([r,z,p,t])
        self.assertEqual([r["status"],z["status"],p["status"]],["zero_variance","zero_variance","perfect_fit"])
        self.assertEqual(t["multiple_testing_m"],1)
        for record in [r,z,p]:
            self.assertNotIn("primary_p_value",record)

    def test_ols_location_invariance(self):
        y=[1,3,6,8,9,11]
        a,b=[self.compute("ols_regression",zip(range(i,i+6),y)) for i in (0,10**10)]
        self.assertAlmostEqual(b["coefficients"][1]["estimate"],2)
        self.assertAlmostEqual(a["primary_p_value"],b["primary_p_value"])
        self.assertAlmostEqual(a["coefficients"][1]["se"],b["coefficients"][1]["se"])

    def test_welch_groups_and_spread(self):
        samples=[(k,x*scale) for k,scale in zip("ABC",[1,10,30]) for x in range(10)]
        r=self.compute("multi_group_comparison",samples,primary_test="welch_anova")
        self.assertLess(r["levene_median"]["p_value"],.05)
        self.assertEqual(r["primary_p_value"],r["welch_anova"]["p_value"])
        self.assertNotEqual(r["primary_p_value"],r["one_way_anova"]["p_value"])
        self.assertEqual(r["n_included"],30)

    def test_ols_preserves_small_slopes(self):
        r=self.compute("ols_regression",zip(range(6),[v*1e-10 for v in (1,3,6,8,9,11)]))
        self.assertTrue(math.isclose(r["coefficients"][1]["estimate"],2e-10,rel_tol=1e-10))
        self.assertGreater(r["coefficients"][1]["se"],0)

if __name__=="__main__":
    unittest.main()

