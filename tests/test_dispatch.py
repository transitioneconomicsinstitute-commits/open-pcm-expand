import os, subprocess, sys
import pytest
pytest.importorskip('open_pcm')
from open_pcm_expand import run

CASE = os.path.join(os.path.dirname(__file__), '..', 'open_pcm_expand', 'examples', 'synthetic_4node')

def test_dispatch_api_and_cli(tmp_path):
    r = run(CASE, 2027, out=str(tmp_path / 'res'))
    d = r.dispatch(hours=6)
    assert d.load_mwh > 0 and d.unserved_mwh >= 0 and os.path.exists(d.report)
    p = subprocess.run([sys.executable, '-m', 'open_pcm_expand', 'dispatch', str(tmp_path / 'res'), '--hours', '6'], capture_output=True, text=True)
    assert p.returncode == 0 and 'mean price' in p.stdout, p.stdout + p.stderr

def test_dispatch_missing_open_pcm(tmp_path, monkeypatch):
    r = run(CASE, 2027, out=str(tmp_path / 'res'))
    monkeypatch.setitem(sys.modules, 'open_pcm', None)
    with pytest.raises(ImportError, match='pip install open-pcm'): r.dispatch()
