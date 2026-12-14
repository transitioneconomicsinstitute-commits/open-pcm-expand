"""Solver selection and solve-parameter validation (no Gurobi call)."""
import numpy as np, pytest
from open_pcm_expand import engine as E

def test_solver_selection_and_validation(monkeypatch):
    monkeypatch.delenv('OPEN_PCM_SOLVER',raising=False)
    assert E.LP().solver=='highs'
    assert E.LP(solver='HiGHS').solver=='highs'
    assert E.LP(solver='gurobi').solver=='gurobi'
    monkeypatch.setenv('OPEN_PCM_SOLVER','gurobi')
    assert E.LP().solver=='gurobi'
    assert E.LP(solver='highs').solver=='highs'
    monkeypatch.setenv('OPEN_PCM_SOLVER','cplex')
    with pytest.raises(ValueError,match='unsupported solver'): E.LP()
    with pytest.raises(ValueError,match='unsupported solver'): E.LP(solver='bogus')

def test_solve_parameter_validation():
    lp=E.LP(solver='highs'); lp.var(1)
    for g in (-1e-4,float('nan'),float('inf'),'x',None):
        with pytest.raises(ValueError,match='mip_gap'): lp.solve(mip_gap=g)
    for t in (-1,float('nan'),float('inf'),'x'):
        with pytest.raises(ValueError,match='time_limit'): lp.solve(time_limit=t)
