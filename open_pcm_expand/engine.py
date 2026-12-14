"""Generic multi-block LP/MILP engine for expansion and chronological dispatch.

A model is a list of blocks. Each block is a set of hours of one year with an objective weight per hour.
Blocks are either representative (several cyclic segments, e.g. 12 rep days) or chronological (one segment
with a carried `state`: BESS state of charge, committed MW and hydro energy left from the previous chunk).
Solved with HiGHS through open-pcm's LP builder, using all CPU cores by default, or optionally Gurobi
(OPEN_PCM_SOLVER=gurobi or LP(solver='gurobi')). Binary candidates (whole hydro projects, lumpy lines)
turn the problem into a MILP."""
import os, numpy as np, pandas as pd, scipy.sparse as sp, scipy.sparse.csgraph
from open_pcm.lp import LP as _LP
from open_pcm.case import crf, num
try:
    from open_pcm.case import CAL
except ImportError:  # open-pcm 0.8 dropped CAL; keep the same non-leap reference calendar
    CAL=pd.date_range('2001-01-01',periods=8760,freq='h')

GEN_TYPES=('thermal','solar','wind','bess','hydro')
SUPPORTED_CURRENCIES=('USD','EUR')
FUEL_PRICE_COLUMNS=('fuel','year','month','price_per_mmbtu','currency')
CARBON_PRICE_COLUMNS=('year','month','price_per_tonne','currency')

def _missing(v):
    """True for blank CSV cells, None and NaN/NA (but not invalid text)."""
    if v is None: return True
    if isinstance(v,float) and v!=v: return True
    if isinstance(v,str) and v.strip()=='': return True
    try: return bool(pd.isna(v))
    except (TypeError,ValueError): return False

def _optional_text(v):
    if _missing(v): return None
    s=str(v).strip(); return s or None

def _optional_raw(v):
    return None if _missing(v) else v

def _table_int(v, fname, row, field):
    if _missing(v): raise ValueError(f'{fname} row {row}: missing or invalid {field} {v!r}')
    try: f=float(v)
    except (TypeError,ValueError): raise ValueError(f'{fname} row {row}: invalid {field} {v!r}') from None
    if not np.isfinite(f) or f!=int(f): raise ValueError(f'{fname} row {row}: invalid {field} {v!r}')
    return int(f)

def _table_price(v, fname, row, field):
    if _missing(v): raise ValueError(f'{fname} row {row}: missing or non-finite {field} {v!r}')
    try: f=float(v)
    except (TypeError,ValueError): raise ValueError(f'{fname} row {row}: invalid {field} {v!r}') from None
    if not np.isfinite(f) or f<0:
        raise ValueError(f'{fname} row {row}: {field} must be finite and nonnegative, got {v!r}')
    return f

def _parse_price_table(df, fname, columns, price_col, currency, key_cols):
    """Validate a dated price table and return {(keys...,): price}. Units are fixed by the column names."""
    missing=[c for c in columns if c not in df.columns]
    if missing: raise ValueError(f'{fname}: missing required column(s) {missing}; expected {list(columns)}')
    extra=[c for c in df.columns if c not in columns]
    if extra: raise ValueError(f'{fname}: unknown column(s) {extra}; expected columns {list(columns)} (units are fixed by the schema)')
    out={}
    for i,r in enumerate(df.to_dict('records'),start=2):  # CSV line number (header is line 1)
        c=r.get('currency')
        if _missing(c) or not isinstance(c,str) or c!=currency:
            raise ValueError(f'{fname} row {i}: currency {c!r} does not match case currency {currency!r}')
        year=_table_int(r.get('year'),fname,i,'year')
        if year<1: raise ValueError(f'{fname} row {i}: invalid year {r.get("year")!r}')
        month=_table_int(r.get('month'),fname,i,'month')
        if not 1<=month<=12: raise ValueError(f'{fname} row {i}: invalid month {r.get("month")!r}; expected 1..12')
        price=_table_price(r.get(price_col),fname,i,price_col)
        keys=[]
        for k in key_cols:
            if k=='year': keys.append(year)
            elif k=='month': keys.append(month)
            else:
                v=_optional_text(r.get(k))
                if v is None: raise ValueError(f'{fname} row {i}: invalid {k} key {r.get(k)!r}')
                keys.append(v)
        key=tuple(keys)
        if key in out: raise ValueError(f'{fname}: duplicate key {key}')
        out[key]=price
    return out

