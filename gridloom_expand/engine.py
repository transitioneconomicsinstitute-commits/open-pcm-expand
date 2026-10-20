"""Generic multi-block LP engine for expansion and chronological dispatch.

A model is a list of blocks. Each block is a set of hours of one year with an objective weight per hour.
Blocks are either representative (several cyclic segments, e.g. 12 rep days) or chronological (one segment
with a carried `state`: BESS state of charge and committed MW from the previous chunk).
Solved as one LP with HiGHS through gridloom-dispatch's LP builder, using all CPU cores by default."""
import os, numpy as np, pandas as pd, scipy.sparse as sp, scipy.sparse.csgraph
from gridloom_dispatch.lp import LP as _LP
from gridloom_dispatch.case import crf, num, CAL

def default_threads():
    """CPU cores available to this process (affinity-aware), overridable with GRIDLOOM_THREADS."""
    env=os.environ.get('GRIDLOOM_THREADS')
    if env: return max(1,int(env))
    try: return max(1,len(os.sched_getaffinity(0)))
    except AttributeError: return max(1,os.cpu_count() or 1)

class LP(_LP):
    """gridloom-dispatch LP with a HiGHS thread count (default: all cores)."""
    def __init__(s,threads=None):
        super().__init__(); s.threads=threads or default_threads()
    def solve(s,method='ipm'):
        import highspy
        A=sp.csr_matrix((np.concatenate(s.V),(np.concatenate(s.I),np.concatenate(s.J))),shape=(s.m,s.n))
        lp=highspy.HighsLp(); lp.num_col_=s.n; lp.num_row_=s.m
        lp.col_cost_=np.concatenate(s.c); lp.col_lower_=np.concatenate(s.lb); lp.col_upper_=np.concatenate(s.ub)
        lp.row_lower_=np.concatenate(s.rl); lp.row_upper_=np.concatenate(s.ru)
        lp.a_matrix_.format_=highspy.MatrixFormat.kRowwise; lp.a_matrix_.start_=A.indptr; lp.a_matrix_.index_=A.indices; lp.a_matrix_.value_=A.data
        h=highspy.Highs(); h.setOptionValue('output_flag',False); h.setOptionValue('threads',int(s.threads)); h.setOptionValue('solver',method)
        h.setOptionValue('run_crossover','off' if method=='ipm' else 'on'); h.passModel(lp); h.run()
        if method=='ipm' and h.modelStatusToString(h.getModelStatus())!='Optimal':
            h.setOptionValue('run_crossover','on'); h.run()
        sol=h.getSolution()
        return h.modelStatusToString(h.getModelStatus()), np.array(sol.col_value), np.array(sol.row_dual)

def candidates(case):
    """Expansion candidates from candidates_gen.csv (thermal, solar, wind, bess) and candidates_lines.csv."""
    K=[]
    if getattr(case,'cand_gen',None) is not None:
        for r in case.cand_gen.to_dict('records'):
            t=r['type']
            if t not in ('thermal','solar','wind','bess'): raise ValueError(f'unsupported candidate type {t!r}')
            K.append(dict(kind='gen',name=r['name'],type=t,bus=int(r['node']),capex=float(r['capex_usd_kw'])*1e3,
                life=int(r['life']),mx=num(r.get('max_mw'),np.inf),hr=num(r.get('heat_rate'),0),fp=num(r.get('fuel_usd_mmbtu'),0),
                vom=num(r.get('vom'),0),profile=r.get('profile'),mf=num(r.get('min_frac'),0),st=num(r.get('start_usd_mw'),0),
                eh=num(r.get('energy_hours'),4.0),rte=num(r.get('rte'),np.nan),first_year=int(num(r.get('first_year'),0))))
    if getattr(case,'cand_lines',None) is not None:
        for r in case.cand_lines.to_dict('records'):
            K.append(dict(kind='line',name=r['name'],frm=int(r['from']),to=int(r['to']),capex=float(r['capex_usd_mw']),
                life=int(r['life']),mx=float(r['max_mw']),x=float(r['x_pu']),first_year=int(num(r.get('first_year'),0))))
    return K

