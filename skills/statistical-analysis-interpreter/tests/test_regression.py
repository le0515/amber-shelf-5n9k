import sys, json, unittest, tempfile
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import stats_engine as m

class Regression(unittest.TestCase):
    def test_pair(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'x.csv').write_text("a,b\n2,3\n5,7\n10,13\n4,\n")
            r,e,w=m._run_analysis(dict(analysis_type="paired_t",source_rel="x.csv",x_col="a",y_col="b"),p)
            self.assertFalse(e)
            self.assertEqual((r['n_pairs'],r['excluded_pairs'],r['mean_diff']),(3,1,2))
            self.assertAlmostEqual(r['primary_p_value'],1-(6/7)**0.5,6)