def _price_context(case):
    """None when neither dated price file is supplied (legacy scalar fuel cost); otherwise parsed tables."""
    fdf=getattr(case,'fuel_prices',None); cdf=getattr(case,'carbon_prices',None)
    required=case.cfg.get('require_dated_prices',False)
    if not isinstance(required,bool): raise ValueError('require_dated_prices must be true or false')
    if required and (fdf is None or cdf is None):
        raise ValueError('require_dated_prices needs both fuel_prices.csv and carbon_prices.csv; scalar fallback is disabled')
    if fdf is None and cdf is None: return None
    cur=case.cfg.get('currency','USD')
    if not isinstance(cur,str) or cur not in SUPPORTED_CURRENCIES:
        raise ValueError(f'unsupported currency {cur!r} in case.json; supported currencies are {list(SUPPORTED_CURRENCIES)}')
    fuel=None if fdf is None else _parse_price_table(fdf,'fuel_prices.csv',FUEL_PRICE_COLUMNS,'price_per_mmbtu',cur,('fuel','year','month'))
    carbon=None if cdf is None else _parse_price_table(cdf,'carbon_prices.csv',CARBON_PRICE_COLUMNS,'price_per_tonne',cur,('year','month'))
    return dict(currency=cur,fuel=fuel,carbon=carbon,checked_fuel=set(),checked_carbon=set())

def _require_fuel_year(ctx, fuel, year):
    key=(fuel,year)
    if key in ctx['checked_fuel']: return
    months=[m for m in range(1,13) if (fuel,year,m) not in ctx['fuel']]
    if months:
        raise ValueError(f'fuel_prices.csv: missing months {months} for fuel {fuel!r} year {year}; '
                         'all 12 months of the exact block year are required (no prior-year reuse or interpolation)')
    ctx['checked_fuel'].add(key)

def _require_carbon_year(ctx, year):
    if year in ctx['checked_carbon']: return
    months=[m for m in range(1,13) if (year,m) not in ctx['carbon']]
    if months:
        raise ValueError(f'carbon_prices.csv: missing months {months} for year {year}; '
                         'all 12 months of the exact block year are required (no prior-year reuse or interpolation)')
    ctx['checked_carbon'].add(year)

def _thermal_cost_vector(u, year, mon, ctx):
    """Money/MWh for a thermal unit in the exact block year and calendar months."""
    name=u['name']; fuel=_optional_text(u.get('fuel'))
    if fuel is None:
        raise ValueError(f'thermal unit {name!r}: explicit fuel name is required when fuel/carbon price files are supplied')
    co2=u.get('co2')
    if co2 is None:
        raise ValueError(f'thermal unit {name!r}: explicit finite nonnegative co2_t_per_mmbtu is required when fuel/carbon price files are supplied')
    try: co2=float(co2)
    except (TypeError,ValueError): raise ValueError(f'thermal unit {name!r}: invalid co2_t_per_mmbtu {u.get("co2")!r}') from None
    if not np.isfinite(co2) or co2<0:
        raise ValueError(f'thermal unit {name!r}: co2_t_per_mmbtu must be finite and nonnegative, got {u.get("co2")!r}')
    hr=u['hr']
    if ctx['fuel'] is not None:
        _require_fuel_year(ctx,fuel,year)
        fp=np.array([ctx['fuel'][(fuel,year,int(m))] for m in mon],float)
    else:
        fp=np.full(len(mon),u['fp'],float)
    cost=hr*fp+u['vom']
    if ctx['carbon'] is not None:
        _require_carbon_year(ctx,year)
        cp=np.array([ctx['carbon'][(year,int(m))] for m in mon],float)
        cost=cost+hr*co2*cp
    return cost

def link_type(v):
    """Normalise the optional `link_type` of a branch or candidate line: `ac` (default) or `dc`/`hvdc`."""
    if v is None or (isinstance(v,float) and v!=v): return 'ac'
    s=str(v).strip().lower()
    if s in ('','ac','ac_line','acline'): return 'ac'
    if s in ('dc','hvdc','dc_line','dcline'): return 'dc'
    raise ValueError(f'unsupported link_type {v!r}; expected ac or dc')

def default_threads():
    """CPU cores available to this process (affinity-aware), overridable with OPEN_PCM_THREADS."""
    env=os.environ.get('OPEN_PCM_THREADS')
    if env: return max(1,int(env))
    try: return max(1,len(os.sched_getaffinity(0)))
    except AttributeError: return max(1,os.cpu_count() or 1)

def solver_name(solver=None):
    """Solver backend: 'highs' (default) or 'gurobi'. `solver` overrides OPEN_PCM_SOLVER."""
    v=solver if solver is not None else os.environ.get('OPEN_PCM_SOLVER','highs')
    v='' if v is None else str(v).strip().lower()
    if v in ('','highs'): return 'highs'
    if v=='gurobi': return 'gurobi'
    raise ValueError(f"unsupported solver {solver if solver is not None else v!r}; expected 'highs' or 'gurobi'")

def _solve_params(mip_gap,time_limit):
    try: g=float(mip_gap)
    except (TypeError,ValueError): raise ValueError('mip_gap must be a finite number >= 0') from None
    if not np.isfinite(g) or g<0: raise ValueError('mip_gap must be a finite number >= 0')
    if time_limit is not None:
        try: t=float(time_limit)
        except (TypeError,ValueError): raise ValueError('time_limit must be finite and >= 0') from None
        if not np.isfinite(t) or t<0: raise ValueError('time_limit must be finite and >= 0')
    return g, (None if time_limit is None else float(time_limit))

