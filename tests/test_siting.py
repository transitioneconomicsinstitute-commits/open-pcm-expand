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
