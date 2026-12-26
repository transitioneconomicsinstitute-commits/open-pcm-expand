import json
"""Expansion drivers: single year, perfect-foresight multi-year, rolling (myopic) multi-year, the post-build
chronological full-year PCM check, and the two-stage plan (long-horizon hydro choice, then nodal expansion
with the hydro fixed, checked hour by hour)."""
import os, time, pickle, numpy as np, pandas as pd
from open_pcm.case import Case as _Base
try:
    from open_pcm.case import CAL
except ImportError:  # open-pcm 0.8 dropped CAL; keep the same non-leap reference calendar
    CAL=pd.date_range('2001-01-01',periods=8760,freq='h')
from open_pcm.n1_sens import ptdf, bridges, lodf
from open_pcm.n1_lp import branch_flows
from open_pcm.run import _n1_violations
from . import engine as E

DEFAULT_SCENARIOS={'deterministic':[('central',1.0,1.0,1.0)]}

class Case(_Base):
    """open-pcm case folder plus optional files: growth.csv (year, factor on peak), scenarios.csv (basis, name,
    load_factor, hydro_factor, prob), candidates_gen.csv, candidates_lines.csv, hydro.csv (month, monthly capacity
    factor per hydro profile), hydro_sites.csv with inflows.csv (cascade water balance), imports.csv, and dated
    fuel_prices.csv / carbon_prices.csv (explicit paths or case folder files). case.json `currency` defaults USD."""
    def __init__(s,path,fuel_prices_path=None,carbon_prices_path=None):
        super().__init__(path,validate=False)
        from open_pcm.validate import check_case, CaseError
        allg=s.generators; s.generators=allg[~allg.type.isin(['hydro','bess','storage'])].reset_index(drop=True)
        # hourly import/export price columns ($/MWh, optionally per year as <col>_<year>) are not capacity factors
        ip=os.path.join(path,'imports.csv'); pc=[]
        if os.path.exists(ip):
            idf=pd.read_csv(ip)
            for k in ('price_profile','export_price_profile'):
                if k in idf.columns:
                    for c in idf[k].dropna().astype(str).str.strip():
                        if c: pc+=[x for x in s.profiles.columns if x==c or (x.startswith(c+'_') and x[len(c)+1:].isdigit())]
        allp=s.profiles; s.profiles=allp.drop(columns=sorted(set(pc)))
        problems=check_case(s); s.generators=allg; s.profiles=allp  # core checks; hydro and battery rows are checked by the engine
        if problems: raise CaseError(problems)
        def opt(f):
            p=os.path.join(path,f); return pd.read_csv(p) if os.path.exists(p) else None
        for attr,f in (('cand_gen','candidates_gen.csv'),('cand_lines','candidates_lines.csv'),('hydro','hydro.csv'),
                       ('hydro_sites','hydro_sites.csv'),('inflows','inflows.csv'),('imports','imports.csv')):
            if getattr(s,attr,None) is None: setattr(s,attr,opt(f))
        s.currency=s.cfg.get('currency','USD')
        for attr,f,key,arg in (('fuel_prices','fuel_prices.csv','fuel_prices_path',fuel_prices_path),
                               ('carbon_prices','carbon_prices.csv','carbon_prices_path',carbon_prices_path)):
            explicit=arg if arg is not None else s.cfg.get(key)
            if explicit is None:
                pp=os.path.join(path,f)
            else:
                if not isinstance(explicit,str) or explicit.strip()=='': raise ValueError(f'{key} must be a non-empty path')
                pp=explicit if os.path.isabs(explicit) else os.path.join(path,explicit)
            setattr(s,attr,pd.read_csv(pp) if os.path.exists(pp) else None)
            if explicit is not None and getattr(s,attr) is None: raise FileNotFoundError(f'{attr} path not found: {pp}')
        if (s.hydro_sites is None)!=(s.inflows is None): raise ValueError('hydro_sites.csv and inflows.csv go together')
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

