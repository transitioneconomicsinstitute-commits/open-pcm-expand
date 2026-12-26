"""Python API: the same expansion calls as the command line, returning a result object."""
import os, tempfile
from .expand import Case, expand_year, expand, expand_rolling
from .export import export_to_pcm

class ExpandResult:
    """Outcome of an expansion run: builds (list of dicts), years, case path, out folder (builds.csv and case_path.txt)."""
    def __init__(s, df, years, case, out):
        s.df=df; s.builds=df.to_dict('records'); s.years=list(years); s.case=case; s.out=out
    def summary(s):
        if not s.builds: return f'No builds chosen for {s.years[0]}-{s.years[-1]}.'
        mw=sum(b.get('MW',0) or 0 for b in s.builds)
        return f"{len(s.builds)} builds, {mw:,.0f} MW, years {s.years[0]}-{s.years[-1]}. Results: {s.out}"
    def to_pcm(s, out):
        """Write an open-pcm case with the builds applied (see export_to_pcm); returns its summary dict."""
        return export_to_pcm(s.out, os.fspath(out), case=s.case)
    def dispatch(s, year=None, hours=None, out=None):
        """Export the builds to an open-pcm case and run open-pcm on it (year: last built year by default;
        hours: number of hours from the start of the year, default the open-pcm default). Returns open-pcm's RunResult
        (mean_price, unserved_mwh, load_mwh, report)."""
        try: import open_pcm
        except ImportError: raise ImportError('dispatch needs open-pcm: pip install open-pcm (or pip install -e path/to/open-pcm)') from None
        case=os.path.join(tempfile.mkdtemp(prefix='open_pcm_expand_case_'),'case')
        y=year if year is not None else s.years[-1]
        export_to_pcm(s.out, case, case=s.case, year=y)
        return open_pcm.run_case(case, y, out, hours=None if hours is None else (0, int(hours)-1))

def run(case, years=None, out=None, mode='rolling', basis='deterministic', threads=None):
    """case: case folder path or a Case. years: a year or list of years (default: the case base_year + 1).
    Writes builds.csv and case_path.txt into out (default: a temporary folder)."""
    path=case if isinstance(case,str) or hasattr(case,'__fspath__') else None
    if path is not None:
        path=os.fspath(path)
        if not os.path.isdir(path): raise FileNotFoundError(f'case folder not found: {path}')
        C=Case(path)
    else: C=case; path=getattr(case,'path',None) or getattr(case,'dir',None)
    if years is None: years=[C.cfg['base_year']+1]
    ys=[years] if isinstance(years,int) else list(years)
    out=os.fspath(out) if out is not None else tempfile.mkdtemp(prefix='open_pcm_expand_')
    os.makedirs(out,exist_ok=True)
    if len(ys)==1: b=expand_year(C,ys[0],basis,threads=threads,log=lambda *a,**k:None)
    elif mode=='foresight': b=expand(C,ys,basis,threads=threads,log=lambda *a,**k:None)
    else: b=expand_rolling(C,ys,basis,ckpt=os.path.join(out,'checkpoints'),threads=threads,log=lambda *a,**k:None)
    b.to_csv(os.path.join(out,'builds.csv'),index=False)
    if path: open(os.path.join(out,'case_path.txt'),'w').write(os.path.abspath(path))
    return ExpandResult(b,ys,path,out)


def build_costs(case, builds):
    """Capex in million USD for each build dict (candidates_gen.csv capex_usd_kw, candidates_lines.csv capex_usd_mw); 0 if unknown."""
    import pandas as pd
    def rd(n):
        f=os.path.join(case,n) if case else None
        return pd.read_csv(f) if f and os.path.isfile(f) else pd.DataFrame()
    cg,cl=rd('candidates_gen.csv'),rd('candidates_lines.csv')
    g={r.name:r for r in cg.itertuples()}; l={r.name:r for r in cl.itertuples()}
    out=[]
    for b in builds:
        if b['kind']=='line' and b['name'] in l: c=b['MW']*float(l[b['name']].capex_usd_mw)
        elif b['name'] in g and 'capex_usd_kw' in cg.columns: c=b['MW']*1000*float(g[b['name']].capex_usd_kw)
        else: c=0.0
        out.append(c/1e6)
    return out

def build_summary(builds, case=None, min_mw=0.01):
    """Rows of MW and capex (million USD) by year and technology, then a total. builds: list of dicts with year, type, MW, name, kind."""
    cost=build_costs(case,builds); acc={}
    for b,c in zip(builds,cost):
        if (b.get('MW') or 0)<min_mw: continue
        k=(int(b['year']),str(b['type'])); a=acc.setdefault(k,[0.0,0.0]); a[0]+=b['MW']; a[1]+=c
    rows=[dict(year=y,type=t,MW=round(a[0],1),capex_musd=round(a[1],1)) for (y,t),a in sorted(acc.items())]
    return rows, dict(MW=round(sum(r['MW'] for r in rows),1), capex_musd=round(sum(r['capex_musd'] for r in rows),1))

def format_summary(builds, case=None):
    rows,tot=build_summary(builds,case)
    if not rows: return 'No builds chosen.'
    L=[f"{'year':>6} {'technology':<12} {'MW':>10} {'capex $M':>10}"]+[f"{r['year']:>6} {r['type']:<12} {r['MW']:>10,.1f} {r['capex_musd']:>10,.1f}" for r in rows]
    L.append(f"{'total':>6} {'':<12} {tot['MW']:>10,.1f} {tot['capex_musd']:>10,.1f}"); return '\n'.join(L)
