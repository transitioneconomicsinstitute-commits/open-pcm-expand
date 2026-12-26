import os, subprocess, sys, pytest
import open_pcm_expand as P
from open_pcm_expand.siting import rank_buses
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def test_rank_shape_and_order():
    for t in ('solar','wind','thermal','bess'):
        r=rank_buses(P.Case(CASE),t)
        assert len(r)==4 and {'bus','name','score','reasons'}<=set(r[0])
        assert [d['score'] for d in r]==sorted((d['score'] for d in r),reverse=True)

def test_thermal_prefers_load_pocket_and_bad_tech():
    r=rank_buses(P.Case(CASE),'thermal'); assert r[0]['bus'] in (2,3)  # East or South: load well above own capacity
    with pytest.raises(ValueError): rank_buses(P.Case(CASE),'coal')

def test_cli():
    r=subprocess.run([sys.executable,'-m','open_pcm_expand','site',CASE,'--tech','solar'],capture_output=True,text=True)
    assert r.returncode==0 and r.stdout.startswith('1. bus') and 'capacity factor' in r.stdout

def test_prices_term(tmp_path):
    base=rank_buses(P.Case(CASE),'solar'); assert 'price' not in base[0]['reasons']
    r=rank_buses(P.Case(CASE),'solar',prices={1:10.0,2:10.0,3:10.0,4:500.0})
    assert r[0]['bus']==4 and 'mean nodal price' in r[0]['reasons'] and all(0<=d['score']<=1 for d in r)

def test_mean_nodal_prices_and_cli(tmp_path):
    from open_pcm_expand.siting import mean_nodal_prices
    (tmp_path/'prices_hourly_2027.csv').write_text('hour,1,2,3,4\n0,10,20,30,40\n1,30,40,50,60\n',encoding='utf-8')
    assert mean_nodal_prices(tmp_path)=={1:20.0,2:30.0,3:40.0,4:50.0}
    r=subprocess.run([sys.executable,'-m','open_pcm_expand','site',CASE,'--tech','solar','--prices-from',str(tmp_path)],capture_output=True,text=True)
    assert r.returncode==0 and 'mean nodal price' in r.stdout
