"""Dated fuel and carbon price inputs and thermal operating costs."""
import json, os, shutil
import numpy as np, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand import engine as E

CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')
Q=lambda s:None
H_JAN=np.arange(14*24,14*24+2)   # 15 January
H_FEB=np.arange(45*24,45*24+2)   # 15 February

def _fuel_rows(year, price_by_month=None, fuel='gas', currency='USD'):
    price_by_month=price_by_month or {}
    return [dict(fuel=fuel,year=year,month=m,price_per_mmbtu=price_by_month.get(m,10.0),currency=currency)
            for m in range(1,13)]

def _carbon_rows(year, price_by_month=None, currency='USD'):
    price_by_month=price_by_month or {}
    return [dict(year=year,month=m,price_per_tonne=price_by_month.get(m,100.0),currency=currency)
            for m in range(1,13)]

def make_case(tmp_path, currency='USD', fuels=(), carbon=None, hr=7.0, co2=0.05, vom=3.0,
              cand_hr=7.0, cand_vom=3.0, modify_gen=None, modify_cand=None):
    d=tmp_path/'case'; shutil.copytree(CASE,d)
    g=pd.read_csv(d/'generators.csv')
    g['fuel']=''; g['co2_t_per_mmbtu']=np.nan
    for i,r in g.iterrows():
        if r['type']=='thermal':
            g.at[i,'fuel']='gas'; g.at[i,'co2_t_per_mmbtu']=co2
            if r['name']=='Gas CC A':
                g.at[i,'heat_rate']=hr; g.at[i,'vom']=vom
    if modify_gen is not None: g=modify_gen(g)
    g.to_csv(d/'generators.csv',index=False)
    cg=pd.read_csv(d/'candidates_gen.csv')
    cg['fuel']=''; cg['co2_t_per_mmbtu']=np.nan
    for i,r in cg.iterrows():
        if r['type']=='thermal':
            cg.at[i,'fuel']='gas'; cg.at[i,'co2_t_per_mmbtu']=co2
            cg.at[i,'heat_rate']=cand_hr; cg.at[i,'vom']=cand_vom
    if modify_cand is not None: cg=modify_cand(cg)
    cg.to_csv(d/'candidates_gen.csv',index=False)
    cfg=json.load(open(d/'case.json',encoding='utf-8')); cfg['currency']=currency; json.dump(cfg,open(d/'case.json','w',encoding='utf-8'))
    if fuels:
        pd.DataFrame([r for rows in fuels for r in rows]).to_csv(d/'fuel_prices.csv',index=False)
    if carbon:
        pd.DataFrame(carbon).to_csv(d/'carbon_prices.csv',index=False)
    return P.Case(str(d))

def blocks(*specs):
    return [dict(year=y,hours=H,w=np.ones(len(H)),seg=[(0,len(H))]) for y,H in specs]

def unit_cost(model,bi,name):
    b=model['blocks'][bi]; u,g=[(u,g) for u,g in b['units'] if u['name']==name][0]
    cs=np.concatenate(model['lp'].c)
    return cs[np.asarray(g)],u

def test_jan_feb_marginal_costs_and_carbon_units_no_doublecount(tmp_path):
    c=make_case(tmp_path,fuels=[_fuel_rows(2031,{1:10,2:20})],carbon=_carbon_rows(2031,{1:100,2:200}))
    m=E.build(c,blocks((2031,H_JAN),(2031,H_FEB)))
    jan,_=unit_cost(m,0,'Gas CC A'); feb,_=unit_cost(m,1,'Gas CC A')
    # hr*fuel + vom + hr*co2*carbon (carbon tonnes/MWh = MMBtu/MWh * t/MMBtu, applied once)
    assert np.allclose(jan,7*10+3+7*0.05*100)
    assert np.allclose(feb,7*20+3+7*0.05*200)
    assert feb[0]>jan[0]