class LP(_LP):
    """open-pcm LP with a HiGHS/Gurobi thread count (default: all cores), optional solver and integer columns."""
    def __init__(s,threads=None,solver=None):
        super().__init__(); s.threads=threads or default_threads(); s.integ=[]; s.solver=solver_name(solver)
    def ivar(s,shape,cost=0.,lb=0.,ub=1.):
        v=s.var(shape,cost,lb,ub); s.integ.append(np.asarray(v).ravel()); return v
    def solve(s,method='ipm',mip_gap=1e-4,time_limit=None):
        mip_gap,time_limit=_solve_params(mip_gap,time_limit)
        if s.solver=='gurobi':
            from . import gurobi_backend
            return gurobi_backend.solve(s,method=method,mip_gap=mip_gap,time_limit=time_limit)
        import highspy
        A=sp.csr_matrix((np.concatenate(s.V),(np.concatenate(s.I),np.concatenate(s.J))),shape=(s.m,s.n))
        lp=highspy.HighsLp(); lp.num_col_=s.n; lp.num_row_=s.m
        lp.col_cost_=np.concatenate(s.c); lp.col_lower_=np.concatenate(s.lb); lp.col_upper_=np.concatenate(s.ub)
        lp.row_lower_=np.concatenate(s.rl); lp.row_upper_=np.concatenate(s.ru)
        lp.a_matrix_.format_=highspy.MatrixFormat.kRowwise; lp.a_matrix_.start_=A.indptr; lp.a_matrix_.index_=A.indices; lp.a_matrix_.value_=A.data
        mip=bool(s.integ)
        if mip:
            it=np.zeros(s.n,int); it[np.concatenate(s.integ)]=1
            lp.integrality_=[highspy.HighsVarType.kInteger if v else highspy.HighsVarType.kContinuous for v in it]
        h=highspy.Highs(); h.setOptionValue('output_flag',False); h.setOptionValue('threads',int(s.threads))
        if time_limit is not None: h.setOptionValue('time_limit',float(time_limit))
        if mip: h.setOptionValue('mip_rel_gap',float(mip_gap))
        else: h.setOptionValue('solver',method); h.setOptionValue('run_crossover','off' if method=='ipm' else 'on')
        h.passModel(lp); h.run()
        if not mip and method=='ipm' and h.modelStatusToString(h.getModelStatus())!='Optimal':
            h.setOptionValue('run_crossover','on'); h.run()
        st=h.modelStatusToString(h.getModelStatus()); sol=h.getSolution()
        x=np.array(sol.col_value)
        dual=np.zeros(s.m) if mip else np.array(sol.row_dual)
        if mip and st=='Time limit reached' and len(x)==s.n: st='Feasible'
        return st, x, dual

def candidates(case):
    """Expansion candidates from candidates_gen.csv (thermal, solar, wind, bess, hydro) and candidates_lines.csv.
    Hydro candidates are binary by default: the design MW in max_mw is built whole or not at all, and candidates
    sharing a `site` are alternatives (at most one is built). Lines can be binary too, and their cost can be
    given per km (km, usd_per_km) instead of per MW."""
    K=[]
    if getattr(case,'cand_gen',None) is not None:
        for r in case.cand_gen.to_dict('records'):
            t=r['type']
            if t not in GEN_TYPES: raise ValueError(f'unsupported candidate type {t!r}')
            site=r.get('site'); site=None if site is None or site!=site or str(site).strip()=='' else str(site)
            K.append(dict(kind='gen',name=r['name'],type=t,bus=int(r['node']),capex=float(r['capex_usd_kw'])*1e3,
                fom=num(r.get('fom_usd_kw_yr'),0)*1e3,life=int(r['life']),mx=num(r.get('max_mw'),np.inf),
                hr=num(r.get('heat_rate'),0),fp=num(r.get('fuel_usd_mmbtu'),0),vom=num(r.get('vom'),0),profile=r.get('profile'),
                fuel=_optional_text(r.get('fuel')),co2=_optional_raw(r.get('co2_t_per_mmbtu')),
                mf=num(r.get('min_frac'),0),st=num(r.get('start_usd_mw'),0),eh=num(r.get('energy_hours'),4.0),rte=num(r.get('rte'),np.nan),
                first_year=int(num(r.get('first_year'),0)),rate=num(r.get('max_mw_per_year'),np.inf),
                binary=bool(num(r.get('binary'),1 if t=='hydro' else 0)),site=site,
                conv=num(r.get('mwh_per_hm3'),np.nan)))
    if getattr(case,'cand_lines',None) is not None:
        for r in case.cand_lines.to_dict('records'):
            mx=float(r['max_mw']); km=num(r.get('km'),np.nan); upk=num(r.get('usd_per_km'),np.nan)
            capex=km*upk/mx if km==km and upk==upk else float(r['capex_usd_mw'])
            lt=link_type(r.get('link_type'))
            x=num(r.get('x_pu'),np.nan) if lt=='dc' else float(r['x_pu'])
            K.append(dict(kind='line',name=r['name'],type='line',frm=int(r['from']),to=int(r['to']),capex=capex,fom=0.,
                life=int(r['life']),mx=mx,x=x,link_type=lt,first_year=int(num(r.get('first_year'),0)),rate=np.inf,
                binary=bool(num(r.get('binary'),0)),site=None))
    return K

