import sys, unittest, tempfile, sqlite3, math
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import stats_engine as e

class Integrity(unittest.TestCase):
    def test_no_wrong_table(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            c=sqlite3.connect(p/"s.db")
            for k in ["raw","clean"]:
                c.execute("CREATE TABLE "+k+" (v INT)")
                c.execute("INSERT INTO "+k+" VALUES(?)",(1 if k=="raw" else 2,))
            c.commit()
            c.close()
            for name in ["cleen",""]:
                cols,rows,err=e._load_table_rows(p,"s.db",name)
                self.assertTrue(err)
                self.assertFalse(rows)
            self.assertEqual(e._load_table_rows(p,"s.db","clean")[1],[{"v":2}])

    def test_no_field_loss(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            for sample in ["x,x\n1,2\n","x, x \n1,2\n","x,y\n1,2,3\n","x,y\n1\n",'x,y\n1,"2\n']:
                (p/"s.csv").write_bytes(sample.encode())
                cols,rows,err=e._load_table_rows(p,"s.csv")
                self.assertTrue(err,sample)
                self.assertFalse(rows)
            (p/"s.csv").write_bytes(b'x,y\n"1,2",\n')
            self.assertEqual(e._load_table_rows(p,"s.csv")[1],[{"x":"1,2","y":""}])
    def test_exact_beyond_enumeration(self):
        r=list(range(1,25))
        self.assertEqual(e._exact_rank_tail(r,12),2/math.comb(24,12))
        self.assertEqual(e._exact_rank_tail([10.5]*20,10),1.0)
        self.assertIsNone(e._exact_rank_tail(list(range(1,201)),100))

    def test_tied_medium(self):
        # Independent reference: enumerate all allocations by row index.
        import itertools
        v=[1.5,1.5,3,4,5,6,7,8,9,12,10.5,10.5,13,14,15,16,17,18,19,20]
        d=abs(sum(v[:10])-105)
        ref=sum(abs(sum(c)-105)>=d for c in itertools.combinations(v,10))/math.comb(20,10)
        self.assertEqual(e._exact_rank_tail(v,10),ref)
        self.assertEqual(e._exact_rank_tail(v[10:]+v[:10],10),ref)
