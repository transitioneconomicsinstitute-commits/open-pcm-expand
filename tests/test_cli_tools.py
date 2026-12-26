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
    assert open(os.path.join(f,'candidates_gen.csv'),encoding='utf-8').read().startswith('name,node,type')

def test_check_reports_problems(tmp_path):
    f=str(tmp_path/'c'); cli('new',f)
    g=pd.read_csv(os.path.join(f,'generators.csv')); g.loc[0,'node']=99; g.to_csv(os.path.join(f,'generators.csv'),index=False)
    r=cli('check',f); assert r.returncode==1 and 'problem' in r.stdout and 'Fix:' in r.stdout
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

def _edit(tmp_path,fname,fn):
    f=str(tmp_path/'c'); cli('new',f); p=os.path.join(f,fname); d=pd.read_csv(p); fn(d); d.to_csv(p,index=False); return f

def test_check_unknown_bus_on_candidate(tmp_path):
    f=_edit(tmp_path,'candidates_gen.csv',lambda d:d.__setitem__('node',[99]+list(d.node[1:])))
    r=cli('check',f); assert r.returncode==1
    assert 'candidates_gen.csv row 2, column node' in r.stdout and '. Fix: ' in r.stdout and '1 problem found.' in r.stdout

def test_check_negative_mw(tmp_path):
    f=_edit(tmp_path,'candidates_lines.csv',lambda d:d.__setitem__('max_mw',[-5]+list(d.max_mw[1:])))
    r=cli('check',f); assert r.returncode==1 and 'candidates_lines.csv row 2, column max_mw' in r.stdout and 'negative' in r.stdout

def test_check_missing_column(tmp_path):
    f=_edit(tmp_path,'candidates_gen.csv',lambda d:d.drop(columns=['life'],inplace=True))
    r=cli('check',f); assert r.returncode==1 and 'candidates_gen.csv is missing column(s): life' in r.stdout and 'Fix:' in r.stdout

def test_check_json(tmp_path):
    import json
    f=_edit(tmp_path,'candidates_gen.csv',lambda d:d.__setitem__('node',[99]+list(d.node[1:])))
    r=cli('check',f,'--json'); assert r.returncode==1
    rows=json.loads(r.stdout); assert rows[0]['file']=='candidates_gen.csv' and rows[0]['row']==2 and rows[0]['column']=='node' and rows[0]['fix']
    g=str(tmp_path/'ok'); cli('new',g); r=cli('check',g,'--json'); assert r.returncode==0 and json.loads(r.stdout)==[]


def test_run_prints_next_steps_with_real_folder(monkeypatch,capsys,tmp_path):
    import pandas as pd, sys
    from open_pcm_expand import __main__ as m
    case=tmp_path/'case'; case.mkdir(); out=tmp_path/'my run'
    monkeypatch.setattr(m,'expand_year',lambda *a,**k: pd.DataFrame())
    monkeypatch.setattr(m,'Case',lambda p: None)
    monkeypatch.setattr(m,'case_problems',lambda c: [])
    monkeypatch.setattr('open_pcm_expand.api.format_summary',lambda *a: 'SUMMARY')
    monkeypatch.setattr(sys,'argv',['open-pcm-expand',str(case),str(out),'--year','2027'])
    m.main(); o=capsys.readouterr().out
    assert o.index('SUMMARY')<o.index('Next steps:')
    q="'"+str(out)+"'"
    assert f'export-results {q}' in o and f'compare {q} OTHER_RUN_FOLDER' in o and f'export-to-pcm {q} ' in o


def _bad_case(tmp_path):
    f=str(tmp_path/'c'); cli('new',f)
    g=pd.read_csv(os.path.join(f,'generators.csv')); g.loc[0,'node']=99; g.to_csv(os.path.join(f,'generators.csv'),index=False)
    return f

def test_run_precheck_blocks_bad_case(tmp_path):
    f=_bad_case(tmp_path); out=tmp_path/'out'
    r=cli(f,str(out),'--year','2027'); assert r.returncode==1 and 'problem' in r.stdout and 'Fix:' in r.stdout
    assert not out.exists()

def test_run_skip_check_bypasses(tmp_path):
    f=_bad_case(tmp_path); out=tmp_path/'out'
    r=cli(f,str(out),'--year','2027','--skip-check'); assert 'Fix:' not in r.stdout

def test_sweep_precheck_blocks_bad_case(tmp_path):
    f=_bad_case(tmp_path); out=tmp_path/'out'
    r=cli('sweep',f,'--tech','solar','--scales','1','--year','2027','--out',str(out)); assert r.returncode==1 and 'problem' in r.stdout and 'Fix:' in r.stdout
    assert not out.exists()
    r=cli('sweep',f,'--tech','solar','--scales','1','--year','2027','--out',str(out),'--skip-check'); assert 'Fix:' not in r.stdout


def test_next_steps_quote_by_platform(monkeypatch):
    from open_pcm_expand import __main__ as m
    monkeypatch.setattr(m.sys, 'platform', 'linux')
    assert "export-results 'my out'" in m.next_steps('my out')
    monkeypatch.setattr(m.sys, 'platform', 'win32')
    assert 'export-results "my out"' in m.next_steps('my out')
