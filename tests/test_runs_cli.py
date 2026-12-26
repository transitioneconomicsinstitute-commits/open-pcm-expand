import os, sys, json, subprocess, shutil
import pandas as pd
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def cli(home,*a):
    env=dict(os.environ,HOME=str(home),USERPROFILE=str(home))
    return subprocess.run([sys.executable,'-m','open_pcm_expand',*a],capture_output=True,text=True,env=env)

def _fixture(home):
    c=home/'open_pcm_expand_cases'/'mycase'; shutil.copytree(CASE,c)
    r=c/'results'/'20261201-101500'; r.mkdir(parents=True)
    pd.DataFrame([dict(year=2027,name='a',MW=1.0),dict(year=2029,name='b',MW=2.0)]).to_csv(r/'builds.csv',index=False)
    (r/'cost.json').write_text(json.dumps(dict(total=12500000.0)),encoding='utf-8')
    return r

def test_runs_empty(tmp_path):
    r=cli(tmp_path,'runs'); assert r.returncode==0 and 'No saved runs' in r.stdout and 'open-pcm-expand' in r.stdout
    assert json.loads(cli(tmp_path,'runs','--json').stdout)==[]

def test_runs_lists_saved_run(tmp_path):
    d=_fixture(tmp_path); r=cli(tmp_path,'runs'); assert r.returncode==0
    assert '2026-12-01 10:15:00' in r.stdout and 'mycase' in r.stdout and '2027-2029' in r.stdout and '12.5 MUSD' in r.stdout and 'results' in r.stdout

def test_runs_json(tmp_path):
    d=_fixture(tmp_path); rows=json.loads(cli(tmp_path,'runs','--json').stdout)
    assert len(rows)==1 and rows[0]['case']=='mycase' and rows[0]['years']=='2027-2029' and rows[0]['total_cost_musd']==12.5
    assert os.path.samefile(rows[0]['folder'],d)
