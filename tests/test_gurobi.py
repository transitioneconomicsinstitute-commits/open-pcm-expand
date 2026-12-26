"""Gurobi parity and analytic tests. Skipped unless RUN_GUROBI_TESTS=1 (run on licensed paper servers only)."""
import os, numpy as np, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand import engine as E

if os.environ.get('RUN_GUROBI_TESTS')!='1':
    pytest.skip('set RUN_GUROBI_TESTS=1 to run Gurobi tests',allow_module_level=True)
gp=pytest.importorskip('gurobipy')
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')
Q=lambda s:None

def _row_dual_model(solver):
    lp=E.LP(solver=solver)
    x=lp.var(6,np.array([3.,1.,-3.,2.,2.,-2.]))
    r=lp.rows((),2,2); lp.a(r,x[0]); lp.a(r,x[1])                      # equality
    r=lp.rows((),1,np.inf); lp.a(r,x[3])                               # lower-only
    r=lp.rows((),-np.inf,2); lp.a(r,x[2])                              # upper-only
    r=lp.rows((),1,3); lp.a(r,x[4])                                    # ranged, lower active
    r=lp.rows((),1,3); lp.a(r,x[5])                                    # ranged, upper active
    return lp.solve()

def test_row_duals_ranged_rows_and_negative_costs_match_highs():
    exp_x=[0.,2.,2.,1.,1.,3.]; exp_dual=[1.,2.,-3.,2.,-2.]
    for solver in ('highs','gurobi'):
        st,x,dual=_row_dual_model(solver)
        assert st=='Optimal'
        np.testing.assert_allclose(x,exp_x,atol=1e-6,err_msg=solver)
        np.testing.assert_allclose(dual,exp_dual,atol=1e-6,err_msg=solver)

def test_mixed_integer_fixes_binaries_and_returns_conditional_duals():
    lp=E.LP(solver='gurobi')
    b0=lp.ivar((),6.0); b1=lp.ivar((),4.0)   # binary candidates
    z=lp.ivar((),-1.0,0,2)                   # general integer candidate
    g=lp.var((),2.0)                         # continuous dispatch
    r_dem=lp.rows((),2,2); lp.a(r_dem,g)
    r_cap=lp.rows((),-np.inf,0); lp.a(r_cap,g); lp.a(r_cap,b0,-3); lp.a(r_cap,b1,-3)
    st,x,dual=lp.solve(mip_gap=1e-8)
    assert st=='Optimal'
    np.testing.assert_allclose(x,[0.,1.,2.,2.],atol=1e-6)   # cheaper b1 built, z at its integer bound
    # duals are for the continuous dispatch LP with integer builds fixed (conditional on those builds)
    np.testing.assert_allclose(dual,[2.,0.],atol=1e-5)
    assert lp.report['mip_status']=='OPTIMAL'
    assert lp.report['mip_gap']<=1e-7

def test_infeasible_lp_and_mip_are_not_feasible():
    lp=E.LP(solver='gurobi'); x=lp.var(1)
    r=lp.rows((),1,np.inf); lp.a(r,x)
    r=lp.rows((),-np.inf,0); lp.a(r,x)
    st,xv,_=lp.solve()
    assert st=='Infeasible' and st not in ('Optimal','Feasible') and len(xv)==1

    lp=E.LP(solver='gurobi'); b=lp.ivar((),1.0)
    r=lp.rows((),1,1); lp.a(r,b,2)   # 2*b == 1 has no binary solution
    st,xv,_=lp.solve()
    assert st=='Infeasible' and st!='Feasible'
    assert lp.report['mip_status']=='INFEASIBLE'

def _solve_case(case,blocks,monkeypatch,solver,**kw):
    monkeypatch.setenv('OPEN_PCM_SOLVER',solver)
    return E.solve(E.build(case,blocks,**kw))

def test_parity_tiny_ac_and_storage_objective_against_highs(monkeypatch):
    case=P.Case(CASE); H,seg,wd=P.rep_days()
    blocks=[dict(year=2028,hours=H,w=wd,seg=seg)]
    inv=dict(invest=dict(years=[2028]))
    mh=_solve_case(case,blocks,monkeypatch,'highs',**inv)
    mg=_solve_case(case,blocks,monkeypatch,'gurobi',**inv)
    assert mh['status']==mg['status']=='Optimal'
    assert abs(mh['obj']-mg['obj'])<=1e-4*max(1.,abs(mh['obj']))
    # the synthetic case has AC branches and BESS build candidates
    assert any(l[7]=='ac' for l in mh['blocks'][0]['lines'])
    assert any(k['type']=='bess' for k in mh['K'])

def _hvdc_case(root):
    p=root; p.mkdir()
    pd.DataFrame([dict(node=1,name='A',peak_MW=0),dict(node=2,name='B',peak_MW=100)]).to_csv(p/'nodes.csv',index=False)
    pd.DataFrame([dict(name='cheap',node=1,type='thermal',mw=500,heat_rate=0,fuel_usd_mmbtu=0,vom=1),
                  dict(name='local',node=2,type='thermal',mw=500,heat_rate=0,fuel_usd_mmbtu=0,vom=50)]).to_csv(p/'generators.csv',index=False)
    pd.DataFrame([dict(name='b',**{'from':1,'to':2},MVA=200,x_pu=0.1,loss_pct=2.0,link_type='dc')]).to_csv(p/'branches.csv',index=False)
    pd.DataFrame(dict(hour=np.arange(8760),load=np.ones(8760))).to_csv(p/'profiles.csv',index=False)
    (p/'case.json').write_text('{"base_year":2026,"discount_rate":0.08,"voll_usd_mwh":1000,"line_loss_frac":0}',encoding='utf-8')
    return P.Case(str(p))

def test_parity_tiny_hvdc_objective_and_flow_against_highs(tmp_path,monkeypatch):
    case=_hvdc_case(tmp_path/'hvdc'); H=np.arange(24)
    blocks=[dict(year=2028,hours=H,w=np.ones(len(H)),seg=[(0,len(H))])]
    mh=_solve_case(case,blocks,monkeypatch,'highs')
    mg=_solve_case(case,blocks,monkeypatch,'gurobi')
    assert mh['status']==mg['status']=='Optimal'
    assert abs(mh['obj']-mg['obj'])<=1e-4*max(1.,abs(mh['obj']))
    fh=E.extract(mh,24,0)['flows'].iloc[0]; fg=E.extract(mg,24,0)['flows'].iloc[0]
    assert fh.link_type==fg.link_type=='dc'
    assert fg.fwd_MWh==pytest.approx(fh.fwd_MWh,rel=1e-4,abs=1e-3)
    assert fg.fwd_MWh==pytest.approx(100/0.98*24,rel=1e-4)
