import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stat_cli
import stat_core as sc
import verify_recompute


class TestRecomputeAndSvg(unittest.TestCase):
    def test_svg_hash_and_drift_detection(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "input"
            work = Path(td) / "work"
            out = Path(td) / "output"
            inp.mkdir()
            (inp / "study.csv").write_text(
                "sid,arm,eligible,response\n"
                "A1,A,1,5\nA2,A,1,6\nA3,A,1,7\nA4,A,1,8\n"
                "B1,B,1,9\nB2,B,1,10\nB3,B,1,11\nB4,B,1,12\n",
                encoding="utf-8",
            )
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "DRIFT-01",
                    "task": "Welch t-test B minus A",
                    "output_contract": {
                        "required_files": ["stats.json", "report.md"],
                        "fields": {"stats.json": ["n_A", "n_B", "mean_A", "mean_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high"]},
                        "report": "key = value per line",
                    },
                }),
                encoding="utf-8",
            )
            stat_cli.main(["analyze", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)])
            v1 = verify_recompute.verify_run(inp, out, work)
            self.assertTrue(v1["passed"], v1)
            # Ensure zero uncomputed digits in strict key=value report prose
            rep_txt = (out / "report.md").read_text(encoding="utf-8")
            non_kv = "\n".join(ln for ln in rep_txt.splitlines() if "=" not in ln)
            self.assertFalse(any(ch.isdigit() for ch in non_kv), f"Unexpected digits in strict report prose: {non_kv}")
            # Tamper report.md and verify recomputer catches drift
            rep = out / "report.md"
            rep.write_text(rep.read_text(encoding="utf-8").replace("mean_A = 6.5", "mean_A = 99.9"), encoding="utf-8")
            v2 = verify_recompute.verify_run(inp, out, work)
            self.assertFalse(v2["passed"])
            self.assertFalse(v2["report_trace_ok"])

    def test_derivations_and_duplicate_sensitivity(self):
        rows = [
            {"id": "1", "arm": "A", "a": "10", "b": "2"},
            {"id": "1", "arm": "A", "a": "10", "b": "2"},
            {"id": "2", "arm": "A", "a": "14", "b": "2"},
            {"id": "3", "arm": "B", "a": "20", "b": "2"},
            {"id": "4", "arm": "B", "a": "24", "b": "2"},
        ]
        der = sc.apply_derivations(rows, [{"name": "r", "type": "ratio", "numerator": "a", "denominator": "b"}])
        self.assertEqual(der[0]["r"], 5.0)
        self.assertEqual(der[3]["r"], 10.0)
        svg, h = sc.render_group_svg("Test", {"A": [5.0, 7.0], "B": [10.0, 12.0]}, "r")
        self.assertIn(h, svg)


if __name__ == "__main__":
    unittest.main()
