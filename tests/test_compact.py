import numpy as np
import pytest
from test_hvdc import _case,_branch
from open_pcm_expand import engine as E

@pytest.mark.parametrize('reserve',[0.,.1])
@pytest.mark.parametrize('mf,start',[(0.,0.),(.2,0.),(0.,10.),(.2,10.)])
def test_compact_uc_preserves_dispatch_reserves_objective_and_prices(tmp_path,monkeypatch,reserve,mf,start):
 c=_case(tmp_path/'case',_branch(MVA=40))
 c.generators['min_frac']=mf;c.generators['start_usd_mw']=start
 c.cfg['reserve_up_frac_load']=reserve;c.cfg['reserve_down_frac_load']=reserve
 H=np.arange(4);B=dict(year=2028,hours=H,w=np.ones(4),seg=[(0,4)],state={})
 def solve(enabled,state=None):
  monkeypatch.setenv('OPEN_PCM_COMPACT_DISPATCH',str(enabled))
  b=dict(B);b['state']=state or {}
  return E.solve(E.build(c,[b],uc=True,threads=1))
 a=solve(0);b=solve(1)
 assert a['status']==b['status']=='Optimal'
 assert a['obj']==pytest.approx(b['obj'],rel=1e-7,abs=1e-6)
 np.testing.assert_allclose(a['dual'][a['blocks'][0]['bal']],b['dual'][b['blocks'][0]['bal']],atol=1e-6)
 assert b['lp'].m<a['lp'].m
 assert b['compact_stats']['trivial_uc_units_removed']==(2 if mf==start==0 else 0)
 if mf==start==0:assert b['lp'].n<a['lp'].n
 # A complete feasible commitment witness is carried for eliminated zero-cost units.
 carry=E.carry_state(b,4)
 assert set(carry['on'])=={'cheap|1','local|2'}
 second=solve(1,carry);assert second['status']=='Optimal'

def test_fixed_storage_bounds_preserve_soc_and_charge_dispatch(tmp_path,monkeypatch):
 import pandas as pd
 c=_case(tmp_path/'case',_branch(MVA=40))
 c.generators=pd.concat([c.generators,pd.DataFrame([dict(name='battery',node=2,type='bess',mw=30,energy_hours=4,rte=.9,vom=.01)])],ignore_index=True)
 c.profiles.loc[:3,'load']=[.1,.1,1.,1.]
 def solve(flag):
  monkeypatch.setenv('OPEN_PCM_COMPACT_DISPATCH',str(flag))
  return E.solve(E.build(c,[dict(year=2028,hours=np.arange(4),w=np.ones(4),seg=[(0,4)],state={})],uc=True,threads=1))
 a=solve(0);b=solve(1)
 assert a['status']==b['status']=='Optimal'
 assert a['obj']==pytest.approx(b['obj'],rel=1e-7)
 np.testing.assert_allclose(a['dual'][a['blocks'][0]['bal']],b['dual'][b['blocks'][0]['bal']],atol=1e-6)
 assert E.carry_state(a,4)['soc']==pytest.approx(E.carry_state(b,4)['soc'],abs=1e-5)
 assert b['compact_stats']['bound_rows_removed']>0

def test_candidate_capacity_rows_not_replaced_by_fixed_bounds(tmp_path,monkeypatch):
 import pandas as pd
 c=_case(tmp_path/'case',_branch(MVA=40))
 c.cand_gen=pd.DataFrame([dict(name='new',node=2,type='thermal',max_mw=50,capex_usd_kw=1,life=20,heat_rate=0,vom=2,min_frac=0,start_usd_mw=0)])
 def solve(flag):
  monkeypatch.setenv('OPEN_PCM_COMPACT_DISPATCH',str(flag))
  return E.solve(E.build(c,[dict(year=2028,hours=np.arange(4),w=np.ones(4),seg=[(0,4)],state={})],invest=dict(years=[2028]),uc=True,threads=1))
 a=solve(0);b=solve(1)
 assert a['status']==b['status']=='Optimal'
 assert a['obj']==pytest.approx(b['obj'],rel=1e-7)
 assert b['x'][b['NV'][('new',2028)]]==pytest.approx(a['x'][a['NV'][('new',2028)]],abs=1e-6)
