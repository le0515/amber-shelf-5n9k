import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stat_core as sc


class TestLoadersAndLedgers(unittest.TestCase):
    def test_four_ledgers_and_true_zero(self):
        rows = [
            {"sid": "S1", "arm": "A", "val": "0"},
            {"sid": "S2", "arm": "A", "val": "10.0"},
            {"sid": "S3", "arm": "A", "val": "11.0"},
            {"sid": "S4", "arm": "A", "val": "12.0"},
            {"sid": "S5", "arm": "A", "val": "999.0"},
            {"sid": "S5", "arm": "A", "val": "999.0"},
            {"sid": "S6", "arm": "B", "val": "-999"},
            {"sid": "S7", "arm": "B", "val": "not_a_number"},
            {"sid": "S8", "arm": "B", "val": ""},
        ]
        cols = ["sid", "arm", "val"]
        roles = sc.infer_column_roles(cols, rows)
        self.assertEqual(roles["sid"], "identifier")
        self.assertEqual(roles["arm"], "categorical")
        self.assertEqual(roles["val"], "numeric")
        led = sc.audit_four_ledgers(cols, rows, roles)
        self.assertEqual(led["missing_cells"]["count"], 2)  # -999 and empty, NOT true 0
        self.assertEqual(led["invalid_numeric_strings"]["count"], 1)
        self.assertEqual(led["exact_duplicates"]["group_count"], 1)
        self.assertGreaterEqual(led["outliers"]["count"], 1)

    def test_readonly_sqlite_blocks_writes_and_joins(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "study.sqlite"
            con = sqlite3.connect(db)
            con.executescript(
                "CREATE TABLE m(sid TEXT PRIMARY KEY, response REAL);"
                "CREATE TABLE r(sid TEXT PRIMARY KEY, arm TEXT, eligible INTEGER);"
            )
            con.executemany("INSERT INTO m VALUES (?,?)", [("A1", 10.0), ("B1", 20.0), ("NO", 99.0)])
            con.executemany("INSERT INTO r VALUES (?,?,?)", [("A1", "A", 1), ("B1", "B", 1)])
            con.commit()
            con.close()
            before = sc.sha256_file(db)
            cols, rows, meta = sc.load_tabular(db)
            self.assertEqual(len(rows), 2)
            self.assertEqual(meta["auto_join_key"], "sid")
            with self.assertRaises(ValueError):
                sc.query_sqlite_readonly(db, "DELETE FROM m")
            with self.assertRaises(ValueError):
                sc.query_sqlite_readonly(db, "SELECT 1; DROP TABLE m")
            self.assertEqual(before, sc.sha256_file(db))


if __name__ == "__main__":
    unittest.main()
