from pathlib import Path
import contextlib, sys, tempfile, json
sys.dont_write_bytecode=True
def write(p,s):p.write_text(s,encoding="utf8")
def dump(p,x):write(p,json.dumps(x,indent=2))
try:
    with contextlib.redirect_stdout(sys.stderr):
        from scipy import stats
except ImportError:
    raise SystemExit("Install scipy for this optional independent comparison")
import random,itertools,math,statistics
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import stats_engine as m
rng=random.Random(20261212)
ev=Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd()
ev.mkdir(exist_ok=True,parents=True)
tmp=tempfile.TemporaryDirectory()
d=Path(tmp.name)
record=[]
def check(kind,expected,actual):
 delta=abs(expected-actual)
 assert math.isclose(expected,actual,rel_tol=1e-9,abs_tol=1e-13),(kind,expected,actual)
 record.append(dict(test=kind,expected=float(expected),actual=float(actual),abs_error=float(delta)))
def run(atype,rows,**kw):
 write(d/'obs.csv','x,y\n'+''.join(f'{a},{b}\n' for a,b in rows))
 obj,err,w=m._run_analysis(dict(analysis_type=atype,source_rel='obs.csv',group_col='x',x_col='x',y_col='y',**kw),d)
 assert not err,(obj,err)
 return obj
for _ in range(24):
 a=rng.sample(range(100),4);b=rng.sample(sorted(set(range(100))-set(a)),6)
 r=run("two_group_comparison",[('A',x) for x in a]+[('B',x) for x in b],primary_test='welch_t')
 check("Welch",stats.ttest_ind(a,b,equal_var=False).pvalue,r['primary_p_value'])
 check("U exact",stats.mannwhitneyu(a,b,method='exact').pvalue,r['mann_whitney_u']['p_value'])
 t=[[rng.randrange(1,10) for j in range(2)] for i in range(2)]
 r=run('categorical_chi2',[(i,j) for i in range(2) for j in range(2) for k in range(t[i][j])],primary_test='fisher_exact')
 check("Fisher exact",stats.fisher_exact(t).pvalue,r['primary_p_value'])
 r=run('paired_t',zip(a,b))
 check("paired",stats.ttest_rel(b[:4],a).pvalue,r['primary_p_value'])
 r=run('correlation',zip(a,b),primary_test='pearson')
 check("Pearson",stats.pearsonr(a,b[:4]).pvalue,r['primary_p_value'])
for i in range(12):
 a,b=[rng.choices(range(5),k=4) for _ in range(2)]
 exact=stats.permutation_test((a,b),lambda x,y:stats.mannwhitneyu(x,y).statistic,n_resamples=math.inf,vectorized=False).pvalue
 r=run("two_group_comparison",[('A',x) for x in a]+[('B',x) for x in b],primary_test='mann_whitney_u')
 check("conditional U with ties",exact,r['primary_p_value'])
dump(ev/'scipy-crosscheck.json',dict(seed=20261212,records=record))
print(len(record),max(t['abs_error'] for t in record))

tmp.cleanup()
