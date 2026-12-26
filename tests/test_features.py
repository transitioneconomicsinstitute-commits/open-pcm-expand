import os, numpy as np, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand import engine as E
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')
Q=lambda s:None

@pytest.fixture(scope='module')
def case(): return P.Case(CASE)

def test_threads_default_all_cores(monkeypatch):
    monkeypatch.delenv('OPEN_PCM_THREADS',raising=False)
    n=len(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else os.cpu_count()
    assert P.default_threads()==n and E.LP().threads==n
    monkeypatch.setenv('OPEN_PCM_THREADS','2'); assert E.LP().threads==2

def test_bess_candidates_cyclic_soc(case):
    H,seg,wd=P.rep_days()
    m=E.solve(E.build(case,[dict(year=2030,hours=H,w=wd,seg=seg)],invest=dict(years=[2030])))
    assert m['status']=='Optimal'
    b=m['blocks'][0]; x=m['x']
    bes=[(u,g) for u,g in b['units'] if u['type']=='bess']; assert bes
    for u,g in bes:
        soc=x[u['_soc']]; ch=x[u['_ch']]; dis=x[g]; eta=np.sqrt(0.85)
        cap=sum(x[v] for v in u['inv'])
        assert soc.max()<=4*cap+1e-4
        for s0,s1 in seg:  # cyclic: energy in*eta == energy out/eta over each rep day
            assert abs(ch[s0:s1].sum()*eta-dis[s0:s1].sum()/eta)<1e-3*max(1,cap)

def test_bess_reserve_headroom(case):
    H,seg,wd=P.rep_days()
    m=E.solve(E.build(case,[dict(year=2030,hours=H,w=wd,seg=seg)],fixed_builds={'new_bess_4':100}))
    b=m['blocks'][0]; u=[u for u,g in b['units'] if u['name']=='new_bess_4'][0]
    assert m['x'][u['_soc']].max()<=400+1e-4

def test_foresight_multiyear(case):
    b=P.expand(case,[2028,2030],log=Q)
    assert set(b.year)=={2028,2030} and b.MW.min()>=-1e-6 and b.MW.sum()>1
    assert 'bess' in set(b.type)

def test_rolling_checkpoints_and_carry(case,tmp_path):
    b=P.expand_rolling(case,P.rolling_years(2028,2030),log=Q,ckpt=str(tmp_path))
    assert (tmp_path/'builds_2028.csv').exists() and (tmp_path/'builds_2030.csv').exists()
    b2=P.expand_rolling(case,[2028,2030],log=Q,ckpt=str(tmp_path))  # resumes from files
    pd.testing.assert_frame_equal(b.reset_index(drop=True)[b2.columns],b2.reset_index(drop=True))
    # second step never re-buys capacity beyond max_mw
    tot=b.groupby('name').MW.sum(); mx=dict(zip(case.cand_gen.name,case.cand_gen.max_mw))
    assert all(tot[n]<=mx[n]+1e-3 for n in mx if n in tot)

def test_scenarios_weighted(case):
    assert abs(sum(p for *_,p in case.scenarios['stochastic'])-1)<1e-9
    b=P.expand_year(case,2028,basis='stochastic',log=Q); assert b.MW.sum()>1

def test_built_line_becomes_dc_with_scaled_susceptance(case):
    H=np.arange(0,48)
    m=E.solve(E.build(case,[dict(year=2028,hours=H,w=np.ones(48),seg=[(0,48)],state={})],fixed_builds={'new_L24':150}))
    l=[l for l in m['blocks'][0]['lines'] if l[3]=='new_L24'][0]
    assert l[2]==150 and abs(l[6]-0.12*300/150)<1e-12  # half built -> double reactance
    assert m['blocks'][0]['cl']==[]

def test_pcm_carries_state(case):
    builds={'new_bess_4':100,'new_solar_4':300}
    r=P.pcm(case,2028,builds,chunk=24,overlap=6,span=(0,72),log=Q)
    assert len(r['price'])==72 and r['use'].unserved_MWh.sum()>=0
    s=r['storage']; s=s[s.unit.str.startswith('new_bess_4')].sort_values('hour')
    # SOC continuity across chunk boundary 23->24
    eta=np.sqrt(0.85); h24=s[s.hour==24].iloc[0]; h23=s[s.hour==23].iloc[0]
    assert abs(h24.soc_MWh-(h23.soc_MWh+eta*h24.charge_MW-h24.discharge_MW/eta))<1e-3
    assert 'new_bess_4|4' in r['state']['soc']

def test_foresight_respects_cumulative_max(case):
    b=P.expand(case,[2028,2030],log=Q); tot=b.groupby('name').MW.sum()
    mx={**dict(zip(case.cand_gen.name,case.cand_gen.max_mw)),**dict(zip(case.cand_lines.name,case.cand_lines.max_mw))}
    assert all(tot[n]<=mx[n]+1e-3 for n in tot.index)
