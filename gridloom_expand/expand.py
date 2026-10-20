"""Expansion drivers: single year, perfect-foresight multi-year, rolling (myopic) multi-year, and the
post-build chronological full-year PCM check."""
import os, time, pickle, numpy as np, pandas as pd
from gridloom_dispatch.case import Case as _Base, CAL
from . import engine as E

DEFAULT_SCENARIOS={'deterministic':[('central',1.0,1.0,1.0)]}

class Case(_Base):
    """gridloom-dispatch case folder plus optional growth.csv (year, factor on peak) and scenarios.csv
    (basis, name, load_factor, hydro_factor, prob)."""
    def __init__(s,path):
        super().__init__(path)
        g=os.path.join(path,'growth.csv'); sc=os.path.join(path,'scenarios.csv')
        s.growth=pd.read_csv(g).set_index('year').factor if os.path.exists(g) else None
        s.scenarios=dict(DEFAULT_SCENARIOS)
        if os.path.exists(sc):
            for bname,d in pd.read_csv(sc).groupby('basis'):
                s.scenarios[bname]=[(r.name,float(r.load_factor),float(r.hydro_factor),float(r.prob)) for r in d.itertuples()]
        for bname,v in s.scenarios.items():
            if abs(sum(p for *_,p in v)-1)>1e-6: raise ValueError(f'scenario basis {bname}: probabilities must sum to 1')
    def peaks(s,year):
        if s.growth is None: return super().peaks(year)
        g=s.growth
        if year in g.index: f=g.loc[year]
        elif year>g.index.max(): f=g.iloc[-1]*(g.iloc[-1]/g.iloc[-2])**(year-g.index.max()) if len(g)>1 else g.iloc[-1]
        else: f=float(np.interp(year,g.index,g.values))
        return s.nodes.peak_MW.values*f

def rep_days():
    """12 representative days (15th of each month), weighted by days in month."""
    H=[]; seg=[]; wt=[]
    for m in range(1,13):
        i0=CAL.get_loc(CAL[(CAL.month==m)&(CAL.day==15)&(CAL.hour==0)][0]); s=len(H)
        H+=list(range(i0,i0+24)); seg.append((s,s+24)); wt+=[CAL[CAL.month==m].day.nunique()]*24
    return np.array(H), seg, np.array(wt,float)

def _rows(m,basis,years=None):
    kinds={k['name']:(k['kind'],k.get('type','line')) for k in m['K']}
    return [dict(basis=basis,year=y,name=n,kind=kinds[n][0],type=kinds[n][1],MW=float(m['x'][v])) for (n,y),v in m['NV'].items() if years is None or y in years]

def cum_builds(df,year):
    d=df[df.year<=year].groupby('name').MW.sum(); return d[d>1].to_dict()

def expand_year(case, year, basis='deterministic', fixed_builds=None, log=print, threads=None):
    """One year on 12 rep days with a one-year annuity. Returns builds (year,name,kind,MW)."""
    H,seg,wd=rep_days()
    blocks=[dict(year=year,hours=H,w=wd*p,wphys=wd,seg=seg,lf=lf,hf=hf,tag=nm) for nm,lf,hf,p in case.scenarios[basis]]
    m=E.solve(E.build(case,blocks,invest=dict(years=[year]),fixed_builds=fixed_builds,threads=threads))
    if m['status']!='Optimal': raise RuntimeError(f'expansion {year}: {m["status"]}')
    log(f'expansion {year} {m["status"]}')
    return pd.DataFrame(_rows(m,basis)).drop(columns='basis')

def expand(case, years, basis='deterministic', log=print, threads=None):
    """Perfect-foresight multi-year expansion in one LP. A build in year y pays discounted annuities from y to the
    last year; operations of year y are weighted by the discount factors of the calendar years it represents."""
    H,seg,wd=rep_days(); BY=case.cfg['base_year']; D=case.cfg['discount_rate']; blocks=[]
    for i,y in enumerate(years):
        y0=BY+1 if i==0 else years[i-1]+1
        df=sum(1/(1+D)**(t-BY) for t in range(y0,y+1))
        for nm,lf,hf,p in case.scenarios[basis]:
            blocks.append(dict(year=y,hours=H,w=wd*p*df,wphys=wd,seg=seg,lf=lf,hf=hf,tag=nm))
    t=time.time(); m=E.solve(E.build(case,blocks,invest=dict(years=list(years)),threads=threads))
    log(f'{basis} perfect foresight {m["status"]} {time.time()-t:.1f}s')
    if m['status']!='Optimal': raise RuntimeError(f'expansion {basis}: {m["status"]}')
    return pd.DataFrame(_rows(m,basis))

def expand_rolling(case, years, basis='deterministic', step=None, log=print, ckpt=None, threads=None):
    """Rolling (myopic) expansion: each step optimises builds for its year given all earlier builds, with one
    annuity against one year of operations. With ckpt (a directory) each year is written to builds_<year>.csv
    and an interrupted run resumes from the existing files."""
    rows=[]; built={}
    if ckpt: os.makedirs(ckpt,exist_ok=True)
    for y in years:
        f=ckpt and os.path.join(ckpt,f'builds_{y}.csv')
        if f and os.path.exists(f):
            d=pd.read_csv(f)
        else:
            t=time.time(); d=expand_year(case,y,basis,fixed_builds=dict(built),log=lambda s:None,threads=threads).assign(basis=basis)
            log(f'{basis} {y} Optimal {time.time()-t:.1f}s')
            if f: d.to_csv(f,index=False)
        rows+=d.to_dict('records')
        for r in d.itertuples():
            if r.MW>1: built[r.name]=built.get(r.name,0)+r.MW
    return pd.DataFrame(rows)

def rolling_years(first,last,step=2):
    return list(range(first,last+1,step))

def pcm(case, year, builds=None, chunk=168, overlap=24, scenario=('central',1.0,1.0), uc=True, ckpt=None, span=(0,8760), state=None, log=print, threads=None):
    """Chronological full-year dispatch of the chosen builds in chunks of `chunk` hours plus `overlap` look-ahead.
    BESS SOC and committed thermal MW carry from the kept hours of one chunk into the next."""
    nm,lf,hf=scenario; res=[]; state=state or {}; t0=time.time()
    if ckpt: os.makedirs(ckpt,exist_ok=True)
    for s in range(span[0],span[1],chunk):
        cf=ckpt and os.path.join(ckpt,f'{year}_{s:04d}.pkl')
        if cf and os.path.exists(cf):
            ck=pickle.load(open(cf,'rb')); res.append(ck['res']); state=ck['state']; continue
        keep=min(chunk,span[1]-s); H=np.arange(s,min(8760,s+keep+overlap))
        m=E.solve(E.build(case,[dict(year=year,hours=H,w=np.ones(len(H)),seg=[(0,len(H))],lf=lf,hf=hf,tag=nm,state=state,keep=keep)],
                          fixed_builds=builds,uc=uc,threads=threads))
        if m['status']!='Optimal': raise RuntimeError(f'pcm {year} chunk {s}: {m["status"]}')
        r=E.extract(m,keep,s); state=E.carry_state(m,keep,state); res.append(r)
        if cf: pickle.dump(dict(res=r,state=state),open(cf,'wb'))
        log(f'chunk {year} {s} {m["status"]}')
    log(f'pcm {year} {time.time()-t0:.1f}s')
    out={k:pd.concat([r[k] for r in res],ignore_index=True) for k in res[0]}; out['state']=state; return out
