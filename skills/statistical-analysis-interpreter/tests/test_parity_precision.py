"""Initial source inspection must not lose identifiers or small real differences."""
import csv,sqlite3,sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import stats_engine as stats

class SnapshotInspection(unittest.TestCase):
    def compare(self,first,second,cols=('Key','Value'),types='Key TEXT, Value REAL'):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with (root/'left.csv').open('w',encoding='utf8',newline='') as f:
                writer=csv.writer(f);writer.writerow(cols);writer.writerows(first)
            db=sqlite3.connect(root/'right.sqlite')
            db.execute('CREATE TABLE points ('+types+')')
            db.executemany('INSERT INTO points VALUES (?,?)',second)
            db.commit();db.close()
            return stats._compute_csv_sqlite_parity(root,[{'source_rel':'left.csv'},
              {'source_rel':'right.sqlite','table_name':'points'}])[0]
    def test_rounding_not_permitted(self):
        q=self.compare([('a','1.234567891')],[('a',1.234567892)])
        self.assertFalse(q['shared_columns_multiset_match'])
    def test_identifiers_different(self):
        q=self.compare([('0008','7')],[('8',7.)])
        self.assertFalse(q['row_multiset_match'])
    def test_numeric_and_order_equivalence(self):
        q=self.compare([('b','1.0'),('a','2.3000'),('a','2.30')],[(2.3,'a'),(1,'b'),(2.3,'a')],types='Value REAL, Key TEXT')
        self.assertTrue(q['row_multiset_match'])
    def test_independent_fields(self):
        q=self.compare([('a\tb','c')],[('a','b\tc')],types='Key TEXT,Value TEXT')
        self.assertFalse(q['row_multiset_match'])
    def test_explicit_blank_differs_from_null(self):
        q=self.compare([('b','')],[('b',None)])
        self.assertFalse(q['row_multiset_match'])
    def test_do_not_drop_duplicate_observations(self):
        q=self.compare([('b','5'),('a','4'),('a','4')],[('b',5),('b',5),('a',4)])
        self.assertFalse(q['row_multiset_match'])
    def test_exact_large_identifiers(self):
        self.assertFalse(self.compare([('9007199254740993','8')],[('9007199254740992',8)])['row_multiset_match'])
    def test_no_normalized_column_alias_collapse(self):
        q=self.compare([('999','4','6')],[('4',6)],cols=('Key','key','Value'))
        self.assertFalse(q['row_multiset_match'])

