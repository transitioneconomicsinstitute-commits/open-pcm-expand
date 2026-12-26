"""Python API: the same expansion calls as the command line, returning a result object."""
import os, json, tempfile
from .expand import Case, expand_year, expand, expand_rolling
from .export import export_to_pcm

CB_LABELS={'capex':'Capital charge (present value)','fixed_om':'Fixed O&M','operations':'Operations'}

class ExpandResult:
    """Outcome of an expansion run: builds (list of dicts), years, case path, out folder (builds.csv and case_path.txt).
    cost_breakdown (million USD): 'capex' is the annualised capital charge, i.e. the present value (at the base year) of
    each build's annuity (overnight capex x capital recovery factor) over the plan years, NOT overnight capex;
    'fixed_om' and 'operations' are present values too. 'overnight_capex' is the undiscounted sum of MW x capex per unit."""
    def __init__(s, df, years, case, out):
        s.df=df; s.builds=df.to_dict('records'); s.years=list(years); s.case=case; s.out=out
        c=df.attrs.get('cost'); s.cost_breakdown=None if not c else {k:round(c[k]/1e6,3) for k in ('capex','fixed_om','operations','total')}
        s.total_cost_musd=None if not c else s.cost_breakdown['total']
        s.overnight_capex_musd=round(sum(build_costs(case,s.builds)),3)
        if s.cost_breakdown is not None: s.cost_breakdown['overnight_capex']=s.overnight_capex_musd
    def summary(s):
        tc=f' Overnight capex {s.overnight_capex_musd:,.1f} million USD. Total system cost (present value, incl. annualised capital charge {s.cost_breakdown["capex"]:,.1f}) {s.total_cost_musd:,.1f} million USD.' if s.total_cost_musd is not None else ''
        if not s.builds: return f'No builds chosen for {s.years[0]}-{s.years[-1]}.'+tc
        mw=sum(b.get('MW',0) or 0 for b in s.builds)
        return f"{len(s.builds)} builds, {mw:,.0f} MW, years {s.years[0]}-{s.years[-1]}.{tc} Results: {s.out}"
    def to_pcm(s, out):
        """Write an open-pcm case with the builds applied (see export_to_pcm); returns its summary dict."""
        return export_to_pcm(s.out, os.fspath(out), case=s.case)
    def to_excel(s, path):
        """Write an Excel workbook (Summary, Builds, By technology and year, Candidates); needs openpyxl (pip install "open-pcm-expand[excel]"). Returns the path."""
        try: import openpyxl  # noqa: F401
        except ImportError: raise ImportError('Excel export needs openpyxl: pip install "open-pcm-expand[excel]"') from None
        import pandas as pd
        path=os.fspath(path); b=[x for x in s.builds]; cost=build_costs(s.case,b)
        rows,tot=build_summary(b,s.case)
        def rd(n):
            f=os.path.join(s.case,n) if s.case else None
            return pd.read_csv(f) if f and os.path.isfile(f) else pd.DataFrame()
        cg,cl=rd('candidates_gen.csv'),rd('candidates_lines.csv')
        gn=dict(zip(cg['name'],cg['node'])) if 'node' in cg else {}; ln=dict(zip(cl['name'],zip(cl['from'],cl['to']))) if 'from' in cl else {}
        def bus_of(x):
            if x.get('kind')=='line' and x['name'] in ln: return f'{ln[x["name"]][0]}-{ln[x["name"]][1]}'
            return gn.get(x['name'])
        bd=pd.DataFrame([dict(year=x.get('year'),name=x.get('name'),technology=x.get('type'),bus=bus_of(x),MW=x.get('MW'),capex_musd=round(c,3)) for x,c in zip(b,cost)])
        summ=pd.DataFrame([('Years',f"{s.years[0]}-{s.years[-1]}"),('Builds',len(b)),('Total MW',tot['MW']),('Total overnight capex (million USD)',tot['capex_musd'])]+([('Total system cost (million USD)',s.total_cost_musd)]+[(f'  {CB_LABELS[k]} (million USD, present value)',v) for k,v in s.cost_breakdown.items() if k not in('total','overnight_capex')] if s.total_cost_musd is not None else [])+[('Case',s.case or ''),('Results folder',s.out)],columns=['Item','Value'])
        by=pd.DataFrame(rows,columns=['year','type','MW','capex_musd']).rename(columns={'type':'technology'})
        cand=[]
        for n,k in (('candidates_gen.csv','generator'),('candidates_lines.csv','line')):
            f=os.path.join(s.case,n) if s.case else None
            if f and os.path.isfile(f): d=pd.read_csv(f); d.insert(0,'kind',k); cand.append(d)
        cd=pd.concat(cand,ignore_index=True) if cand else pd.DataFrame(columns=['kind','name'])
        with pd.ExcelWriter(path,engine='openpyxl') as w:
            for nm,d in (('Summary',summ),('Builds',bd),('By technology and year',by),('Candidates',cd)): d.to_excel(w,sheet_name=nm,index=False)
        return path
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
    if path: open(os.path.join(out,'case_path.txt'),'w',encoding='utf-8').write(os.path.abspath(path))
    if b.attrs.get('cost'): json.dump(dict(b.attrs['cost'],units='USD (not millions). capex = annualised capital charge (present value of annuities), not overnight capex; fixed_om, operations, total are present values'),open(os.path.join(out,'cost.json'),'w',encoding='utf-8'))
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