def test_missing_future_year_or_month_rejected_before_solve(tmp_path,monkeypatch):
    c=make_case(tmp_path,fuels=[_fuel_rows(2030)],carbon=_carbon_rows(2030))
    def boom(*a,**k): raise AssertionError('solver must not run')
    monkeypatch.setattr(E,'solve',boom)
    with pytest.raises(ValueError,match=r'fuel_prices\.csv: missing months.*gas.*year 2031'):
        P.expand_year(c,2031,log=Q)
    # missing month in a used year
    rows=[r for r in _fuel_rows(2030) if r['month']!=7]
    c2=make_case(tmp_path/'m',fuels=[rows],carbon=_carbon_rows(2030))
    with pytest.raises(ValueError,match=r'fuel_prices\.csv: missing months \[7\]'):
        P.expand_year(c2,2030,log=Q)
    c3=make_case(tmp_path/'c',fuels=[_fuel_rows(2030)],
                 carbon=[r for r in _carbon_rows(2030) if r['month']!=12])
    with pytest.raises(ValueError,match=r'carbon_prices\.csv: missing months \[12\]'):
        P.expand_year(c3,2030,log=Q)

def test_duplicate_currency_units_and_invalid_values(tmp_path):
    dup=_fuel_rows(2030); dup.append(dict(dup[0]))
    c=make_case(tmp_path/'dup',fuels=[dup],carbon=_carbon_rows(2030))
    with pytest.raises(ValueError,match='duplicate'):
        P.expand_year(c,2030,log=Q)
    c=make_case(tmp_path/'cur',currency='EUR',fuels=[_fuel_rows(2030,currency='USD')],carbon=_carbon_rows(2030,currency='EUR'))
    with pytest.raises(ValueError,match='currency'):
        P.expand_year(c,2030,log=Q)
    c=make_case(tmp_path/'eur',currency='EUR',fuels=[_fuel_rows(2031,currency='EUR')],carbon=_carbon_rows(2031,currency='EUR'))
    m=E.build(c,blocks((2031,H_JAN)))
    jan,_=unit_cost(m,0,'Gas CC A'); assert np.allclose(jan,7*10+3+7*0.05*100)
    c=make_case(tmp_path/'badcur',currency='GBP',fuels=[_fuel_rows(2031,currency='GBP')])
    with pytest.raises(ValueError,match='unsupported currency'):
        P.expand_year(c,2031,log=Q)
    rows=_fuel_rows(2031)
    d=tmp_path/'badunit'/'case'; shutil.copytree(CASE,d)
    pd.DataFrame(rows).assign(price_per_kwh=1.0).to_csv(d/'fuel_prices.csv',index=False)
    c=P.Case(str(d))
    with pytest.raises(ValueError,match='unknown column'):
        P.expand_year(c,2031,log=Q)
    for bad in (float('inf'),float('nan'),-1.0):
        r=[dict(x) for x in _fuel_rows(2031)]; r[0]['price_per_mmbtu']=bad
        c=make_case(tmp_path/f'bad{bad}',fuels=[r])
        with pytest.raises(ValueError,match='finite'):
            P.expand_year(c,2031,log=Q)
    c=make_case(tmp_path/'badco2',fuels=[_fuel_rows(2031)],modify_gen=lambda g:g.assign(co2_t_per_mmbtu=np.where(g.type=='thermal',-0.1,np.nan)))
    with pytest.raises(ValueError,match='co2_t_per_mmbtu'):
        P.expand_year(c,2031,log=Q)
    c=make_case(tmp_path/'nofuel',fuels=[_fuel_rows(2031)],modify_gen=lambda g:g.assign(fuel=np.where(g.type=='thermal','',g.fuel)))
    with pytest.raises(ValueError,match='explicit fuel'):
        P.expand_year(c,2031,log=Q)

def test_legacy_scalar_unchanged_when_files_absent():
    c=P.Case(CASE)
    r=dict(year=2031,hours=H_JAN,w=np.array([2.0,3.0]),seg=[(0,2)])
    m=E.build(c,[r],invest=dict(years=[2031]))
    row=c.generators.set_index('name').loc['Gas CC A']
    for bi in (0,):
        cost,_=unit_cost(m,bi,'Gas CC A')
        assert np.array_equal(cost,(row.heat_rate*row.fuel_usd_mmbtu+row.vom)*np.array([2.0,3.0]))
    cand,_=unit_cost(m,0,'new_ccgt_3')
    crow=c.cand_gen.set_index('name').loc['new_ccgt_3']
    assert np.allclose(cand,(crow.heat_rate*crow.fuel_usd_mmbtu+crow.vom)*np.array([2.0,3.0]))

