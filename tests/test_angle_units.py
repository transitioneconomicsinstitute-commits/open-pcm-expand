import numpy as np
import pytest
from test_hvdc import _case,_branch,_solve

def test_exact_angle_unit_change_preserves_objective_flows_and_nodal_duals(tmp_path,monkeypatch):
 case=_case(tmp_path/'case',_branch(MVA=40,x_pu=1e-5))
 monkeypatch.setenv('OPEN_PCM_ANGLE_SCALE','1')
 original=_solve(case,H=np.arange(4))
 monkeypatch.setenv('OPEN_PCM_ANGLE_SCALE','1000')
 scaled=_solve(case,H=np.arange(4))
 assert original['status']==scaled['status']=='Optimal'
 assert scaled['angle_scale']==1000
 assert scaled['obj']==pytest.approx(original['obj'],rel=1e-8)
 for m in (original,scaled):
  b=m['blocks'][0];line=b['lines'][0]
  np.testing.assert_allclose(m['x'][line[4]],40,atol=1e-6)
 np.testing.assert_allclose(original['dual'][original['blocks'][0]['bal']],scaled['dual'][scaled['blocks'][0]['bal']],atol=1e-6)

@pytest.mark.parametrize('bad',['0','-1','nan','inf'])
def test_angle_scale_must_be_finite_positive(tmp_path,monkeypatch,bad):
 from open_pcm_expand import engine as E
 case=_case(tmp_path/'case',_branch())
 monkeypatch.setenv('OPEN_PCM_ANGLE_SCALE',bad)
 with pytest.raises(ValueError,match='OPEN_PCM_ANGLE_SCALE'):
  E.build(case,[dict(year=2028,hours=np.arange(1),w=np.ones(1),seg=[(0,1)])])
