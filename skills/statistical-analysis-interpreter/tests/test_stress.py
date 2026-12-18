import unittest, sys, csv, json, tempfile, math, subprocess
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import stats_engine as m

class Stress(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p=Path(tmp.name)

    def compare(self,kind,content,**kwargs):
        (self.p/'obs.csv').write_text('x,y\n'+content,encoding='utf8')
        res,err,_=m._run_analysis(dict(analysis_type=kind,x_col='x',group_col='x',y_col='y',source_rel='obs.csv',**kwargs),self.p)
        self.assertFalse(err,err)
        return res

    def test_small_exact(self):
        r=self.compare('two_group_comparison','A,1\nA,2\nA,3\nB,4\nB,5\nB,6\n',primary_test='mann_whitney_u')
        self.assertAlmostEqual(r['primary_p_value'],2/20,12)
        self.assertEqual(r['mann_whitney_u']['rank_biserial_r'],-1)

    def test_sparse_table(self):
        r=self.compare('categorical_chi2','A,x\n'*1+'A,y\n'*9+'B,x\n'*11+'B,y\n'*3+'NA,x\n')
        self.assertEqual(r['n_total'],24)
        self.assertAlmostEqual(r['primary_p_value'],0.0027594561852200836,12)
        self.assertEqual(r['recommended_test'],'fisher_exact')

    def test_tied_small(self):
        r=self.compare('two_group_comparison','A,1\nA,1\nB,2\nB,2\n')
        self.assertAlmostEqual(r['primary_p_value'],2/6,12)

    def test_tiny_p(self):
        r=self.compare('correlation',''.join(f"{i},{i+.03*(i%3)}\n" for i in range(15)),primary_test='pearson')
        m._apply_holm_bonferroni([r])
        self.assertTrue(0<r['p_value_holm']<1e-12)

    def test_one_measurement(self):
        self.assertIsNone(m._moments([2])['ci95_high'])
        self.assertIsNone(m._moments([2])['sd'])