def sweep(case, tech, scales, years=None, out=None, mode='rolling', basis='deterministic', threads=None):
    """Rerun the expansion with candidate capex (candidates_gen.csv capex_usd_kw) of one technology (the type column) scaled.
    Works on a temporary copy of the case; the original is untouched. Returns a pandas table with one row per scale:
    scale, tech_mw, total_mw, total_capex_musd (capex at the scaled prices), total_cost_musd (optimised system cost; NaN if unavailable)."""
    import shutil, pandas as pd
    path=os.fspath(case)
    if not os.path.isdir(path): raise FileNotFoundError(f'case folder not found: {path}')
    f='candidates_gen.csv'
    cg=pd.read_csv(os.path.join(path,f)) if os.path.isfile(os.path.join(path,f)) else pd.DataFrame()
    if 'capex_usd_kw' not in cg.columns or tech not in set(cg['type']): raise ValueError(f'no candidate units of type {tech!r} with capex_usd_kw in {f}')
    out=os.fspath(out) if out is not None else tempfile.mkdtemp(prefix='open_pcm_sweep_')
    rows=[]
    for k in scales:
        tmp=tempfile.mkdtemp(prefix='open_pcm_sweep_case_')
        try:
            cp=os.path.join(tmp,'case'); shutil.copytree(path,cp)
            d=pd.read_csv(os.path.join(cp,f)); d.loc[d['type']==tech,'capex_usd_kw']*=float(k); d.to_csv(os.path.join(cp,f),index=False)
            r=run(cp,years,os.path.join(out,f'scale_{k:g}'),mode,basis,threads)
            c=build_costs(cp,r.builds)
            rows.append(dict(scale=float(k),tech_mw=round(sum(b['MW'] for b in r.builds if b.get('type')==tech),1),
                             total_mw=round(sum(b['MW'] for b in r.builds),1),total_capex_musd=round(sum(c),1),total_cost_musd=r.total_cost_musd if r.total_cost_musd is not None else float('nan')))
        finally: shutil.rmtree(tmp,ignore_errors=True)
    return pd.DataFrame(rows,columns=['scale','tech_mw','total_mw','total_capex_musd','total_cost_musd'])

def load_result(x):
    """An ExpandResult from an ExpandResult or a run folder (builds.csv, case_path.txt, cost.json), as export-results reads it."""
    if isinstance(x,ExpandResult): return x
    import pandas as pd
    d=os.fspath(x); f=os.path.join(d,'builds.csv'); cp=os.path.join(d,'case_path.txt'); cj=os.path.join(d,'cost.json')
    if not os.path.isfile(f): raise FileNotFoundError(f'{d} has no builds.csv (run open-pcm-expand first)')
    df=pd.read_csv(f); ys=sorted(int(y) for y in df['year'].unique()) if 'year' in df and len(df) else [0]
    if os.path.isfile(cj): df.attrs['cost']=json.load(open(cj,encoding='utf-8'))
    return ExpandResult(df,ys,open(cp,encoding='utf-8').read().strip() if os.path.isfile(cp) else None,d)

def compare_plans(results_a, results_b):
    """Side-by-side table of two expansion results (ExpandResult objects or run folders). Rows: MW built by technology,
    overnight capex, capital charge (present value), operating cost (fixed O&M plus operations, present value) and total
    cost, all costs in million USD; columns A, B and 'B minus A'. Cost rows are NaN when a run has no cost.json."""
    import pandas as pd
    ra,rb=load_result(results_a),load_result(results_b)
    def mw(r):
        m={}
        for b in r.builds: m[b.get('type')]=m.get(b.get('type'),0)+(b.get('MW',0) or 0)
        return m
    ma,mb=mw(ra),mw(rb); nan=float('nan')
    def cost(r):
        c=r.cost_breakdown
        return [r.overnight_capex_musd]+([nan]*3 if c is None else [c['capex'],round(c['fixed_om']+c['operations'],3),c['total']])
    rows=[(f'MW built: {t}',ma.get(t,0.0),mb.get(t,0.0)) for t in sorted(set(ma)|set(mb),key=str)]
    rows+=[(n,a,b) for n,a,b in zip(['Overnight capex (million USD)','Capital charge, present value (million USD)','Operating cost, present value (million USD)','Total cost, present value (million USD)'],cost(ra),cost(rb))]
    t=pd.DataFrame(rows,columns=['item','A','B']); t['B minus A']=(t['B']-t['A']).round(3)
    return t