def build(case, blocks, invest=None, fixed_builds=None, uc=False, threads=None):
    """blocks: list of dict(year, hours, w, seg, lf=1, hf=1, state=None, keep=None).
    invest: dict(years=[...]) co-optimises builds; one year = one annuity, several = discounted annuities
    from commissioning to the last year (perfect foresight). fixed_builds: {candidate: MW} already built."""
    c=case.cfg; DISC=c['discount_rate']; BY=c['base_year']; RTE=c.get('storage_rte',0.85)
    rfrac=float(c.get('reserve_up_frac_load',0.0)); dfrac=float(c.get('reserve_down_frac_load',0.0)); dur=float(c.get('reserve_duration_h',1.0))
    f0=float(c.get('bess_init_soc_frac',0.5)); SB=float(c.get('s_base_mva',1.0))
    nid=case.nodes.node.values.astype(int); ni={b:i for i,b in enumerate(nid)}; N=len(nid)
    K=candidates(case); lp=LP(threads); fb=fixed_builds or {}; out=dict(blocks=[],K=K); NV={}
    hyd=case.hydro.set_index('month') if getattr(case,'hydro',None) is not None else None
    if invest:
        Ys=list(invest['years'])
        for k in K:
            for y in Ys:
                if y<k['first_year']: continue
                left=1.0 if len(Ys)==1 else sum(1/(1+DISC)**(t-BY) for t in range(y,Ys[-1]+1))
                NV[(k['name'],y)]=lp.var((),k['capex']*crf(DISC,k['life'])*left,0,max(0.,k['mx']-fb.get(k['name'],0.)))
            vs=[v for (n,_),v in NV.items() if n==k['name']]
            if len(vs)>1 and np.isfinite(k['mx']):  # cumulative build limit across planning years
                r=lp.rows((),-np.inf,max(0.,k['mx']-fb.get(k['name'],0.)))
                for v in vs: lp.a(r,v)
    capexpr=lambda nm,y:[v for (n,yy),v in NV.items() if n==nm and yy<=y]
    for B in blocks:
        y=B['year']; H=np.asarray(B['hours']); T=len(H); w=np.broadcast_to(np.asarray(B['w'],float),(T,)).copy()
        mon=CAL.month.values[H]; st=B.get('state'); chrono=st is not None
        if chrono and len(B['seg'])!=1: raise ValueError('a chronological block needs exactly one segment')
        L=case.load(y,H)*B.get('lf',1.0); bal=lp.rows((N,T),L,L); Ls=L.sum(0)
        rup=lp.rows((T,),rfrac*Ls,np.inf) if rfrac>0 else None; rdn=lp.rows((T,),dfrac*Ls,np.inf) if dfrac>0 else None
        prev=np.array([t for s0,s1 in B['seg'] for t in range(s0+1,s1)],int); pm=prev-1
        firsts=np.array([s0 for s0,_ in B['seg']]); lasts=np.array([s1-1 for _,s1 in B['seg']])
        units=[]
        for g in case.generators.to_dict('records'):
            if num(g.get('cod'),0)>y: continue
            t=g['type']; t='bess' if t=='storage' else t
            units.append(dict(name=g['name'],bus=int(g['node']),type=t,cap=float(g['mw']),inv=[],hr=num(g.get('heat_rate'),0),
                fp=num(g.get('fuel_usd_mmbtu'),0),vom=num(g.get('vom'),0),mf=num(g.get('min_frac'),0),st=num(g.get('start_usd_mw'),0),
                profile=g.get('profile'),eh=num(g.get('energy_hours'),4.0),rte=np.nan))
        for k in K:
            if k['kind']!='gen': continue
            capf=fb.get(k['name'],0.); inv=capexpr(k['name'],y)
            if capf<1e-3 and not inv: continue
            units.append(dict(k,cap=capf,inv=inv))
        gout=[]
        for u in units:
            b=ni[u['bus']]; cap=u['cap']; inv=u['inv']; t=u['type']; u['key']=f"{u['name']}|{u['bus']}"
            def capcon(var,coef=None,extra=()):
                coef=np.ones(T) if coef is None else coef
                r=lp.rows((T,),-np.inf,coef*cap); lp.a(r,var)
                for e in extra: lp.a(r,e)
                for iv in inv: lp.a(r,iv,-coef)
            if t=='thermal':
                g=lp.var((T,),(u['hr']*u['fp']+u['vom'])*w); ex=[]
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
                if hyd is not None and u['profile'] in hyd:
                    wph=np.asarray(B.get('wphys',w),float)
                    for m in np.unique(mon):
                        ix=np.where(mon==m)[0]; r=lp.rows((),-np.inf,cap*hyd.loc[m,u['profile']]*wph[ix].sum()*B.get('hf',1.0)); lp.a(r,g[ix],wph[ix])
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
        # network: existing branches and built candidate lines get DC power flow
        th=lp.var((N,T),0,-np.inf,np.inf); lines=[]; fc=c['flow_cost_usd_mwh']
        for r in case.branches.to_dict('records'):
            if num(r.get('cod'),0)<=y:
                lines.append((int(r['from']),int(r['to']),float(r['MVA']),num(r.get('loss_pct'),c['line_loss_frac']*100)/100,float(r['x_pu']),r.get('name','existing')))
        for k in K:  # built MW read as parallel circuits of the design: susceptance scales with the built fraction
            if k['kind']=='line' and fb.get(k['name'],0)>1:
                lines.append((k['frm'],k['to'],fb[k['name']],c['line_loss_frac'],k['x']*k['mx']/fb[k['name']],k['name']))
        LV=[]
        for (a_,b_,mva,loss,x,nm) in lines:
            ia,ib=ni[a_],ni[b_]; fp=lp.var((T,),fc*w,0,mva); fm=lp.var((T,),fc*w,0,mva)
            r=lp.rows((T,),0,0); lp.a(r,fp); lp.a(r,fm,-1); lp.a(r,th[ia],-SB/x); lp.a(r,th[ib],SB/x)
            lp.a(bal[ia],fp,-1); lp.a(bal[ia],fm,1-loss); lp.a(bal[ib],fp,1-loss); lp.a(bal[ib],fm,-1); LV.append((a_,b_,mva,nm,fp,fm,x))
        A=sp.coo_matrix((np.ones(len(lines)),([ni[l[0]] for l in lines],[ni[l[1]] for l in lines])),shape=(N,N))
        _,lab=sp.csgraph.connected_components(A,directed=False)
        for cmp in np.unique(lab):  # one reference angle per electrical island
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
        out['blocks'].append(dict(B=B,bal=bal,units=gout,lines=LV,cl=CL,use=use,spill=spill,L=L,w=w,nid=nid))
    out['NV']=NV; out['lp']=lp; return out

