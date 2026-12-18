"""Optional independent checks. Requires SciPy >=1.16 and NumPy."""
import sys, tempfile, math, json
from pathlib import Path
try:
    import numpy as np
    import scipy
    from scipy import stats
except ImportError as exc:
    raise SystemExit('Optional numeric comparison requires NumPy and SciPy >=1.16') from exc
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import stats_engine as m
rng=np.random.default_rng(20261212)
dest=Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd()
dest.mkdir(exist_ok=True,parents=True)
records=[]
def compare(test,actual,reference):
    actual,reference=float(actual),float(reference)
    if not math.isclose(actual,reference,rel_tol=1e-8,abs_tol=1e-12):
        raise ValueError((test,actual,reference))
    records.append(dict(test=test,actual=actual,reference=reference,absolute_error=abs(actual-reference)))
with tempfile.TemporaryDirectory() as d:
    base=Path(d)
    def run(kind, rows, **kw):
        (base/"a.csv").write_text("x,y,z\n"+"".join(",".join(map(str,row))+"\n" for row in rows),encoding="utf8")
        r,e,w=m._run_analysis(dict(analysis_type=kind,source_rel="a.csv",y_col="y",**kw),base)
        if e or not r["inferential"]: raise ValueError((r,e,w))
        return r
    for i in range(12):
        a=[rng.normal(loc=j,scale=j+1,size=10+j) for j in range(3)]
        r=run("multi_group_comparison",[(j,x,0) for j,g in enumerate(a) for x in g],group_col="x",primary_test="welch_anova")
        compare("median Levene p",r["levene_median"]["p_value"],stats.levene(*a,center="median").pvalue)
        welch=stats.f_oneway(*a,equal_var=False)
        compare("Welch F",r["welch_anova"]["f_stat"],welch.statistic)
        compare("Welch omnibus p",r["primary_p_value"],welch.pvalue)
        compare("ANOVA p",r["one_way_anova"]["p_value"],stats.f_oneway(*a).pvalue)
        # Independent SVD solution and covariance for a model with two predictors.
        X=np.column_stack([np.ones(24),rng.normal(size=(24,2))])
        y=X @ np.array([1.,2.,-1.])+rng.normal(size=24)
        r=run("ols_regression",zip(X[:,1],y,X[:,2]),x_cols=["x","z"])
        beta=np.linalg.lstsq(X,y,rcond=None)[0]
        residual=y-X@beta
        se=np.sqrt(np.diag(np.linalg.inv(X.T@X))*(residual@residual)/21)
        pinv=np.linalg.pinv(X)
        leverage=np.diag(X@pinv)
        se_hc3=np.sqrt(np.diag(pinv@np.diag((residual/(1-leverage))**2)@pinv.T))
        for j,term in enumerate(r["coefficients"]):
            compare("HC3 SE",term["se_hc3"],se_hc3[j])
            compare("HC3 lower CI",term["ci95_hc3"][0],beta[j]-stats.t.ppf(.975,21)*se_hc3[j])
            compare("HC3 p",term["p_hc3"],2*stats.t.sf(abs(beta[j]/se_hc3[j]),21))
            compare("OLS coefficient",term["estimate"],beta[j])
            compare("OLS standard error",term["se"],se[j])
            compare("OLS lower CI",term["ci95"][0],beta[j]-stats.t.ppf(.975,21)*se[j])
            compare("OLS upper CI",term["ci95"][1],beta[j]+stats.t.ppf(.975,21)*se[j])
        groups=[np.arange(9,dtype=float)*f+j for j,f in enumerate([1.,1.25,1.5])]
        groups[0]=np.append(groups[0],200+i)
        trimmed=[groups[0][:-1],*groups[1:]]
        for method,ref in (("one_way_anova",stats.f_oneway(*trimmed)),("welch_anova",stats.f_oneway(*trimmed,equal_var=False)),("kruskal_wallis",stats.kruskal(*trimmed))):
            a=run("multi_group_comparison",[(j,x,0) for j,g in enumerate(groups) for x in g],group_col="x",primary_test=method)
            compare("IQR sensitivity "+method,a["sensitivity_without_iqr_outliers"]["primary_p_trimmed"],ref.pvalue)
        x=rng.permutation(6) if i%2 else np.array([0,0,1,1,2,3])
        y=rng.permutation(6) if i%2 else rng.permutation([0,1,1,2,2,2])
        r=run("correlation",zip(x,y,np.zeros(6)),x_col="x",primary_test="spearman")
        rx=stats.rankdata(x)-3.5
        ry=stats.rankdata(y)-3.5
        perm=stats.permutation_test((ry,),lambda v,axis:np.abs(np.sum(rx*v,axis=axis)),permutation_type="pairings",alternative="greater",n_resamples=np.inf,vectorized=True)
        compare("absolute Spearman permutation p",r["primary_p_value"],perm.pvalue)
        compare("Spearman coefficient",r["spearman"]["rho"],stats.spearmanr(x,y).statistic)
(dest/"crosscheck-extended.json").write_text(json.dumps(dict(seed=20261212,numpy=np.__version__,scipy=scipy.__version__,records=records),indent=2),encoding="utf8")
print("Checked",len(records),"maximum absolute difference",max(r["absolute_error"] for r in records))