def fixed_lookup(fixed_builds):
    """fixed_builds maps a candidate name to MW (built before the study) or to [(year, MW), ...] (dated builds).
    Returns f(name, year) -> MW in service in that year."""
    fb={}
    for n,v in (fixed_builds or {}).items():
        fb[n]=[(-10**9,float(v))] if np.isscalar(v) else [(int(y),float(m)) for y,m in v]
    return lambda n,y=10**9: sum(m for yy,m in fb.get(n,()) if yy<=y), set(fb)

def sites_table(case):
    """hydro_sites.csv (site, inflow, downstream, storage_hm3, min_frac, init_frac, reservoir) or None.
    `inflow` names a column of inflows.csv (month, hm3 of local inflow per month). `reservoir`, when given, is the
    candidate whose build makes the storage available; otherwise the storage exists."""
    t=getattr(case,'hydro_sites',None)
    if t is None: return None
    out={}
    for r in t.to_dict('records'):
        ds=r.get('downstream'); res=r.get('reservoir')
        out[str(r['site'])]=dict(inflow=r['inflow'],down=None if ds is None or ds!=ds or str(ds).strip()=='' else str(ds),
            vmax=num(r.get('storage_hm3'),0),vmin=num(r.get('min_frac'),0),v0=num(r.get('init_frac'),0.5),
            res=None if res is None or res!=res or str(res).strip()=='' else str(res))
    return out

