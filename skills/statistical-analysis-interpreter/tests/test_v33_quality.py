from pathlib import Path
import csv, unittest, tempfile, sys, statistics

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stats_engine as e


class NumericalScales(unittest.TestCase):
    def compute(self, rows, **kw):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            with (p / "t.csv").open("w", encoding="utf8", newline="") as f:
                csv.writer(f).writerows([["id", "x", "y"], *rows])
            task = dict(
                analysis_id="Q", analysis_type="correlation", x_col="x", y_col="y", source_rel="t.csv"
            )
            task.update(kw)
            return e._run_analysis(task, p)

    def test_scale_invariance(self):
        x = list(range(1, 10))
        y = [2, 1, 5, 8, 4, 3, 7, 9, 6]
        answer = statistics.correlation(x, y)
        for mul in [1e-155, 1, 1e115, 1e-90]:
            r, err, _ = self.compute([(i, a * mul, b * mul) for i, (a, b) in enumerate(zip(x, y))])
            self.assertFalse(err, err)
            self.assertAlmostEqual(r["pearson"]["r"], answer, places=12)
            self.assertTrue(r["rows_reconciled"])
            self.assertAlmostEqual(
                e._moments([a * mul for a in x])["excess_kurtosis"],
                e._moments(x)["excess_kurtosis"],
                places=4,
            )

    def test_counts_and_dedup(self):
        rows = [(1, 0, 1), (1, 0, 1), (2, 1, 4), (3, 2, 6), (4, 3, 10), (5, "", 8)]
        r, err, _ = self.compute(rows, deduplicate_exact=True)
        self.assertFalse(err)
        self.assertEqual(
            (r["source_row_count"], r["n_included"], r["dedup_removed"], r["excluded_rows"]),
            (6, 4, 1, 1),
        )
        self.assertTrue(self.compute(rows, reported_n="6")[1])
        self.assertTrue(self.compute(rows, deduplicate_exact="false")[1])

    def test_missing_independent_unit(self):
        rows = [(1, 0, 1), ("", 1, 4), (3, 2, 6), (4, 3, 10)]
        self.assertTrue(self.compute(rows, unit_id="id")[1])

    def test_numeric_groups(self):
        self.assertIsNone(e._to_float("1,25"))
        self.assertEqual(e._to_float("1,250.3"), 1250.3)
        self.assertIsNone(e._to_float("1_000"))

    def test_no_claim_for_unavailable_interval(self):
        rows = [(1, 0, 1), (2, 1, 4), (3, 2, 6), (4, 3, 10)]
        r, err, _ = self.compute(rows, primary_test="spearman", practical_threshold=0.3)
        self.assertFalse(err)
        self.assertIn("No interval", e._summary(r))


if __name__ == "__main__":
    unittest.main()