def test_candidate_path_matches_existing_thermal_unit(tmp_path):
    c=make_case(tmp_path,fuels=[_fuel_rows(2031)],carbon=_carbon_rows(2031),hr=7.0,cand_hr=7.0,vom=3.0,cand_vom=3.0)
    s=dict(years=[2031])
    m=E.build(c,blocks((2031,H_JAN)),invest=s)
    existing,_=unit_cost(m,0,'Gas CC A'); cand,_=unit_cost(m,0,'new_ccgt_3')
    assert np.allclose(existing,cand)
    m2=E.build(c,blocks((2031,H_JAN)),fixed_builds={'new_ccgt_3':100})
    fixed,_=unit_cost(m2,0,'new_ccgt_3')
    assert np.allclose(fixed,existing)

def test_multiyear_blocks_select_exact_block_year(tmp_path):
    c=make_case(tmp_path,fuels=[_fuel_rows(2030,{1:10}),_fuel_rows(2031,{1:50})],
                carbon=[* _carbon_rows(2030,{1:100}),*_carbon_rows(2031,{1:300})])
    m=E.build(c,blocks((2030,H_JAN),(2031,H_JAN)))
    c30,_=unit_cost(m,0,'Gas CC A'); c31,_=unit_cost(m,1,'Gas CC A')
    assert np.allclose(c30,7*10+3+7*0.05*100)
    assert np.allclose(c31,7*50+3+7*0.05*300)

def test_explicit_price_paths_keyword_and_case_json(tmp_path):
    d=tmp_path/'case'; shutil.copytree(CASE,d)
    g=pd.read_csv(d/'generators.csv'); g['fuel']=''; g['co2_t_per_mmbtu']=np.nan
    g.loc[g.type=='thermal',['fuel','co2_t_per_mmbtu']]=['gas',0.05]; g.to_csv(d/'generators.csv',index=False)
    cg=pd.read_csv(d/'candidates_gen.csv'); cg['fuel']=''; cg['co2_t_per_mmbtu']=np.nan
    cg.loc[cg.type=='thermal',['fuel','co2_t_per_mmbtu']]=['gas',0.05]; cg.to_csv(d/'candidates_gen.csv',index=False)
    fp=tmp_path/'my_fuel.csv'; cp=tmp_path/'my_carbon.csv'
    pd.DataFrame(_fuel_rows(2031)).to_csv(fp,index=False); pd.DataFrame(_carbon_rows(2031)).to_csv(cp,index=False)
    c=P.Case(str(d),fuel_prices_path=str(fp),carbon_prices_path=str(cp))
    b=P.expand_year(c,2031,log=Q); assert b.MW.sum()>1


def test_strict_reference_case_requires_both_paths(tmp_path):
    c=make_case(tmp_path,fuels=[_fuel_rows(2031)])
    c.cfg['require_dated_prices']=True
    with pytest.raises(ValueError,match='scalar fallback is disabled'):
        E.build(c,blocks((2031,H_JAN)))


def test_solved_marginal_prices_use_the_dated_cost_vector(tmp_path):
    d=tmp_path/'single'; d.mkdir()
    pd.DataFrame([dict(node=1,name='load',peak_MW=100)]).to_csv(d/'nodes.csv',index=False)
    pd.DataFrame([dict(name='gas',node=1,type='thermal',mw=200,heat_rate=7,
        fuel_usd_mmbtu=0,vom=3,fuel='gas',co2_t_per_mmbtu=0.05)]).to_csv(d/'generators.csv',index=False)
    pd.DataFrame(columns=['name','from','to','MVA','x_pu']).to_csv(d/'branches.csv',index=False)
    pd.DataFrame({'hour':np.arange(8760),'load':np.ones(8760)}).to_csv(d/'profiles.csv',index=False)
    (d/'case.json').write_text(json.dumps({'base_year':2031,'currency':'EUR','require_dated_prices':True}),encoding='utf-8')
    pd.DataFrame(_fuel_rows(2031,{1:10,2:20},currency='EUR')).to_csv(d/'fuel_prices.csv',index=False)
    pd.DataFrame(_carbon_rows(2031,{1:100,2:200},currency='EUR')).to_csv(d/'carbon_prices.csv',index=False)
    c=P.Case(str(d)); m=E.solve(E.build(c,blocks((2031,np.r_[H_JAN,H_FEB]))))
    assert m['status']=='Optimal'
    b=m['blocks'][0]; prices=m['dual'][b['bal']][0]/b['w']
    np.testing.assert_allclose(prices,[108,108,213,213],atol=1e-5)