def rep_days(case=None, year=None, mode='fixed', extra_days=()):
    """Representative days with hourly weights.
    mode='fixed': the 15th of each month, weighted by the days in the month.
    mode='peak_median': for each month the day of highest and the day of median demand; the peak day stands for
    one day, the median day for the rest. extra_days (day of year, 0-364) are added with a weight of one day each,
    taken from the median day of their month. Returns hours, segments and hourly weights (summing to 8760)."""
    days=[]  # (day of year, weight in days)
    for m in range(1,13):
        dm=np.unique(CAL[CAL.month==m].dayofyear.values-1); nd=len(dm)
        ex=[d for d in extra_days if d in dm]
        if mode=='fixed':
            base=[(int(CAL[(CAL.month==m)&(CAL.day==15)][0].dayofyear-1),float(nd))]
        elif mode=='peak_median':
            if case is None: raise ValueError('peak_median needs the case and year')
            dl=case.load(year,np.arange(8760)).sum(0).reshape(365,24).sum(1)[dm]
            pk=int(dm[np.argmax(dl)]); md=int(dm[np.argsort(dl)[nd//2]])
            base=[(pk,1.0),(md,nd-1.0)] if md!=pk else [(pk,float(nd))]
        else: raise ValueError(f'unknown mode {mode!r}')
        ex=[d for d in ex if d not in [b for b,_ in base]]
        base[-1]=(base[-1][0],base[-1][1]-len(ex))
        days+=base+[(d,1.0) for d in ex]
    days=[(d,w) for d,w in days if w>0]
    H=[]; seg=[]; wt=[]
    for d,wd in days:
        s=len(H); H+=list(range(24*d,24*d+24)); seg.append((s,s+24)); wt+=[wd]*24
    return np.array(H), seg, np.array(wt,float)

def _rows(m,basis,years=None):
    kinds={k['name']:(k['kind'],k.get('type','line')) for k in m['K']}
    return [dict(basis=basis,year=y,name=n,kind=kinds[n][0],type=kinds[n][1],MW=float(m['x'][v])) for (n,y),v in m['NV'].items() if years is None or y in years]

def cum_builds(df,year):
    d=df[df.year<=year].groupby('name').MW.sum(); return d[d>1].to_dict()

def dated_builds(df,types=None,names=None):
    """{name: [(year, MW), ...]} from a builds table, optionally only some types or names, for use as fixed builds."""
    d=df[df.MW>1]
    if types is not None: d=d[d.type.isin(types)]
    if names is not None: d=d[d.name.isin(names)]
    out={}
    for r in d.itertuples(): out.setdefault(r.name,[]).append((int(r.year),float(r.MW)))
    return out

def _solve(model,what,mip_gap,time_limit):
    m=E.solve(model,mip_gap=mip_gap,time_limit=time_limit)
    if not E.ok(m): raise RuntimeError(f'{what}: {m["status"]}')
    return m

def _n1_cfg(case):
    cfg=case.cfg.get('n1')
    if not cfg or cfg.get('mode','off')=='off': return None
    if cfg.get('mode')!='preventive': raise ValueError('open-pcm-expand supports n1 mode preventive')
    return dict(contingencies=cfg.get('contingencies','auto'),monitored=cfg.get('monitored','all'),
                emerg=float(cfg.get('emergency_rating',1.0)),max_rounds=int(cfg.get('max_rounds',6)),
                tol=float(cfg.get('tol_mw',1.0)))

def _check_n1(m,cfg,lean):
    """Violating (monitored, outage) pairs and worst violation (MW) over all blocks."""
    x=m['x']; viol=set(); maxv=0.0; ccfg=cfg['contingencies']
    for bi,b in enumerate(m['blocks']):
        T=len(b['w']); ac=b['n1_ac']; nid=list(b['nid']); fl=branch_flows(x,b['n1_flows'],T)
        try: P,bidx,nidx=ptdf(nid,ac,int(nid[0]))
        except ValueError as ex: print(f'warning: N-1 check skipped for block {bi}: {ex}'); continue
        br=bridges(nid,ac); lims={l[3]:l[2] for l in b['lines']}
        if isinstance(ccfg,str):
            if ccfg in ('full','all'):
                ctg=[nm for nm,_,_,_ in ac if nm not in br and nm in bidx]
            elif ccfg in ('lean','auto'):
                if lean[bi] is None:
                    sel=[]
                    for bus in nid:
                        best=None; bestv=-1.0
                        for nm,a_,b_,_x in ac:
                            if nm in br or bus not in (a_,b_) or nm not in bidx: continue
                            v=float(np.max(np.abs(fl[nm])))/lims[nm]
                            if v>bestv: bestv=v; best=nm
                        if best is not None and best not in sel: sel.append(best)
                    lean[bi]=sel
                ctg=[k for k in lean[bi] if k in bidx and k not in br]
            else: raise ValueError(f'unsupported n1 contingencies {ccfg!r}')
        else: ctg=[k for k in ccfg if k in bidx and k not in br]
        mc=cfg['monitored']; mon=list(bidx) if mc=='all' else [k for k in mc if k in bidx]
        if not mon or not ctg: continue
        L=lodf(P,bidx,ac,ctg,nidx); cidx={k:j for j,k in enumerate(ctg)}
        v,mx=_n1_violations(fl,mon,ctg,L,bidx,cidx,lims,cfg['emerg'],cfg['tol'])
        viol.update(v); maxv=max(maxv,mx)
    return viol, maxv

def _solve_n1(case,make,what,mip_gap,time_limit,log,init=()):
    cfg=_n1_cfg(case)
    if cfg is None: return _solve(make(None),what,mip_gap,time_limit)
    emerg=cfg['emerg']; pairs=set(tuple(p) for p in init)
    m=_solve(make(dict(pairs=set(pairs),emerg=emerg)),what,mip_gap,time_limit)
    lean=[None]*len(m['blocks']); rows=[]
    for rnd in range(1,cfg['max_rounds']+1):
        viol,maxv=_check_n1(m,cfg,lean)
        log(f'n1 round {rnd} pairs {len(pairs)} violations {len(viol)} maxviol {maxv:.3f} MW')
        rows.append(dict(round=rnd,pairs=len(pairs),violations=len(viol),max_violation_MW=maxv))
        if not viol: break
        pairs|=viol
        if rnd==cfg['max_rounds']:
            log(f'n1 warning: {len(viol)} violations remain after {rnd} rounds'); break
        m=_solve(make(dict(pairs=set(pairs),emerg=emerg)),what,mip_gap,time_limit)
    m['n1_log']=rows; m['n1_pairs']=sorted(pairs)
    return m

def expand_year(case, year, basis='deterministic', fixed_builds=None, log=print, threads=None, days=None, exclude=(), mip_gap=1e-4, time_limit=None):
    """One year on representative days with a one-year annuity. Returns builds (year,name,kind,type,MW)."""
    H,seg,wd=rep_days(case,year,**(days or {}))
    blocks=[dict(year=year,hours=H,w=wd*p,wphys=wd,seg=seg,lf=lf,hf=hf,tag=nm) for nm,lf,hf,p in case.scenarios[basis]]
    m=_solve_n1(case,lambda n1: E.build(case,blocks,invest=dict(years=[year],exclude=exclude),fixed_builds=fixed_builds,threads=threads,n1=n1),
                f'expansion {year}',mip_gap,time_limit,log)
    log(f'expansion {year} {m["status"]}')
    d=pd.DataFrame(_rows(m,basis),columns=['basis','year','name','kind','type','MW']).drop(columns='basis')
    d.attrs['cost']=_total_cost(m,case,year); return d

def expand(case, years, basis='deterministic', log=print, threads=None, fixed_builds=None, exclude=(), tail=0, days=None,
           mip_gap=1e-4, time_limit=None, return_model=False):
    """Perfect-foresight multi-year expansion in one LP (MILP with binary candidates). A build in year y pays
    discounted annuities from y to the last year; operations of year y are weighted by the discount factors of the
    calendar years it represents. tail extends the last year by that many years, for both operations and annuities,
    so that late builds see a full view of their output (an end-effect correction for long horizons).
    days: options for rep_days (mode, extra_days); extra_days may be a dict {year: [...]}."""
    BY=case.cfg['base_year']; D=case.cfg['discount_rate']; blocks=[]
    for i,y in enumerate(years):
        dopt=dict(days or {}); ex=dopt.get('extra_days',())
        if isinstance(ex,dict): dopt['extra_days']=ex.get(y,())
        H,seg,wd=rep_days(case,y,**dopt)
        y0=BY+1 if i==0 else years[i-1]+1; y1=y+(tail if i==len(years)-1 else 0)
        df=sum(1/(1+D)**(t-BY) for t in range(y0,y1+1))
        for nm,lf,hf,p in case.scenarios[basis]:
            blocks.append(dict(year=y,hours=H,w=wd*p*df,wphys=wd,seg=seg,lf=lf,hf=hf,tag=nm,df=df,p=p))
    t=time.time(); m=_solve_n1(case,lambda n1: E.build(case,blocks,invest=dict(years=list(years),tail=tail,exclude=exclude),fixed_builds=fixed_builds,threads=threads,n1=n1),
                              f'expansion {basis}',mip_gap,time_limit,log)
    log(f'{basis} perfect foresight {m["status"]} {time.time()-t:.1f}s')
    b=pd.DataFrame(_rows(m,basis),columns=['basis','year','name','kind','type','MW']); b.attrs['cost']=_total_cost(m,case,years[-1]+tail)
    return (b,m) if return_model else b

def expand_rolling(case, years, basis='deterministic', step=None, log=print, ckpt=None, threads=None, exclude=(), days=None):
    """Rolling (myopic) expansion: each step optimises builds for its year given all earlier builds, with one
    annuity against one year of operations. With ckpt (a directory) each year is written to builds_<year>.csv
    and an interrupted run resumes from the existing files."""
    rows=[]; built={}; costs=[]
    if ckpt: os.makedirs(ckpt,exist_ok=True)
    for y in years:
        f=ckpt and os.path.join(ckpt,f'builds_{y}.csv')
        if f and os.path.exists(f):
            d=pd.read_csv(f); cf=f[:-4]+'_cost.json'
            if os.path.exists(cf): costs.append(json.load(open(cf,encoding='utf-8')))
        else:
            t=time.time(); d=expand_year(case,y,basis,fixed_builds=dict(built),log=lambda s:None,threads=threads,exclude=exclude,days=days).assign(basis=basis)
            log(f'{basis} {y} Optimal {time.time()-t:.1f}s')
            if d.attrs.get('cost'): costs.append(d.attrs['cost'])
            if f:
                d.to_csv(f,index=False)
                if d.attrs.get('cost'): json.dump(d.attrs['cost'],open(f[:-4]+'_cost.json','w',encoding='utf-8'))
        rows+=d.to_dict('records')
        for r in d.itertuples():
            if r.MW>1: built[r.name]=built.get(r.name,0)+r.MW
    out=pd.DataFrame(rows)
    if len(costs)==len(list(years)): out.attrs['cost']={k:sum(c[k] for c in costs) for k in ('capital','capex','fixed_om','operations','total')}
    return out

def rolling_years(first,last,step=2):
    return list(range(first,last+1,step))

def hydro_plan(case, year, builds=None, scenario=('central',1.0,1.0), threads=None, days=None):
    """Monthly hydro energy (MWh) per hydro unit for one year, from an operations-only solve on representative days
    with the given builds. With hydro_sites.csv this carries the reservoir and cascade water balance, so the monthly
    energy already reflects storage shifted between months and releases passed downstream."""
    nm,lf,hf=scenario; H,seg,wd=rep_days(case,year,**(days or {}))
    m=_solve(E.build(case,[dict(year=year,hours=H,w=wd,wphys=wd,seg=seg,lf=lf,hf=hf,tag=nm)],fixed_builds=builds,threads=threads),f'hydro plan {year}',1e-4,None)
    b=m['blocks'][0]; x=m['x']; rows=[]
    for u,g in b['units']:
        if u['type']!='hydro': continue
        e=x[g]*b['wph']
        for mo in range(1,13): rows.append(dict(unit=u['key'],month=mo,MWh=float(e[b['mon']==mo].sum())))
    return pd.DataFrame(rows,columns=['unit','month','MWh'])

def _budget(plan_left,H):
    """Energy each hydro unit may use in this chunk: what is left of the month, shared over the month's remaining
    hours in proportion to the chunk's hours (look-ahead included), so no chunk spends a month's water early."""
    mon=CAL.month.values[H]; out={}
    for key,left in plan_left.items():
        d={}
        for mo in np.unique(mon):
            h_in=int((mon==mo).sum()); h0=int(H[mon==mo][0]); last=int(np.where(CAL.month.values==mo)[0][-1])
            d[int(mo)]=left.get(int(mo),0.)*min(1.,h_in/max(1,last-h0+1))
        out[key]=d
    return out

def pcm(case, year, builds=None, chunk=168, overlap=24, scenario=('central',1.0,1.0), uc=True, ckpt=None, span=(0,8760), state=None,
        log=print, threads=None, plan=None):
    """Chronological full-year dispatch of the chosen builds in chunks of `chunk` hours plus `overlap` look-ahead.
    BESS SOC, committed thermal MW and the hydro energy left in each month carry from the kept hours of one chunk
    into the next. Hydro follows `plan` (unit, month, MWh); with hydro_sites.csv and no plan, hydro_plan() makes one."""
    nm,lf,hf=scenario; res=[]; state=state or {}; t0=time.time()
    if plan is None and getattr(case,'hydro_sites',None) is not None:
        plan=hydro_plan(case,year,builds,scenario,threads)
    if plan is not None and 'hydro_left' not in state:
        state=dict(state,hydro_left={k:dict(zip(d.month.astype(int),d.MWh)) for k,d in plan.groupby('unit')})
    if ckpt: os.makedirs(ckpt,exist_ok=True)
    npairs=set()
    for s in range(span[0],span[1],chunk):
        cf=ckpt and os.path.join(ckpt,f'{year}_{s:04d}.pkl')
        if cf and os.path.exists(cf):
            ck=pickle.load(open(cf,'rb')); res.append(ck['res']); state=ck['state']; continue
        keep=min(chunk,span[1]-s); H=np.arange(s,min(8760,s+keep+overlap))
        hb=_budget(state['hydro_left'],H) if 'hydro_left' in state else None
        blocks=[dict(year=year,hours=H,w=np.ones(len(H)),seg=[(0,len(H))],lf=lf,hf=hf,tag=nm,state=state,keep=keep,hydro_budget=hb)]
        m=_solve_n1(case,lambda n1: E.build(case,blocks,fixed_builds=builds,uc=uc,threads=threads,n1=n1),
                    f'pcm {year} chunk {s}',1e-4,None,log,init=npairs)
        if m.get('n1_pairs'): npairs=set(m['n1_pairs'])
        r=E.extract(m,keep,s); state=E.carry_state(m,keep,state); res.append(r)
        if cf: pickle.dump(dict(res=r,state=state),open(cf,'wb'))
        log(f'chunk {year} {s} {m["status"]}')
    log(f'pcm {year} {time.time()-t0:.1f}s')
    out={k:pd.concat([r[k] for r in res],ignore_index=True) for k in res[0]}
    out['gen']=out['gen'].groupby(['name','node','type'],as_index=False).MWh.sum()
    out['use']=out['use'].groupby('node',as_index=False).sum()
    out['flows']=out['flows'].groupby(['name','frm','to','MVA','x_pu','link_type'],as_index=False,dropna=False).sum()
    out['state']=state; return out

def stress_days(r, min_unserved_mw=1.0, congestion_hours=0):
    """Days of the year (0-364) with unserved energy in a PCM result, plus days with more than `congestion_hours`
    congested line-hours when that is set. These are added to the representative days of the next solve."""
    u=r['unserved_hourly']; d=set((u.hour[u.unserved_MW>min_unserved_mw]//24).astype(int))
    if congestion_hours:
        c=r['congestion'].assign(day=lambda x:x.hour//24).groupby('day').size(); d|=set(c[c>congestion_hours].index.astype(int))
    return sorted(int(x) for x in d)

def cost_breakdown(case, model, until=None):
    """Discounted capital (annuities plus fixed O&M) and operating cost of a solved expand() model, for the years up to
    `until` (default: all), so that plans with different horizons can be compared over the same years."""
    ys=sorted({b['B']['year'] for b in model['blocks']})
    return _total_cost(model,case,ys[-1] if until is None else until)

def two_stage(case1, case2, years1, years2, basis='deterministic', hydro_types=('hydro',), tail=0, pcm_years=None, max_iter=2,
              days=None, log=print, threads=None, mip_gap=1e-4, time_limit=None, out=None):
    """Stage 1: perfect-foresight expansion of case1 (usually zonal) over years1, with whole hydro projects as binaries.
    Stage 2: the Stage 1 hydro builds and their years are fixed; case2 (usually nodal, with candidate lines and
    substations) is expanded over years2 with hydro candidates excluded. Each year in pcm_years (default: years2) is
    then dispatched hour by hour. Days with unserved energy are added to Stage 2's representative days and Stage 2 is
    solved again, up to max_iter times. Returns builds of both stages, PCM summaries, the stress days added and the
    gap between the two plans over years2."""
    days=dict(days or {}); t0=time.time()
    b1,m1=expand(case1,years1,basis,log,threads,tail=tail,days=days,mip_gap=mip_gap,time_limit=time_limit,return_model=True)
    fixed=dated_builds(b1,types=hydro_types); log(f'stage 1: {len(fixed)} hydro projects chosen {time.time()-t0:.0f}s')
    extra={}; pcm_years=list(pcm_years or years2); hist=[]
    for it in range(max_iter+1):
        b2,m2=expand(case2,years2,basis,log,threads,fixed_builds=fixed,exclude=hydro_types,days=dict(days,extra_days=extra),
                     mip_gap=mip_gap,time_limit=time_limit,return_model=True)
        summ=[]; new=False; results={}
        for y in pcm_years:
            bl={**{n:v for n,v in fixed.items()},**cum_builds(b2,y)}
            r=pcm(case2,y,bl,log=lambda s:None,threads=threads); results[y]=r
            sd=stress_days(r)
            summ.append(dict(iteration=it,year=y,unserved_MWh=float(r['use'].unserved_MWh.sum()),
                             congested_line_hours=int(r['flows'].cong_hrs.sum()),stress_days=len(sd)))
            add=[d for d in sd if d not in extra.get(_plan_year(years2,y),[])]
            if add: extra.setdefault(_plan_year(years2,y),[]).extend(add); new=True
        hist+=summ; log(f'stage 2 iteration {it}: unserved {sum(s["unserved_MWh"] for s in summ):.0f} MWh')
        if not new or it==max_iter: break
    gap=compare_stages(b1,b2,fixed,years2)
    res=dict(stage1=b1,stage2=b2,fixed_hydro=fixed,pcm_summary=pd.DataFrame(hist),stress_days=extra,gap=gap,pcm=results,
             cost1=cost_breakdown(case1,m1,years2[-1]),cost2=_add_fixed(cost_breakdown(case2,m2,years2[-1]),case2,fixed,years2[-1]))
    if out: write_two_stage(res,out)
    return res

def _add_fixed(cost,case,fixed,until):
    """Adds the annuities of builds fixed from Stage 1 (dated hydro), so both stages carry the same capital."""
    BY=case.cfg['base_year']; D=case.cfg['discount_rate']; K={k['name']:k for k in E.candidates(case)}; extra=0.
    for n,v in fixed.items():
        k=K[n]
        for y,mw in v:
            if y<=until: extra+=mw*(k['capex']*E.crf(D,k['life'])+k['fom'])*sum(1/(1+D)**(t-BY) for t in range(y,until+1))
    out=dict(cost); out['capital']+=extra; out['total']+=extra; out['fixed_capital']=extra; return out

def _plan_year(years,y):
    return min([yy for yy in years if yy>=y],default=years[-1])

def _total_cost(m,case,until):
    """Discounted capital plus operations up to `until` for a solved expand() model."""
    BY=case.cfg['base_year']; D=case.cfg['discount_rate']; x=m['x']; K={k['name']:k for k in m['K']}
    df=lambda y: sum(1/(1+D)**(t-BY) for t in range(y,until+1))
    capex=sum(x[v]*K[n]['capex']*E.crf(D,K[n]['life'])*df(y) for (n,y),v in m['NV'].items() if y<=until)
    fom=sum(x[v]*K[n]['fom']*df(y) for (n,y),v in m['NV'].items() if y<=until); cap=capex+fom
    ops=0.; cs=np.concatenate(m['lp'].c)
    for b in m['blocks']:
        if b['B']['year']>until: continue
        cols=_block_cols(b)
        ops+=float(cs[cols]@m['x'][cols])
    return dict(until=until,capital=float(cap),capex=float(capex),fixed_om=float(fom),operations=float(ops),total=float(cap+ops))

def _block_cols(b):
    """Operating columns of a block: dispatch, flows, unserved energy and imports (all priced per hour)."""
    cols=[np.asarray(g).ravel() for _,g in b['units']]+[np.asarray(g).ravel() for _,g in b.get('imports',[])]
    cols+=[np.asarray(u['_ch']).ravel() for u,_ in b['units'] if '_ch' in u]
    cols+=[np.asarray(l[4]).ravel() for l in b['lines']]+[np.asarray(l[5]).ravel() for l in b['lines']]
    cols+=[np.asarray(c[1]).ravel() for c in b['cl']]+[np.asarray(c[2]).ravel() for c in b['cl']]+[np.asarray(b['use']).ravel()]
    if b.get('shed') is not None: cols.append(np.asarray(b['shed']).ravel())
    return np.unique(np.concatenate(cols))

def compare_stages(b1,b2,fixed,years2):
    """MW in service by type at each Stage 2 year in both plans (hydro taken from the fixed Stage 1 builds)."""
    rows=[]
    for y in years2:
        s1=b1[b1.year<=y].groupby('type').MW.sum()
        s2=b2[b2.year<=y].groupby('type').MW.sum().add(pd.Series({'hydro':sum(m for v in fixed.values() for yy,m in v if yy<=y)}),fill_value=0)
        for t in sorted(set(s1.index)|set(s2.index)):
            rows.append(dict(year=y,type=t,stage1_MW=float(s1.get(t,0)),stage2_MW=float(s2.get(t,0))))
    d=pd.DataFrame(rows,columns=['year','type','stage1_MW','stage2_MW']); d['diff_MW']=d.stage2_MW-d.stage1_MW; return d

def write_two_stage(res,out):
    os.makedirs(out,exist_ok=True)
    res['stage1'].to_csv(os.path.join(out,'stage1_builds.csv'),index=False)
    res['stage2'].to_csv(os.path.join(out,'stage2_builds.csv'),index=False)
    pd.DataFrame([dict(name=n,year=y,MW=m) for n,v in res['fixed_hydro'].items() for y,m in v]).to_csv(os.path.join(out,'fixed_hydro.csv'),index=False)
    res['pcm_summary'].to_csv(os.path.join(out,'pcm_summary.csv'),index=False)
    res['gap'].to_csv(os.path.join(out,'stage_gap_MW.csv'),index=False)
    pd.DataFrame([dict(stage=1,**res['cost1']),dict(stage=2,**res['cost2'])]).to_csv(os.path.join(out,'stage_gap_cost.csv'),index=False)
    for y,r in res['pcm'].items():
        for k,v in r.items():
            if k!='state': v.to_csv(os.path.join(out,f'pcm_{y}_{k}.csv'),index=False)
