import os
import numpy as np
import pytest
from open_pcm_expand import gurobi_backend as B

def test_solver_options_are_opt_in_and_validate_ranges(monkeypatch):
 for k in ('CROSSOVER','NUMERIC_FOCUS','SCALE_FLAG','BAR_HOMOGENEOUS'):
  monkeypatch.delenv('OPEN_PCM_GUROBI_'+k,raising=False)
 assert B._options()=={'Crossover':1}
 monkeypatch.setenv('OPEN_PCM_GUROBI_CROSSOVER','2')
 assert B._options()['Crossover']==2
 for bad in ('5','-2','1.5','invalid'):
  monkeypatch.setenv('OPEN_PCM_GUROBI_CROSSOVER',bad)
  with pytest.raises(ValueError):B._options()

def test_quality_gate_rejects_solver_claiming_optimal_with_invalid_duals(monkeypatch):
 class Model:
  def getAttr(self,name):return 20. if name=='DualVio' else 0.
 monkeypatch.setenv('OPEN_PCM_GUROBI_QUALITY_TOL','0.00001')
 with pytest.raises(RuntimeError,match='quality gate'):B._quality(Model())

def test_basis_fingerprint_accepts_cost_rhs_changes_but_not_changed_matrix(monkeypatch,tmp_path):
 import scipy.sparse as sp
 monkeypatch.setenv('OPEN_PCM_GUROBI_BASIS_DIR',str(tmp_path))
 a=sp.csr_matrix([[1.,1.]])
 kw=(np.array([0.,0.]),np.array([5.,5.]),np.array([2.]),np.array([2.]))
 p=B._basis_path(a,*kw)
 assert B._basis_path(a,kw[0],kw[1],np.array([3.]),np.array([3.]))==p
 assert B._basis_path(sp.csr_matrix([[2.,1.]]),*kw)!=p

@pytest.mark.skipif(os.environ.get('RUN_GUROBI_TESTS')!='1',reason='licensed solver required')
def test_rolling_lp_reuses_basis_with_changed_rhs(monkeypatch,tmp_path):
 from open_pcm_expand.engine import LP
 pytest.importorskip('gurobipy')
 monkeypatch.setenv('OPEN_PCM_GUROBI_BASIS_DIR',str(tmp_path))
 monkeypatch.setenv('OPEN_PCM_GUROBI_QUALITY_TOL','0.00001')
 def solve(demand):
  lp=LP(threads=1,solver='gurobi');x=lp.var(2,np.array([1.,3.]),0,5)
  r=lp.rows((),demand,demand);lp.a(r,x[0]);lp.a(r,x[1])
  st,v,d=lp.solve();return lp,st,v,d
 first,st,x,dual=solve(2.)
 assert st=='Optimal' and first.report['basis_saved'] and not first.report['basis_loaded']
 second,st,x,dual=solve(3.)
 assert st=='Optimal' and second.report['basis_loaded']
 np.testing.assert_allclose(x,[3.,0.],atol=1e-6)
 np.testing.assert_allclose(dual,[1.],atol=1e-6)
 assert second.report['quality']['ConstrVio']<=1e-5