def build(case, blocks, invest=None, fixed_builds=None, uc=False, threads=None):
    """blocks: list of dict(year, hours, w, seg, lf=1, hf=1, wphys, state=None, keep=None, hydro_budget=None).
    invest: dict(years=[...], tail=0, exclude=()) co-optimises builds; one year = one annuity, several = discounted
    annuities from commissioning to the last year plus `tail` extra years (perfect foresight). Candidates whose type
    or name is in `exclude` are not offered. fixed_builds: {candidate: MW} or {candidate: [(year, MW)]}."""
    c=case.cfg; DISC=c['discount_rate']; BY=c['base_year']; RTE=c.get('storage_rte',0.85)
    rfrac=float(c.get('reserve_up_frac_load',0.0)); dfrac=float(c.get('reserve_down_frac_load',0.0)); dur=float(c.get('reserve_duration_h',1.0))
    f0=float(c.get('bess_init_soc_frac',0.5)); SB=float(c.get('s_base_mva',1.0))
    nid=case.nodes.node.values.astype(int); ni={b:i for i,b in enumerate(nid)}; N=len(nid)
    K=candidates(case); pctx=_price_context(case); lp=LP(threads); fbv,fixed_names=fixed_lookup(fixed_builds); out=dict(blocks=[],K=K); NV={}; BV={}
    hyd=case.hydro.set_index('month') if getattr(case,'hydro',None) is not None else None
    SITES=sites_table(case); infl=case.inflows.set_index('month') if SITES is not None else None
    imports=getattr(case,'imports',None)
    if invest:
        Ys=list(invest['years']); tail=int(invest.get('tail',0)); excl=set(invest.get('exclude',()))
        dsum=lambda a,b:sum(1/(1+DISC)**(t-BY) for t in range(a,b+1))
        for k in K:
            if k['type'] in excl or k['name'] in excl: continue
            if k['binary'] and k['name'] in fixed_names: continue
            room=max(0.,k['mx']-fbv(k['name']))
            for i,y in enumerate(Ys):
                if y<k['first_year']: continue
                left=1.0 if len(Ys)==1 else dsum(y,Ys[-1]+tail)
                step=(y-(Ys[i-1] if i else BY))
                ub=room if k['binary'] else min(room,k['rate']*step)
                NV[(k['name'],y)]=v=lp.var((),(k['capex']*crf(DISC,k['life'])+k['fom'])*left,0,ub)
                if k['binary']:
                    b=lp.ivar(()); BV[(k['name'],y)]=b; r=lp.rows((),0,0); lp.a(r,v); lp.a(r,b,-room)
            vs=[v for (n,_),v in NV.items() if n==k['name']]
            if len(vs)>1 and np.isfinite(k['mx']):  # cumulative build limit across planning years
                r=lp.rows((),-np.inf,room)
                for v in vs: lp.a(r,v)
        bys={}
        for k in K:  # alternatives at one site: at most one design, once
            if k['site'] and k['binary']:
                bys.setdefault(k['site'],[]).extend(v for (n,_),v in BV.items() if n==k['name'])
        for s_,vs in bys.items():
            if len(vs)>1:
                r=lp.rows((),-np.inf,1)
                for v in vs: lp.a(r,v)
    capexpr=lambda nm,y:[v for (n,yy),v in NV.items() if n==nm and yy<=y]
    KN={k['name']:k for k in K}
    for B in blocks:
        y=B['year']; H=np.asarray(B['hours']); T=len(H); w=np.broadcast_to(np.asarray(B['w'],float),(T,)).copy()
        wph=np.broadcast_to(np.asarray(B.get('wphys',w),float),(T,)).copy()
        mon=CAL.month.values[H]; st=B.get('state'); chrono=st is not None
        if chrono and len(B['seg'])!=1: raise ValueError('a chronological block needs exactly one segment')
        L=case.load(y,H)*B.get('lf',1.0); bal=lp.rows((N,T),L,L); Ls=L.sum(0)
        rup=lp.rows((T,),rfrac*Ls,np.inf) if rfrac>0 else None; rdn=lp.rows((T,),dfrac*Ls,np.inf) if dfrac>0 else None
        # reserve shortfall is priced (default: VOLL) so a short system shows unserved reserve instead of failing
        rpen=float(c.get('reserve_shortfall_usd_mwh',c['voll_usd_mwh']))
        if rup is not None: lp.a(rup,lp.var((T,),rpen*w))
        if rdn is not None: lp.a(rdn,lp.var((T,),rpen*w))
        prev=np.array([t for s0,s1 in B['seg'] for t in range(s0+1,s1)],int); pm=prev-1
        firsts=np.array([s0 for s0,_ in B['seg']]); lasts=np.array([s1-1 for _,s1 in B['seg']])
        units=[]
        for g in case.generators.to_dict('records'):
            if num(g.get('cod'),0)>y: continue
            if num(g.get('retire'),np.inf)<=y: continue
            t=g['type']; t='bess' if t=='storage' else t
            site=g.get('site'); site=None if site is None or site!=site or str(site).strip()=='' else str(site)
            units.append(dict(name=g['name'],bus=int(g['node']),type=t,cap=float(g['mw']),inv=[],hr=num(g.get('heat_rate'),0),
                fp=num(g.get('fuel_usd_mmbtu'),0),vom=num(g.get('vom'),0),mf=num(g.get('min_frac'),0),st=num(g.get('start_usd_mw'),0),
                profile=g.get('profile'),eh=num(g.get('energy_hours'),4.0),rte=np.nan,site=site,conv=num(g.get('mwh_per_hm3'),np.nan),
                fuel=_optional_text(g.get('fuel')),co2=_optional_raw(g.get('co2_t_per_mmbtu'))))
        for k in K:
            if k['kind']!='gen': continue
            capf=fbv(k['name'],y); inv=capexpr(k['name'],y)
            if capf<1e-3 and not inv: continue
            units.append(dict(k,cap=capf,inv=inv))
        gout=[]; turb={}  # turbined water by site: list of (var, weight vector) per unit
        for u in units:
            b=ni[u['bus']]; cap=u['cap']; inv=u['inv']; t=u['type']; u['key']=f"{u['name']}|{u['bus']}"
            def capcon(var,coef=None,extra=()):
                coef=np.ones(T) if coef is None else coef
                r=lp.rows((T,),-np.inf,coef*cap); lp.a(r,var)
                for e in extra: lp.a(r,e)
                for iv in inv: lp.a(r,iv,-coef)
            if t=='thermal':
                cost=(u['hr']*u['fp']+u['vom'])*w if pctx is None else _thermal_cost_vector(u,y,mon,pctx)*w
                g=lp.var((T,),cost); ex=[]
                if rup is not None: ru=lp.var((T,),0.01*w); lp.a(rup,ru); ex.append(ru)
                if uc:
                    on=lp.var((T,)); sv=lp.var((T,),u['st']*w); capcon(on); u['_on']=on
                    r=lp.rows((T,),-np.inf,0); lp.a(r,g); lp.a(r,on,-1)
                    for e in ex: lp.a(r,e)
                    r=lp.rows((T,),0,np.inf); lp.a(r,g); lp.a(r,on,-u['mf'])
                    if len(prev): r=lp.rows((len(prev),),0,np.inf); lp.a(r,sv[prev]); lp.a(r,on[prev],-1); lp.a(r,on[pm],1)
                    if chrono:
                        o0=st.get('on',{}).get(u['key'],0.0); r=lp.rows((1,),-o0,np.inf); lp.a(r,sv[firsts]); lp.a(r,on[firsts],-1)
                else: capcon(g,extra=ex)
                if rdn is not None:
                    rd=lp.var((T,),0.01*w); lp.a(rdn,rd); r=lp.rows((T,),0,np.inf); lp.a(r,g); lp.a(r,rd,-1)
            elif t in ('solar','wind'):
                cf=case.profiles[u['profile']].values[H]
                if inv: g=lp.var((T,),u['vom']*w); capcon(g,cf)
                else: g=lp.var((T,),u['vom']*w,0,cap*cf)
            elif t=='hydro':
                g=lp.var((T,),u['vom']*w); capcon(g)
                bud=(B.get('hydro_budget') or {}).get(u['key'])
                water=SITES is not None and u.get('site') in SITES and u.get('conv')==u.get('conv')
                if bud is not None:  # chronological chunk: energy left in each month, rationed by the driver
                    u['_months']=mon
                    for m_,lim in bud.items():
                        ix=np.where(mon==m_)[0]
                        if len(ix): r=lp.rows((),-np.inf,lim); lp.a(r,g[ix])
                elif water and not chrono:
                    turb.setdefault(u['site'],[]).append((g,wph/u['conv']))
                elif hyd is not None and u['profile'] in hyd:
                    for m_ in np.unique(mon):
                        ix=np.where(mon==m_)[0]; frac=hyd.loc[m_,u['profile']]*wph[ix].sum()*B.get('hf',1.0)
                        r=lp.rows((),-np.inf,cap*frac); lp.a(r,g[ix],wph[ix])
                        for iv in inv: lp.a(r,iv,-frac)
            elif t=='bess':
                E=u['eh']; eta=np.sqrt(u['rte'] if u['rte']==u['rte'] else RTE)
                g=lp.var((T,)); ch=lp.var((T,)); soc=lp.var((T,)); exu=[]; exd=[]
                if rup is not None: ru=lp.var((T,),0.01*w); lp.a(rup,ru); exu=[ru]
                if rdn is not None: rd=lp.var((T,),0.01*w); lp.a(rdn,rd); exd=[rd]
                capcon(g,extra=exu); capcon(ch,extra=exd); capcon(soc,np.full(T,E)); u['_soc']=soc; u['_ch']=ch
                # reserves deliverable for `dur` hours: up from stored energy, down into energy headroom
                if exu: r=lp.rows((T,),0,np.inf); lp.a(r,soc); lp.a(r,exu[0],-dur/eta)
                if exd:
                    r=lp.rows((T,),-np.inf,E*cap); lp.a(r,soc); lp.a(r,exd[0],dur*eta)
                    for iv in inv: lp.a(r,iv,-E)
                if len(prev): r=lp.rows((len(prev),),0,0); lp.a(r,soc[prev]); lp.a(r,soc[pm],-1); lp.a(r,ch[prev],-eta); lp.a(r,g[prev],1/eta)
                if chrono:
                    s0=st.get('soc',{}).get(u['key']); v0=f0*E*cap if s0 is None else s0
                    r=lp.rows((1,),v0,v0); lp.a(r,soc[firsts]); lp.a(r,ch[firsts],-eta); lp.a(r,g[firsts],1/eta)
                    if s0 is None:
                        for iv in inv: lp.a(r,iv,-f0*E)
                else:  # representative days: cyclic per segment
                    r=lp.rows((len(firsts),),0,0); lp.a(r,soc[firsts]); lp.a(r,soc[lasts],-1); lp.a(r,ch[firsts],-eta); lp.a(r,g[firsts],1/eta)
                lp.a(bal[b],ch,-1)
            else: raise ValueError(f'unknown generator type {t!r}')
            lp.a(bal[b],g); gout.append((u,g))
        # monthly water balance of each hydro site (representative blocks), with the cascade passing releases down
        HW=None
        if SITES is not None and not chrono:
            ms=sorted(np.unique(mon)); nm=len(ms); HW={}
            for s_,S in SITES.items():
                vmax=S['vmax']; resv=[]
                if S['res'] is not None:
                    vmax=S['vmax']*min(1.,fbv(S['res'],y)/max(1e-9,KN[S['res']]['mx'])); resv=capexpr(S['res'],y)
                V=lp.var((nm,)); spl=lp.var((nm,)); HW[s_]=dict(V=V,spill=spl,months=ms)
                r=lp.rows((nm,),-np.inf,vmax); lp.a(r,V)  # storage capacity, enlarged by a built reservoir
                for iv in resv: lp.a(r,iv,-S['vmax']/KN[S['res']]['mx'])
                if S['vmin']>0:
                    r=lp.rows((nm,),vmax*S['vmin'],np.inf); lp.a(r,V)
                    for iv in resv: lp.a(r,iv,-S['vmax']*S['vmin']/KN[S['res']]['mx'])
            for s_,S in SITES.items():
                V=HW[s_]['V']; spl=HW[s_]['spill']
                for j,m_ in enumerate(ms):
                    ix=np.where(mon==m_)[0]; days=wph[ix].sum()/24.; md=CAL[CAL.month==m_].day.nunique(); sc=days/md
                    inflow=float(infl.loc[m_,S['inflow']])*B.get('hf',1.0)*sc
                    # V[j] - V[j-1] = inflow + upstream releases - turbined - spilled   (cyclic over the year)
                    r=lp.rows((),inflow,inflow); lp.a(r,V[j]); lp.a(r,V[j-1],-1); lp.a(r,spl[j])
                    for g,cw in turb.get(s_,[]): lp.a(r,g[ix],cw[ix])
                    for up,U in SITES.items():
                        if U['down']==s_:
                            lp.a(r,HW[up]['spill'][j],-1)
                            for g,cw in turb.get(up,[]): lp.a(r,g[ix],-cw[ix])
        # priced import and export links
        IMP=[]
        if imports is not None:
            for r_ in imports.to_dict('records'):
                if num(r_.get('first_year'),0)>y: continue
                b=ni[int(r_['node'])]; mx=float(r_['max_mw'])
                gi=lp.var((T,),float(r_['price_usd_mwh'])*w,0,mx); lp.a(bal[b],gi)
                cap_gwh=num(r_.get('annual_gwh'),np.nan)
                if cap_gwh==cap_gwh:
                    lim=cap_gwh*1e3*(wph.sum()/8760. if not chrono else T/8760.)
                    r=lp.rows((),-np.inf,lim); lp.a(r,gi,wph if not chrono else 1.)
                u=dict(name=r_['name'],bus=int(r_['node']),type='import',key=f"{r_['name']}|{int(r_['node'])}"); gout.append((u,gi)); IMP.append((u,gi))
                emx=num(r_.get('export_max_mw'),0)
                if emx>0:
                    ge=lp.var((T,),-num(r_.get('export_price_usd_mwh'),0)*w,0,emx); lp.a(bal[b],ge,-1)
                    u=dict(name=r_['name']+'_export',bus=int(r_['node']),type='export',key=f"{r_['name']}_export|{int(r_['node'])}"); IMP.append((u,ge))
        # network: existing branches and built candidate lines. AC lines get the DC power-flow angle equation;
        # HVDC lines are controllable bidirectional transport links (no angle equation, losses in the nodal balance).
        th=lp.var((N,T),0,-np.inf,np.inf); lines=[]; fc=c['flow_cost_usd_mwh']
        for r in case.branches.to_dict('records'):
            if num(r.get('cod'),0)<=y and num(r.get('retire'),np.inf)>y:
                lt=link_type(r.get('link_type'))
                x=np.nan if lt=='dc' else float(r['x_pu'])  # x_pu is ignored (and reported as NaN) for HVDC
                lines.append((int(r['from']),int(r['to']),float(r['MVA']),num(r.get('loss_pct'),c['line_loss_frac']*100)/100,
                              x,r.get('name','existing'),lt))
        for k in K:  # built MW read as parallel circuits of the design for AC lines; HVDC keeps its own x ignored
            mw=fbv(k['name'],y)
            if k['kind']=='line' and mw>1:
                x=np.nan if k['link_type']=='dc' else k['x']*k['mx']/mw
                lines.append((k['frm'],k['to'],mw,c['line_loss_frac'],x,k['name'],k['link_type']))
        LV=[]
        for (a_,b_,mva,loss,x,nm,lt) in lines:
            ia,ib=ni[a_],ni[b_]; fp=lp.var((T,),fc*w,0,mva); fm=lp.var((T,),fc*w,0,mva)
            if lt=='ac':
                r=lp.rows((T,),0,0); lp.a(r,fp); lp.a(r,fm,-1); lp.a(r,th[ia],-SB/x); lp.a(r,th[ib],SB/x)
            lp.a(bal[ia],fp,-1); lp.a(bal[ia],fm,1-loss); lp.a(bal[ib],fp,1-loss); lp.a(bal[ib],fm,-1)
            LV.append((a_,b_,mva,nm,fp,fm,x,lt))
        ac=[l for l in lines if l[6]=='ac']  # HVDC links do not join AC electrical islands
        A=sp.coo_matrix((np.ones(len(ac)),([ni[l[0]] for l in ac],[ni[l[1]] for l in ac])),shape=(N,N))
        _,lab=sp.csgraph.connected_components(A,directed=False)
        for cmp in np.unique(lab):  # one reference angle per AC electrical island
            i0=int(np.where(lab==cmp)[0][0]); rr=lp.rows((T,),0,0); lp.a(rr,th[i0])
        CL=[]
        if invest:  # unbuilt candidate lines are transport links during expansion
            for k in K:
                if k['kind']!='line': continue
                inv=capexpr(k['name'],y)
                if not inv: continue
                ia,ib=ni[k['frm']],ni[k['to']]; loss=c['line_loss_frac']; fp=lp.var((T,),fc*w); fm=lp.var((T,),fc*w)
                for f in (fp,fm):
                    r=lp.rows((T,),-np.inf,0); lp.a(r,f)
                    for iv in inv: lp.a(r,iv,-1)
                lp.a(bal[ia],fp,-1); lp.a(bal[ia],fm,1-loss); lp.a(bal[ib],fp,1-loss); lp.a(bal[ib],fm,-1); CL.append((k['name'],fp,fm))
        use=lp.var((N,T),c['voll_usd_mwh']*w[None,:],0,L); lp.a(bal,use)
        spill=lp.var((N,T)); lp.a(bal,spill,-1)
        out['blocks'].append(dict(B=B,bal=bal,units=gout,imports=IMP,lines=LV,cl=CL,use=use,spill=spill,L=L,w=w,wph=wph,nid=nid,water=HW,mon=mon))
    out['NV']=NV; out['BV']=BV; out['lp']=lp; return out

