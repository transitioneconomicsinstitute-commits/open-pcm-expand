import os
import open_pcm_expand as X
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def test_run_and_export(tmp_path):
    r=X.run(CASE,2027,tmp_path/'o')
    assert isinstance(r.builds,list) and all(isinstance(b,dict) for b in r.builds)
    assert 'builds' in r.summary() or 'No builds' in r.summary()
    assert os.path.exists(tmp_path/'o'/'builds.csv')
    s=r.to_pcm(tmp_path/'pcm'); assert os.path.exists(tmp_path/'pcm'/'generators.csv') and 'generators' in s

def test_missing_case(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError): X.run(tmp_path/'nope')

def test_format_summary(tmp_path):
    r=X.run(CASE,2027,tmp_path/'o')
    t=X.api.format_summary(r.builds,CASE)
    assert 'total' in t and 'capex' in t

def test_to_excel_and_cli(tmp_path, monkeypatch):
    import pytest, sys
    pytest.importorskip('openpyxl')
    monkeypatch.setenv('HOME', str(tmp_path))
    import openpyxl
    from open_pcm_expand import api, gui
    from open_pcm_expand.__main__ import main
    r = api.run(str(gui.EXAMPLES / 'synthetic_4node'), 2027, out=tmp_path / 'res')
    wb = openpyxl.load_workbook(r.to_excel(tmp_path / 'a.xlsx'))
    assert wb.sheetnames == ['Summary', 'Builds', 'By technology and year', 'Candidates']
    assert wb['Builds'].max_row == len(r.builds) + 1
    monkeypatch.setattr(sys, 'argv', ['open-pcm-expand', 'export-results', str(tmp_path / 'res'), '--out', str(tmp_path / 'b.xlsx')])
    assert main() == 0 and (tmp_path / 'b.xlsx').exists()

def test_sweep(tmp_path, monkeypatch, capsys):
    import sys, hashlib
    monkeypatch.setenv('HOME', str(tmp_path))
    f=os.path.join(CASE,'candidates_gen.csv'); h=hashlib.md5(open(f,'rb').read()).hexdigest()
    t=X.sweep(CASE,'solar',[1.0,3.0],2027,out=tmp_path/'sw')
    assert list(t['scale'])==[1.0,3.0] and {'tech_mw','total_mw','total_capex_musd'}<=set(t.columns)
    assert t['tech_mw'].iloc[1]<=t['tech_mw'].iloc[0]
    assert hashlib.md5(open(f,'rb').read()).hexdigest()==h
    from open_pcm_expand.__main__ import main
    monkeypatch.setattr(sys,'argv',['open-pcm-expand','sweep',CASE,'--tech','solar','--scales','1','--year','2027','--out',str(tmp_path/'sw2')])
    assert main()==0 and 'tech_mw' in capsys.readouterr().out
