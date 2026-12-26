"""Focused tests for explicit HVDC branch semantics: `link_type` = ac (default) or dc/hvdc."""
import numpy as np, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand import engine as E
Q=lambda s:None


def _case(root, branches, cand_lines=None):
    """Minimal 2-node case: cheap generation at node 1, 100 MW load at node 2, optional local peaker."""
    p=root; p.mkdir()
    pd.DataFrame([dict(node=1,name='A',peak_MW=0),dict(node=2,name='B',peak_MW=100)]).to_csv(p/'nodes.csv',index=False)
    pd.DataFrame([dict(name='cheap',node=1,type='thermal',mw=500,heat_rate=0,fuel_usd_mmbtu=0,vom=1),
                  dict(name='local',node=2,type='thermal',mw=500,heat_rate=0,fuel_usd_mmbtu=0,vom=50)]).to_csv(p/'generators.csv',index=False)
    branches.to_csv(p/'branches.csv',index=False)
    if cand_lines is not None: cand_lines.to_csv(p/'candidates_lines.csv',index=False)
    pd.DataFrame(dict(hour=np.arange(8760),load=np.ones(8760))).to_csv(p/'profiles.csv',index=False)
    (p/'case.json').write_text('{"base_year":2026,"discount_rate":0.08,"voll_usd_mwh":1000,"line_loss_frac":0}',encoding='utf-8')
    return P.Case(str(p))


def _branch(**kw):
    d=dict(name='b',**{'from':1,'to':2},MVA=200,x_pu=0.1,loss_pct=0.0,link_type='ac'); d.update(kw); return pd.DataFrame([d])


def _solve(case,fixed=None,H=np.arange(24)):
    return E.solve(E.build(case,[dict(year=2028,hours=H,w=np.ones(len(H)),seg=[(0,len(H))])],fixed_builds=fixed))


def _mwh(r,name):
    return float(r['gen'].set_index('name').loc[name,'MWh'])


def _angle_rows(m):
    """(rows coupling two angle columns, rows pinning one angle, angle columns) in the LP."""
    lp=m['lp']; I=np.concatenate(lp.I); J=np.concatenate(lp.J); lb=np.concatenate(lp.lb)
    th=np.where(np.isneginf(lb))[0]  # only voltage angles are free in both directions
    cnt=np.bincount(I[np.isin(J,th)],minlength=lp.m)
    return int((cnt>=2).sum()),int((cnt==1).sum()),len(th)


def test_ac_branch_keeps_angle_equation(tmp_path):
    c=_case(tmp_path/'ac',_branch())
    m=_solve(c); assert m['status']=='Optimal'
    l=m['blocks'][0]['lines'][0]
    assert l[7]=='ac' and l[6]==pytest.approx(0.1) and l[2]==200
    r=E.extract(m,24,0)
    assert r['flows'].iloc[0].link_type=='ac'
    assert r['flows'].iloc[0].fwd_MWh==pytest.approx(2400)  # 100 MW over 24 h, no loss
    assert r['flows'].iloc[0].rev_MWh==pytest.approx(0,abs=1e-4)


def test_link_type_defaults_to_ac(tmp_path):
    b=_branch().drop(columns=['link_type'])
    c=_case(tmp_path/'absent',b)
    m=_solve(c); assert m['status']=='Optimal'
    assert m['blocks'][0]['lines'][0][7]=='ac' and m['blocks'][0]['lines'][0][6]==pytest.approx(0.1)
    assert E.extract(m,24,0)['flows'].iloc[0].link_type=='ac'
    b2=_branch(link_type='')
    c2=_case(tmp_path/'blank',b2)
    m2=_solve(c2); assert m2['status']=='Optimal' and m2['blocks'][0]['lines'][0][7]=='ac'


def test_invalid_link_type_is_rejected(tmp_path):
    c=_case(tmp_path/'bad',_branch(link_type='wireless'))
    with pytest.raises(ValueError,match='unsupported link_type'):
        E.build(c,[dict(year=2028,hours=np.arange(24),w=np.ones(24),seg=[(0,24)])])
    cand=pd.DataFrame([dict(name='new',**{'from':1,'to':2},max_mw=300,x_pu=np.nan,capex_usd_mw=100000,life=40,link_type='wireless')])
    bad=_case(tmp_path/'badcand',pd.DataFrame(columns=['name','from','to','MVA','x_pu']),cand)
    with pytest.raises(ValueError,match='unsupported link_type'):
        E.candidates(bad)


