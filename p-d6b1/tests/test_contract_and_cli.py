import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stat_cli
import verify_recompute


class TestContractRecomputeAndCli(unittest.TestCase):
    def test_strict_allowed_files_contract_zero_hygiene(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "input"
            work = Path(td) / "work"
            out = Path(td) / "output"
            inp.mkdir()
            (inp / "study.csv").write_text(
                "sid,arm,eligible,response\n"
                "A1,A,1,10\nA2,A,1,12\nA3,A,1,14\nA4,A,1,16\n"
                "B1,B,1,18\nB2,B,1,20\nB3,B,1,22\nB4,B,1,24\n"
                "M1,A,1,-999\nX1,B,0,500\n",
                encoding="utf-8",
            )
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "STRICT-01",
                    "task": "Two-sided Welch t-test B minus A.",
                    "output_contract": {
                        "required_files": ["stats.json", "report.md"],
                        "allowed_files": ["stats.json", "report.md"],
                        "fields": {"stats.json": ["n_A", "n_B", "mean_A", "mean_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high"]},
                        "report": "key = value per line",
                    },
                }),
                encoding="utf-8",
            )
            rc = stat_cli.main(["analyze", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)])
            self.assertEqual(rc, 0)
            # Only allowed_files in output directory (0 hygiene penalty)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["report.md", "stats.json"])
            v = verify_recompute.verify_run(inp, out, work)
            self.assertTrue(v["passed"], v)
            rc_fin = stat_cli.main(["finalize", "--case", str(inp / "case.json"), "--out", str(out), "--evidence", str(work / "analysis_evidence.json")])
            self.assertEqual(rc_fin, 0)
            self.assertFalse((out / "result.json").exists())

    def test_harbor_open_contract_writes_result_json_and_sqlite(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "input"
            work = Path(td) / "work"
            out = Path(td) / "output"
            inp.mkdir()
            db = inp / "study.sqlite"
            con = sqlite3.connect(db)
            con.executescript(
                "CREATE TABLE measurements(sid TEXT PRIMARY KEY, response REAL);"
                "CREATE TABLE roster(sid TEXT PRIMARY KEY, arm TEXT, eligible INTEGER);"
            )
            for i in range(6):
                con.execute("INSERT INTO measurements VALUES (?,?)", (f"A{i}", 10.0 + i))
                con.execute("INSERT INTO roster VALUES (?,?,?)", (f"A{i}", "A", 1))
                con.execute("INSERT INTO measurements VALUES (?,?)", (f"B{i}", 15.0 + i))
                con.execute("INSERT INTO roster VALUES (?,?,?)", (f"B{i}", "B", 1))
            con.commit()
            con.close()
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "HARBOR-SQLITE-01",
                    "task": "Analyze read-only sqlite study.",
                    "output_contract": {"required_files": ["stats.json", "report.md"]},
                }),
                encoding="utf-8",
            )
            rc = stat_cli.main(["analyze", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)])
            self.assertEqual(rc, 0)
            self.assertTrue((out / "result.json").exists())
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertTrue(res["artifacts"]["all_present"])
            self.assertEqual(res["status"], "completed")
            v = verify_recompute.verify_run(inp, out, work)
            self.assertTrue(v["passed"], v)


if __name__ == "__main__":
    unittest.main()
