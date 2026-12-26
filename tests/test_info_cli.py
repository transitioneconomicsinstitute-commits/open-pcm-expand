import json, os, subprocess, sys
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def cli(*a): return subprocess.run([sys.executable,'-m','open_pcm_expand',*a],capture_output=True,text=True)

def test_info_plain():
    r=cli('info',CASE); assert r.returncode==0, r.stderr
    for k in ('Years: 2026','Nodes: 4','Existing generators','Candidate generators:','Candidate lines:','Peak load'): assert k in r.stdout

def test_info_json():
    r=cli('info',CASE,'--json'); assert r.returncode==0, r.stderr
    d=json.loads(r.stdout); assert d['nodes']==4 and d['candidate_lines']>0 and d['candidate_generators']>0
    assert d['generators_total']['mw']==sum(x['mw'] for x in d['generators']) and d['peak_mw'][str(d['years'][0])]>0

def test_info_missing_case(tmp_path): assert cli('info',str(tmp_path/'nope')).returncode!=0
