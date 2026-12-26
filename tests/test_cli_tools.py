import os, subprocess, sys, pandas as pd, pytest
import open_pcm_expand as P
from open_pcm_expand.export import export_to_pcm
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def cli(*a): return subprocess.run([sys.executable,'-m','open_pcm_expand',*a],capture_output=True,text=True)

def test_new_then_check(tmp_path):
    f=str(tmp_path/'c'); assert cli('new',f).returncode==0
    assert os.path.exists(os.path.join(f,'candidates_gen.csv')) and not os.path.exists(os.path.join(f,'README.md'))
    r=cli('check',f); assert r.returncode==0 and 'ok' in r.stdout
    assert cli('new',f).returncode!=0  # not empty

def test_new_empty_has_candidate_headers(tmp_path):
    f=str(tmp_path/'e'); assert cli('new',f,'--empty').returncode==0
    assert open(os.path.join(f,'candidates_gen.csv')).read().startswith('name,node,type')

def test_check_reports_problems(tmp_path):
    f=str(tmp_path/'c'); cli('new',f)
    g=pd.read_csv(os.path.join(f,'generators.csv')); g.loc[0,'node']=99; g.to_csv(os.path.join(f,'generators.csv'),index=False)
    r=cli('check',f); assert r.returncode==1 and 'invalid case' in r.stdout
    assert cli('check',str(tmp_path/'nope')).returncode!=0

def _result(tmp_path):
    d=tmp_path/'res'; d.mkdir()
    pd.DataFrame([dict(basis='deterministic',year=2027,name='new_solar_4',kind='gen',type='solar',MW=120.0),
                  dict(basis='deterministic',year=2027,name='new_bess_4',kind='gen',type='bess',MW=50.0),
                  dict(basis='deterministic',year=2028,name='new_L24',kind='line',type='line',MW=80.0),
                  dict(basis='deterministic',year=2028,name='new_wind_1',kind='gen',type='wind',MW=0.0)]).to_csv(d/'builds.csv',index=False)
    return str(d)

def test_export_adds_builds_and_validates(tmp_path):
    out=str(tmp_path/'out'); s=export_to_pcm(_result(tmp_path),out,case=CASE)
    assert (s['generators'],s['storage'],s['lines'])==(1,1,1)
    g=pd.read_csv(os.path.join(out,'generators.csv')); assert g.iloc[-1]['name']=='new_solar_4' and g.iloc[-1].mw==120
    assert pd.read_csv(os.path.join(out,'branches.csv')).iloc[-1].MVA==80
    assert not os.path.exists(os.path.join(out,'candidates_gen.csv'))
    op=pytest.importorskip('open_pcm'); from open_pcm.validate import check_case
    assert check_case(op.Case(out,validate=False))==[]
    assert len(pd.read_csv(os.path.join(out,'storage.csv')))==1

def test_export_year_filter_and_errors(tmp_path):
    r=_result(tmp_path); s=export_to_pcm(r,str(tmp_path/'o1'),case=CASE,year=2027); assert s['lines']==0
    with pytest.raises(FileExistsError): export_to_pcm(r,str(tmp_path/'o1'),case=CASE)
    with pytest.raises(ValueError): export_to_pcm(r,str(tmp_path/'o2'))