def solve(model,method='ipm',mip_gap=1e-4,time_limit=None):
    st,x,dual=model['lp'].solve(method,mip_gap=mip_gap,time_limit=time_limit)
    c=np.concatenate(model['lp'].c); model.update(status=st,x=x,dual=dual,obj=float(c@x) if len(x)==len(c) else np.nan)
    rep=getattr(model['lp'],'report',None)
    if rep is not None: model['report']=rep
    return model

def ok(model):
    return model['status'] in ('Optimal','Feasible')

def carry_state(model,keep,prev=None,bi=0):
    """State at the end of the kept hours of a solved chronological block: soc {unit key: MWh}, on {unit key: MW},
    hydro_left {unit key: {month: MWh}} reduced by the energy used in the kept hours."""
    b=model['blocks'][bi]; x=model['x']; prev=prev or {}
    stt=dict(soc=dict(prev.get('soc',{})),on=dict(prev.get('on',{})),hydro_left={k:dict(v) for k,v in prev.get('hydro_left',{}).items()})
    for u,g in b['units']:
        if '_soc' in u: stt['soc'][u['key']]=float(x[u['_soc'][keep-1]])
        if '_on' in u: stt['on'][u['key']]=float(x[u['_on'][keep-1]])
        if '_months' in u and u['key'] in stt['hydro_left']:
            used=x[g[:keep]]; mon=u['_months'][:keep]
            for m_ in np.unique(mon):
                left=stt['hydro_left'][u['key']]; left[int(m_)]=max(0.,left.get(int(m_),0.)-float(used[mon==m_].sum()))
    return stt

