import os, importlib, numpy as np, pytest
import open_pcm_expand as P
import open_pcm_expand.engine as E
from open_pcm.n1_sens import ptdf, bridges, lodf
from open_pcm.n1_lp import branch_flows

X=importlib.import_module('open_pcm_expand.expand')
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')
FULL={'mode':'preventive','contingencies':'full'}

def _case(n1=None):
    c=P.Case(CASE)
    if n1 is not None: c.cfg=dict(c.cfg,n1=n1)
    return c

def _solve_obj(c, year):
    H,seg,wd=P.rep_days(c,year)
    blocks=[dict(year=year,hours=H,w=wd*p,wphys=wd,seg=seg,lf=lf,hf=hf,tag=nm) for nm,lf,hf,p in c.scenarios['deterministic']]
    return X._solve_n1(c,lambda n1: E.build(c,blocks,invest=dict(years=[year]),n1=n1),'n1 test',1e-4,None,lambda s: None)

@pytest.fixture(scope='module')
def full_builds():
    b=P.expand_year(_case(FULL),2027,log=lambda s: None)
    return P.cum_builds(b,2027)

def test_no_n1_unchanged():
    b0=P.expand_year(_case(),2027,log=lambda s: None)
    boff=P.expand_year(_case({'mode':'off'}),2027,log=lambda s: None)
    assert b0.equals(boff)

def test_expand_year_full_n1():
    c0=_case(); c1=_case(FULL)
    b0=P.expand_year(c0,2027,log=lambda s: None)
    b1=P.expand_year(c1,2027,log=lambda s: None)
    m0=_solve_obj(_case(),2027); m=_solve_obj(_case(FULL),2027)
    tot0=b0[b0.kind.isin(['gen','line'])].MW.sum(); tot1=b1[b1.kind.isin(['gen','line'])].MW.sum()
    assert tot1>=tot0-1e-3 or m['obj']>=m0['obj']-1e-6
    assert len(m['n1_log'])>=1 and m['n1_log'][-1]['violations']==0

def test_pcm_full_n1_post_outage_flows(full_builds, monkeypatch):
    c=_case(FULL); models=[]
    orig=X._solve_n1
    def wrap(*a,**kw):
        m=orig(*a,**kw); models.append(m); return m
    monkeypatch.setattr(X,'_solve_n1',wrap)
    r=P.pcm(c,2027,full_builds,span=(0,48),chunk=24,log=lambda s: None)
    assert len(models)==2
    m=models[-1]; b=m['blocks'][0]; T=len(b['w']); x=m['x']
    ac=b['n1_ac']; nid=list(b['nid'])
    Pmat,bidx,nidx=ptdf(nid,ac,int(nid[0]))
    br=bridges(nid,ac)
    ctg=[nm for nm,_,_,_ in ac if nm not in br and nm in bidx]
    assert ctg
    L=lodf(Pmat,bidx,ac,ctg,nidx); cidx={k:j for j,k in enumerate(ctg)}
    fl=branch_flows(x,b['n1_flows'],T); lims={l[3]:l[2] for l in b['lines']}
    checked=0
    for mname in fl:
        if mname not in bidx: continue
        for k in ctg:
            if mname==k: continue
            g=fl[mname]+L[bidx[mname],cidx[k]]*fl[k]
            assert np.max(np.abs(g))<=lims[mname]+1e-3
            checked+=1
    assert checked>0
    assert len(r['flows'])>0

def test_corrective_mode_raises():
    with pytest.raises(ValueError,match='open-pcm-expand supports n1 mode preventive'):
        P.expand_year(_case({'mode':'corrective'}),2027,log=lambda s: None)
