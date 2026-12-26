import os, subprocess, sys, pytest
import open_pcm_expand as P
from open_pcm_expand.routing import suggest_lines
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def test_suggestions_shape_order_and_unconnected():
    c=P.Case(CASE); r=suggest_lines(c,top=10)
    assert r and {'from_bus','to_bus','names','km','score','reasons','reactance'}<=set(r[0])
    assert [d['score'] for d in r]==sorted((d['score'] for d in r),reverse=True)
    linked={frozenset((x['from'],x['to'])) for _,x in c.branches.iterrows()}
    assert all(frozenset((d['from_bus'],d['to_bus'])) not in linked for d in r)
    assert all(d['reactance']==round(max(0.01,0.0004*d['km']),4) or abs(d['reactance']-max(0.01,0.0004*d['km']))<1e-3 for d in r)
    assert len(suggest_lines(c,top=1))==1

def test_cli():
    r=subprocess.run([sys.executable,'-m','open_pcm_expand','route',CASE,'--top','2'],capture_output=True,text=True)
    assert r.returncode==0 and r.stdout.startswith('1. ') and '->' in r.stdout