def test_hvdc_does_not_join_ac_islands_or_add_angle_rows(tmp_path):
    H=np.arange(24)
    ac=_solve(_case(tmp_path/'ac',_branch()),H=H)
    dc=_solve(_case(tmp_path/'dc',_branch(link_type='dc')),H=H)
    # AC: one angle equation per hour coupling the two nodes, and one reference row for the single AC island.
    # DC: no angle equation, and the two nodes become two separate AC islands (one reference row per island).
    acrows=_angle_rows(ac); dcrows=_angle_rows(dc)
    assert acrows[0]==len(H) and dcrows[0]==0
    assert acrows[1]==len(H) and dcrows[1]==2*len(H)
    assert acrows[2]==dcrows[2]==2*len(H)  # both nodes keep an angle variable
    l=dc['blocks'][0]['lines'][0]
    assert l[7]=='dc' and np.isnan(l[6])


def test_existing_hvdc_is_lossy(tmp_path):
    c=_case(tmp_path/'dc',_branch(link_type='dc',MVA=200,loss_pct=2.0))
    m=_solve(c); assert m['status']=='Optimal'
    r=E.extract(m,24,0); f=r['flows'].iloc[0]
    assert f.link_type=='dc' and np.isnan(f.x_pu)
    assert f.fwd_MWh==pytest.approx(100/0.98*24)  # 100 MW delivered; the link carries its loss on top
    assert f.rev_MWh==pytest.approx(0,abs=1e-4)
    assert _mwh(r,'cheap')==pytest.approx(100/0.98*24)
    assert _mwh(r,'local')==pytest.approx(0,abs=1e-4)


def test_hvdc_capacity_caps_the_flow(tmp_path):
    c=_case(tmp_path/'dc',_branch(link_type='dc',MVA=40,loss_pct=0.0))
    m=_solve(c); r=E.extract(m,24,0)
    assert r['flows'].iloc[0].fwd_MWh==pytest.approx(40*24)
    assert _mwh(r,'local')==pytest.approx(60*24)  # the rest comes from the local peaker


def test_hvdc_flows_in_both_directions(tmp_path):
    c=_case(tmp_path/'dc',_branch(link_type='dc',loss_pct=0.0))
    # Load at node 1, cheap plant at node 2: the same link carries flow in the reverse direction.
    c.nodes.loc[c.nodes.node==1,'peak_MW']=100; c.nodes.loc[c.nodes.node==2,'peak_MW']=0
    c.generators.loc[c.generators.name=='cheap','node']=2
    m=_solve(c); r=E.extract(m,24,0); f=r['flows'].iloc[0]
    assert f.rev_MWh==pytest.approx(2400) and f.fwd_MWh==pytest.approx(0,abs=1e-4)
    assert _mwh(r,'cheap')==pytest.approx(2400)


def test_built_candidate_hvdc_stays_controllable(tmp_path):
    cand=lambda lt,x: pd.DataFrame([dict(name='new',**{'from':1,'to':2},max_mw=300,x_pu=x,capex_usd_mw=100000,life=40,link_type=lt)])
    dc_case=_case(tmp_path/'dc',pd.DataFrame(columns=['name','from','to','MVA','x_pu']),cand('dc',np.nan))
    ac_case=_case(tmp_path/'ac',pd.DataFrame(columns=['name','from','to','MVA','x_pu']),cand('ac',0.1))
    k=[k for k in E.candidates(dc_case) if k['kind']=='line'][0]
    assert k['link_type']=='dc' and np.isnan(k['x'])
    H=np.arange(24); dc=_solve(dc_case,{'new':40},H=H); ac=_solve(ac_case,{'new':40},H=H)
    assert dc['status']=='Optimal'
    dcrows=_angle_rows(dc); acrows=_angle_rows(ac)
    assert acrows[0]==len(H) and dcrows[0]==0
    assert acrows[1]==len(H) and dcrows[1]==2*len(H)  # built DC does not merge AC islands
    l=dc['blocks'][0]['lines'][0]
    assert l[2]==40 and l[7]=='dc' and np.isnan(l[6])
    r=E.extract(dc,24,0); f=r['flows'].iloc[0]
    assert f.link_type=='dc' and f.fwd_MWh==pytest.approx(40*24)
    assert _mwh(r,'local')==pytest.approx(60*24)


def test_pcm_aggregation_retains_dc_nan_reactance(tmp_path):
    c=_case(tmp_path/'pcm',_branch(link_type='dc'))
    r=P.pcm(c,2028,chunk=24,overlap=0,span=(0,48),uc=False,log=lambda s:None)
    f=r['flows']
    assert len(f)==1
    assert f.iloc[0].link_type=='dc' and np.isnan(f.iloc[0].x_pu)
    assert f.iloc[0].fwd_MWh==pytest.approx(100*48)
