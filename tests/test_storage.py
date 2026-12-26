"""Existing storage support: generators.csv type bess/storage and storage.csv."""
import json, os, shutil
from pathlib import Path
import numpy as np, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand import engine as E

CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')
Q=lambda s:None

def _write_case(root, storage=None, gen_bess=None):
    root=Path(root); os.makedirs(root,exist_ok=True)
    h=np.arange(8760)
    load=np.ones(8760); load[:8]=[1.2,0.7,0.7,0.7,1.2,0.7,0.7,0.7]
    pd.DataFrame(dict(hour=h,load=load)).to_csv(f'{root}/profiles.csv',index=False)
    pd.DataFrame([dict(node=1,name='Bus',peak_MW=100)]).to_csv(f'{root}/nodes.csv',index=False)
    rows=[dict(name='thermal',node=1,type='thermal',mw=100,heat_rate=0,fuel_usd_mmbtu=0,vom=100,profile='')]
    if gen_bess is not None:
        row=dict(name='b',node=1,type='bess',mw=50,heat_rate=0,fuel_usd_mmbtu=0,vom=0,profile='')
        row.update(gen_bess); rows.append(row)
    pd.DataFrame(rows).to_csv(f'{root}/generators.csv',index=False)
    pd.DataFrame(columns=['name','from','to','MVA','x_pu']).to_csv(f'{root}/branches.csv',index=False)
    if storage is not None:
        pd.DataFrame(storage).to_csv(f'{root}/storage.csv',index=False)
    (root/'case.json').write_text(json.dumps(dict(base_year=2026,discount_rate=0.08,voll_usd_mwh=1000,line_loss_frac=0)),encoding='utf-8')
    return P.Case(str(root))

def _storage_row(**kw):
    d=dict(name='b',node=1,mw=50,mwh=100,efficiency=0.81,initial_mwh=60,vom=2.5); d.update(kw); return d

def _block(H,state=None,seg=None):
    return dict(year=2028,hours=np.asarray(H),w=np.ones(len(H)),seg=seg or [(0,len(H))],
                **({} if state is None else dict(state=state)))

def _bess(m,name='b',bi=0):
    b=m['blocks'][bi]
    u,g=[(u,g) for u,g in b['units'] if u['name']==name][0]
    return u,g

def test_storage_csv_chronological_balance_efficiency_initial_and_carry(tmp_path):
    c=_write_case(tmp_path/'csv',storage=[_storage_row()])
    H=np.arange(4)
    m=E.solve(E.build(c,[_block(H,state={})])); assert E.ok(m)
    u,g=_bess(m); x=m['x']; eta=0.81; eta_dis=1.0
    socv,chv,gv=u['_soc'],u['_ch'],g
    soc=x[socv]; ch=x[chv]; dis=x[gv]
    prev=60.0
    for t in range(4):
        assert soc[t]==pytest.approx(prev+eta*ch[t]-dis[t]/eta_dis,abs=1e-6)
        prev=soc[t]
        assert -1e-7<=soc[t]<=100+1e-7
    assert dis.sum()>1 and ch.max()+dis.max()<=50+1e-6
    # VOM is a cost on both charge and discharge (weighted by block w=1)
    cs=np.concatenate(m['lp'].c)
    assert np.allclose(cs[np.asarray(chv,dtype=int)],2.5) and np.allclose(cs[np.asarray(gv,dtype=int)],2.5)
    # Carried state overrides explicit initial_mwh and is not reset
    state=E.carry_state(m,4)
    H2=np.arange(4,8)
    m2=E.solve(E.build(c,[_block(H2,state=state)])); assert E.ok(m2)
    u2,g2=_bess(m2); x2=m2['x']; eta2=0.81
    assert x2[u2['_soc']][0]==pytest.approx(state['soc']['b|1']+eta2*x2[u2['_ch']][0]-x2[g2][0],abs=1e-6)
    assert abs(state['soc']['b|1']-60.0)>1e-6  # it actually discharged the explicit initial level

