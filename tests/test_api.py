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
