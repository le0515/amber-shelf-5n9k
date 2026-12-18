"""Additional checks using small synthetic inputs."""
import sys, unittest, tempfile, json, csv, shutil, os, math
from pathlib import Path
sys.dont_write_bytecode = True
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))

import stats_engine as e
class Resampling(unittest.TestCase):
    def test_reorder_and_sign(self):
        a,b=list(range(8)),[v*v for v in range(10)]
        ci=e._bootstrap_g(a,b,'A','B',.98)['ci95']
        self.assertEqual(ci,e._bootstrap_g(a[::-1],b,'A','B',.98)['ci95'])
        self.assertEqual([-ci[1],-ci[0]],e._bootstrap_g(b,a,'B','A',.98)['ci95'])
        m=e._bootstrap_median_diff_ci(a,b)
        self.assertEqual(m,e._bootstrap_median_diff_ci(a[::-1],b[::-1]))
        self.assertEqual([-m[1],-m[0]],e._bootstrap_median_diff_ci(b,a))
    def test_degenerate_and_small(self):
        self.assertEqual(e._bootstrap_g([2]*6,[3]*7,'a','b',1)['reason'],'degenerate_draws')
        self.assertIsNone(e._bootstrap_g([2]*3,[3]*7,'a','b',1)['ci95'])
    def test_secondary_keys_and_duplicates(self):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);(d/'b.csv').write_bytes(b'id,v\n01,2.0\n01,2.0\n')
            raw=[{'id':'01','v':2}]*2
            run=lambda r: e._compare_snapshot(d,'a.csv',['id','v'],r,dict(source_rel='b.csv',numeric_columns=['v']))
            self.assertEqual(run(raw)['status'],'match')
            self.assertEqual(run(raw[:1])['right_only'],1)
            self.assertEqual(run([dict(id='1',v=2)]*2)['status'],'mismatch')

    def test_declared_source_drift_needs_review(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);i=d/'in';w=d/'work';o=d/'out';i.mkdir()
            (i/'case.json').write_bytes(b'{"case_id":"drift"}')
            rows='g,v\nA,1\nA,2\nA,4\nA,2\nB,1\nB,4\nB,6\nB,7\n'
            (i/'a.csv').write_bytes(rows.encode())
            (i/'b.csv').write_bytes(rows.replace('B,7','B,8').encode())
            plan=dict(study_design='observational_dataset',cleaning_rules=[dict(policy='Use all observations.')],
                      analyses=[dict(analysis_id='T',source_rel='a.csv',analysis_type='two_group_comparison',
                      group_a='A',group_b='B',group_col='g',y_col='v',compare_snapshot=dict(source_rel='b.csv'))],
                      interpretations=[dict(analysis_id='T',claim_id='a',conclusion='Observed group means differ.')])
            cli=[sys.executable,'-B',str(ROOT/'scripts/stats_engine.py')]
            common=['--case',i/'case.json','--input',i,'--work',w,'--output',o]
            subprocess.run(cli+['init']+common,capture_output=True,check=True)
            (w/'p.json').write_bytes(json.dumps(plan).encode())
            proc=subprocess.run(cli+['build']+common+['--spec',w/'p.json','--index',w/'material-index.json','--strict'],capture_output=True)
            val=json.loads((o/'validation.json').read_bytes())
            self.assertEqual((proc.returncode,val['status'],val['passed'],val['unconfirmed_snapshots']),(1,'WARN',False,['T']))
            self.assertEqual(json.loads((o/'result.json').read_bytes())['status'],'partial')
