"""Tests for the hydro, cascade, transmission and two-stage additions, on the SYNTHETIC cascade examples."""
import os, shutil, numpy as np, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand import engine as E
from open_pcm_expand.expand import _budget
EX=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples')
ZON=os.path.join(EX,'cascade_zonal'); NOD=os.path.join(EX,'cascade_nodal')
Q=lambda s:None

@pytest.fixture(scope='module')
def zonal(): return P.Case(ZON)

@pytest.fixture(scope='module')
def stage1(zonal): return P.expand(zonal,[2032,2037],log=Q,return_model=True)

def _cum(b,name,y): return b[(b.name==name)&(b.year<=y)].MW.sum()

def test_candidate_fields(zonal):
    K={k['name']:k for k in E.candidates(zonal)}
    assert K['hydro_mid_s']['binary'] and K['hydro_mid_s']['site']=='mid'
    assert K['hydro_top']['fom']==pytest.approx(45e3) and K['solar_city']['rate']==40
    assert not K['solar_city']['binary']

def test_binary_hydro_and_site_exclusivity(stage1):
    b,_=stage1; mx={'hydro_mid_s':70,'hydro_mid_l':110,'hydro_top':60}
    for n,m in mx.items():
        for mw in b[b.name==n].MW: assert min(abs(mw),abs(mw-m))<1e-3   # whole project or nothing
    assert (_cum(b,'hydro_mid_s',2037)>0)+(_cum(b,'hydro_mid_l',2037)>0)<=1

def test_first_year_respected(stage1):
    b,_=stage1
    assert not ((b.name=='hydro_top')&(b.year<2036)).any()

def test_retirement_drops_unit(stage1):
    _,m=stage1
    by={blk['B']['year']:{u['name'] for u,_ in blk['units']} for blk in m['blocks']}
    assert 'hfo_city' in by[2032] and 'hfo_city' not in by[2037]

def test_build_rate_limit(zonal):
    b=P.expand(zonal,[2028],log=Q)
    assert _cum(b,'solar_city',2028)<=40*2+1e-3          # 40 MW/yr over 2027-2028

def test_dated_fixed_builds_and_exclude(zonal):
    fb,names=E.fixed_lookup({'hydro_mid_s':[(2032,70.0)]})
    assert fb('hydro_mid_s',2031)==0 and fb('hydro_mid_s',2032)==70 and fb('hydro_mid_s',2040)==70
    b=P.expand(zonal,[2032,2037],log=Q,fixed_builds={'hydro_mid_s':[(2032,70.0)]},exclude=('hydro',))
    assert not (b.type=='hydro').any()
    assert P.dated_builds(pd.DataFrame([dict(basis='d',year=2032,name='h',kind='gen',type='hydro',MW=70.)]),types=('hydro',))=={'h':[(2032,70.)]}

def test_tail_raises_late_build_value(zonal):
    # with a tail the last year's builds see more years of output, so the objective cannot fall
    _,m0=P.expand(zonal,[2032,2037],log=Q,return_model=True)
    _,m1=P.expand(zonal,[2032,2037],log=Q,tail=10,return_model=True)
    assert E.ok(m0) and E.ok(m1) and m1['obj']>=m0['obj']-1e-6

def test_reservoir_shifts_water_to_dry_months(zonal):
    base={'hydro_mid_s':70.0}
    p0=P.hydro_plan(zonal,2037,base); p1=P.hydro_plan(zonal,2037,{**base,'hydro_top':60.0})
    mid0=p0[p0.unit.str.startswith('hydro_mid_s')].MWh.values; mid1=p1[p1.unit.str.startswith('hydro_mid_s')].MWh.values
    assert mid1.min()>mid0.min()+1                       # upstream storage released in the dry season
    assert mid1.sum()>=0.95*mid0.sum()                   # cascade passes top's releases downstream

def test_water_balance_bounds_energy(zonal):
    s=P.hydro_plan(zonal,2037,{'hydro_mid_s':70.0})
    low=s[s.unit.str.startswith('hydro_low')]
    inf=zonal.inflows; col=[c for c in inf.columns if c!='month']
    assert low.MWh.sum()>0 and (low.MWh<=70*24*31+1e-3).all()

def test_import_annual_cap(zonal):
    _,m=P.expand(zonal,[2032],log=Q,return_model=True); x=m['x']
    for blk in m['blocks']:
        for u,g in blk['imports']:
            if u['type']=='import': assert float((x[g]*blk['wph']).sum())<=150e3*blk['wph'].sum()/8760+1e-3

def test_budget_rations_month():
    H=np.arange(0,168)
    d=_budget({'h|2':{1:744.0}},H)
    assert d['h|2'][1]==pytest.approx(744*168/744)

def test_pcm_respects_hydro_plan(zonal):
    bl={'hydro_mid_s':70.0}; plan=P.hydro_plan(zonal,2037,bl)
    r=P.pcm(zonal,2037,bl,span=(0,336),log=Q,plan=plan)
    left=r['state']['hydro_left']; jan=plan[plan.month==1].set_index('unit').MWh
    for k,v in left.items(): assert 0<=v[1]<=jan[k]+1e-6

def test_stress_days():
    r=dict(unserved_hourly=pd.DataFrame(dict(hour=[5,30,50],unserved_MW=[0.5,3,4])),
           congestion=pd.DataFrame(dict(hour=[100]*1+list(range(200,210)),name='L')))
    assert P.stress_days(r)==[1,2]
    assert P.stress_days(r,congestion_hours=5)==[1,2,8]

@pytest.mark.slow
def test_two_stage_smoke(tmp_path):
    c1=P.Case(ZON); c2=P.Case(NOD)
    r=P.two_stage(c1,c2,[2032,2037],[2032,2037],pcm_years=[2037],max_iter=0,log=Q,out=str(tmp_path))
    assert set(r['fixed_hydro'])<=set(['hydro_mid_s','hydro_mid_l','hydro_top'])
    assert not (r['stage2'].type=='hydro').any()
    assert (r['stage2'].kind=='line').any()                # transmission expansion in Stage 2
    assert r['cost2']['fixed_capital']>=0 and r['cost1']['total']>0
    for f in ['stage1_builds.csv','stage2_builds.csv','fixed_hydro.csv','pcm_summary.csv','stage_gap_MW.csv','stage_gap_cost.csv']:
        assert (tmp_path/f).exists()