def test_representative_day_remains_cyclic_and_ignores_initial(tmp_path):
    c0=_write_case(tmp_path/'r0',storage=[_storage_row(initial_mwh=0)])
    c1=_write_case(tmp_path/'r1',storage=[_storage_row(initial_mwh=100)])
    H=np.arange(4)
    m0=E.solve(E.build(c0,[_block(H)])); m1=E.solve(E.build(c1,[_block(H)]))
    assert E.ok(m0) and E.ok(m1) and m0['obj']==pytest.approx(m1['obj'],abs=1e-5)
    u,g=_bess(m0); x=m0['x']; eta=0.81; eta_dis=1.0
    assert x[u['_ch']].sum()*eta==pytest.approx(x[g].sum(),abs=1e-5)
    assert x[g].sum()>1

def test_storage_csv_generator_parity(tmp_path):
    sc=_write_case(tmp_path/'csv',storage=[_storage_row(efficiency=1.0)])
    gen=dict(energy_hours=2.0,rte=1.0,initial_mwh=60,vom=2.5)
    gc=_write_case(tmp_path/'gen',gen_bess=gen)
    H=np.arange(4)
    ms=E.solve(E.build(sc,[_block(H,state={})])); mg=E.solve(E.build(gc,[_block(H,state={})]))
    assert E.ok(ms) and E.ok(mg) and ms['obj']==pytest.approx(mg['obj'],abs=1e-4)
    rs=E.extract(ms,4,0)['storage'].sort_values('hour').reset_index(drop=True)
    rg=E.extract(mg,4,0)['storage'].sort_values('hour').reset_index(drop=True)
    pd.testing.assert_frame_equal(rs,rg,atol=1e-5,rtol=1e-5)

def test_generator_bess_fields_rte_initial_vom_and_year_eligibility(tmp_path):
    c=_write_case(tmp_path/'gen',gen_bess=dict(energy_hours=4,rte=0.64,initial_mwh=120,vom=3))
    # retire the battery before 2030; cod after 2025
    g=pd.read_csv(tmp_path/'gen'/'generators.csv'); g.loc[g.type=='bess','retire']=2030
    g.to_csv(tmp_path/'gen'/'generators.csv',index=False); c=P.Case(str(tmp_path/'gen'))
    m=E.solve(E.build(c,[_block(np.arange(4),state={})])); assert E.ok(m)
    u,gg=_bess(m); x=m['x']; eta=0.8
    assert x[u['_soc']][0]==pytest.approx(120+eta*x[u['_ch']][0]-x[gg][0]/eta,abs=1e-6)
    cs=np.concatenate(m['lp'].c)
    assert np.allclose(cs[np.asarray(u['_ch'],dtype=int)],3) and np.allclose(cs[np.asarray(gg,dtype=int)],3)
    mret=E.solve(E.build(c,[dict(_block(np.arange(4)),year=2030)])); assert E.ok(mret)
    assert not any(uu['name']=='b' for uu,_ in mret['blocks'][0]['units'])

def test_duplicate_names_rejected_across_storage_generators_and_candidates(tmp_path):
    c=_write_case(tmp_path/'dup_st_g',storage=[_storage_row(name='thermal')],gen_bess=dict(energy_hours=4,rte=0.8))
    with pytest.raises(ValueError,match='duplicate asset name'):
        E.build(c,[_block(np.arange(4))])
    c=_write_case(tmp_path/'dup_st_c',storage=[_storage_row(name='new_solar_4')])
    # add a candidate named like the storage row
    shutil.copytree(CASE,tmp_path/'candbase')
    d=tmp_path/'candbase'; pd.DataFrame([dict(name='b',node=1,type='bess',capex_usd_kw=1000,life=15,max_mw=100,energy_hours=4,rte=0.8)]).to_csv(d/'candidates_gen.csv',index=False)
    c2=P.Case(str(d)); c2.storage=pd.DataFrame([_storage_row()])
    with pytest.raises(ValueError,match='duplicate asset name'):
        E.build(c2,[dict(year=2028,hours=np.arange(4),w=np.ones(4),seg=[(0,4)])],invest=dict(years=[2028]))