def solve(model,method='ipm'):
    st,x,dual=model['lp'].solve(method); model.update(status=st,x=x,dual=dual); return model

def carry_state(model,keep,prev=None,bi=0):
    """State at the end of the kept hours of a solved chronological block: soc {unit key: MWh}, on {unit key: MW}."""
    b=model['blocks'][bi]; x=model['x']; prev=prev or {}
    stt=dict(soc=dict(prev.get('soc',{})),on=dict(prev.get('on',{})))
    for u,_ in b['units']:
        if '_soc' in u: stt['soc'][u['key']]=float(x[u['_soc'][keep-1]])
        if '_on' in u: stt['on'][u['key']]=float(x[u['_on'][keep-1]])
    return stt

def extract(m,keep,off):
    """Results for the first `keep` hours of block 0 (look-ahead discarded)."""
    b=m['blocks'][0]; x=m['x']; du=m['dual']; T=slice(0,keep); nid=list(b['nid']); w=b['w'][T]
    price=pd.DataFrame((du[b['bal'][:,T]]/w[None,:]).T,columns=nid); price.insert(0,'hour',np.arange(off,off+keep))
    gen=pd.DataFrame([dict(name=u['name'],node=u['bus'],type=u['type'],MWh=float(x[g[T]].sum())) for u,g in b['units']])
    use=pd.DataFrame(dict(node=nid,unserved_MWh=x[b['use'][:,T]].sum(1),load_MWh=b['L'][:,T].sum(1),spill_MWh=x[b['spill'][:,T]].sum(1)))
    fl=pd.DataFrame([dict(name=l[3],frm=l[0],to=l[1],MVA=l[2],x_pu=l[6],fwd_MWh=float(x[l[4][T]].sum()),rev_MWh=float(x[l[5][T]].sum()),
        cong_hrs=int(((x[l[4][T]]>=l[2]*0.999)|(x[l[5][T]]>=l[2]*0.999)).sum())) for l in b['lines']])
    sto=pd.DataFrame([dict(hour=off+t,unit=u['key'],soc_MWh=float(x[u['_soc'][t]]),charge_MW=float(x[u['_ch'][t]]),discharge_MW=float(x[g[t]]))
        for u,g in b['units'] if '_soc' in u for t in range(keep)],columns=['hour','unit','soc_MWh','charge_MW','discharge_MW'])
    return dict(price=price,gen=gen,use=use,flows=fl,storage=sto)