def extract(m,keep,off):
    """Results for the first `keep` hours of block 0 (look-ahead discarded)."""
    b=m['blocks'][0]; x=m['x']; du=m['dual']; T=slice(0,keep); nid=list(b['nid']); w=b['w'][T]
    price=pd.DataFrame((du[b['bal'][:,T]]/w[None,:]).T,columns=nid); price.insert(0,'hour',np.arange(off,off+keep))
    gen=pd.DataFrame([dict(name=u['name'],node=u['bus'],type=u['type'],MWh=float(x[g[T]].sum())) for u,g in b['units']])
    use=pd.DataFrame(dict(node=nid,unserved_MWh=x[b['use'][:,T]].sum(1),load_MWh=b['L'][:,T].sum(1),spill_MWh=x[b['spill'][:,T]].sum(1)))
    uh=pd.DataFrame(dict(hour=np.arange(off,off+keep),unserved_MW=x[b['use'][:,T]].sum(0)))
    fl=pd.DataFrame([dict(name=l[3],frm=l[0],to=l[1],MVA=l[2],x_pu=l[6],link_type=l[7],fwd_MWh=float(x[l[4][T]].sum()),rev_MWh=float(x[l[5][T]].sum()),
        cong_hrs=int(((x[l[4][T]]>=l[2]*0.999)|(x[l[5][T]]>=l[2]*0.999)).sum())) for l in b['lines']])
    ch=pd.DataFrame([dict(hour=off+t,name=l[3]) for l in b['lines'] for t in range(keep)
        if x[l[4][t]]>=l[2]*0.999 or x[l[5][t]]>=l[2]*0.999],columns=['hour','name'])
    sto=pd.DataFrame([dict(hour=off+t,unit=u['key'],soc_MWh=float(x[u['_soc'][t]]),charge_MW=float(x[u['_ch'][t]]),discharge_MW=float(x[g[t]]))
        for u,g in b['units'] if '_soc' in u for t in range(keep)],columns=['hour','unit','soc_MWh','charge_MW','discharge_MW'])
    return dict(price=price,gen=gen,use=use,unserved_hourly=uh,flows=fl,congestion=ch,storage=sto)