def test_malformed_storage_rejected(tmp_path):
    H=np.arange(4)
    def bad(rows,**kw):
        with pytest.raises(ValueError):
            c=_write_case(tmp_path/f'bad{len(list(tmp_path.iterdir()))}',storage=[_storage_row(**{**rows,**kw})])
            E.build(c,[_block(H)])
    for kw in [dict(mw=0),dict(mw=np.inf),dict(mwh=-1),dict(mwh=np.nan),dict(efficiency=0),
               dict(efficiency=1.2),dict(initial_mwh=-1),dict(initial_mwh=101),dict(node=99)]:
        bad({},**kw)
    with pytest.raises(ValueError,match='name'):
        c=_write_case(tmp_path/'badname',storage=[_storage_row(name='')]); E.build(c,[_block(H)])
    # unsupported non-default advanced fields are rejected explicitly, not ignored
    for kw in [dict(charge_mw=40),dict(discharge_mw=40),dict(charge_efficiency=0.9),
               dict(discharge_efficiency=0.9),dict(min_mwh=1),dict(standing_loss_per_h=0.01),
               dict(cycle_cost_usd_mwh=1),dict(availability_profile='x'),dict(terminal_mwh=10),
               dict(terminal_value_usd_mwh=1)]:
        bad({},**kw)
    # supported defaults (or explicit symmetric ratings) still solve
    c=_write_case(tmp_path/'okadv',storage=[_storage_row(charge_mw=50,discharge_mw=50,min_mwh=0,
                                                          standing_loss_per_h=0,cycle_cost_usd_mwh=0)])
    assert E.ok(E.solve(E.build(c,[_block(H,state={})])))

def test_malformed_generator_bess_rejected(tmp_path):
    H=np.arange(4)
    for kw in [dict(rte=0),dict(rte=1.2),dict(rte='bad'),dict(initial_mwh=-1),
               dict(initial_mwh=201),dict(efficiency=0.8)]:  # conflicting with rte=0.9 below
        base=dict(energy_hours=4,rte=0.9)
        if 'efficiency' not in kw: base.update(kw)
        else: base.update(kw)
        with pytest.raises(ValueError):
            c=_write_case(tmp_path/f'badgen{len(list(tmp_path.iterdir()))}',gen_bess=base)
            E.build(c,[_block(H,state={})])


@pytest.mark.parametrize('limit',[None,0.0,np.inf])
def test_legacy_candidate_zero_and_unlimited_build_limits(tmp_path,limit):
    c=_write_case(tmp_path/'limit')
    c.cand_gen=pd.DataFrame([dict(name='new',node=1,type='bess',capex_usd_kw=1000,life=15,max_mw=limit,energy_hours=4)])
    k=E.candidates(c)[0]
    assert k['mx']==(np.inf if limit is None else limit)

@pytest.mark.parametrize('state',[-1.0,101.0,np.nan,np.inf])
def test_invalid_carried_storage_energy_rejected(tmp_path,state):
    c=_write_case(tmp_path/'state',storage=[_storage_row()])
    with pytest.raises(ValueError,match='carried energy'):
        E.build(c,[_block(np.arange(4),state={'soc':{'b|1':state}})])

@pytest.mark.parametrize('frac',[-0.1,1.1,np.nan])
def test_invalid_default_initial_fraction_rejected(tmp_path,frac):
    c=_write_case(tmp_path/'frac',gen_bess={'rte':0.81})
    c.cfg['bess_init_soc_frac']=frac
    with pytest.raises(ValueError,match='bess_init_soc_frac'):
        E.build(c,[_block(np.arange(4),state={})])


def test_storage_csv_preserves_core_physics_with_nonunit_efficiency(tmp_path):
    from open_pcm import model as core
    c=_write_case(tmp_path/'core',storage=[_storage_row(efficiency=0.64,initial_mwh=40)])
    H=np.arange(8)
    base=core.solve(core.build(c,H,year=2028),threads=E.default_threads())
    expanded=E.solve(E.build(c,[_block(H,state={})]))
    assert base['status']=='Optimal' and E.ok(expanded)
    u,g=_bess(expanded); store=base['stores'][0]
    # Same input MWh/efficiency must retain the core meaning, including initial energy.
    for old,new in [('soc',u['_soc']),('charge',u['_ch']),('discharge',g)]:
        assert np.allclose(base['x'][store[old]],expanded['x'][new],atol=1e-6)
    base_cost=float(np.dot(np.concatenate(base['lp'].c),base['x']))
    assert expanded['obj']==pytest.approx(base_cost,abs=1e-5)
