import os, shutil, sys
import pandas as pd
import open_pcm_expand as X
CASE=os.path.join(os.path.dirname(__file__),'..','open_pcm_expand','examples','synthetic_4node')

def _runs(tmp_path):
    cb=tmp_path/'case_b'; shutil.copytree(CASE,cb)
    d=pd.read_csv(cb/'candidates_gen.csv'); d['capex_usd_kw']*=3; d.to_csv(cb/'candidates_gen.csv',index=False)
    return X.run(CASE,2027,tmp_path/'a'), X.run(str(cb),2027,tmp_path/'b')

def test_compare_plans(tmp_path):
    ra,rb=_runs(tmp_path)
    t=X.compare_plans(ra,rb)
    assert list(t.columns)==['item','A','B','B minus A']
    row=lambda s:t[t['item'].str.startswith(s)].iloc[0]
    assert row('Total cost')['A']==ra.total_cost_musd and row('Total cost')['B']==rb.total_cost_musd
    assert row('Total cost')['B minus A']==round(rb.total_cost_musd-ra.total_cost_musd,3)
    assert row('Overnight')['A']==ra.overnight_capex_musd
    assert row('Capital charge')['A']==ra.cost_breakdown['capex']
    assert X.compare_plans(tmp_path/'a',tmp_path/'b').equals(t)

def test_compare_cli(tmp_path, monkeypatch, capsys):
    _runs(tmp_path)
    from open_pcm_expand.__main__ import main
    monkeypatch.setattr(sys,'argv',['open-pcm-expand','compare',str(tmp_path/'a'),str(tmp_path/'b'),'--csv',str(tmp_path/'c.csv')])
    assert main()==0 and 'B minus A' in capsys.readouterr().out
    assert 'B minus A' in pd.read_csv(tmp_path/'c.csv').columns
