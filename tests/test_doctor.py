import builtins, json, subprocess, sys
from open_pcm_expand import doctor

def test_all_ok(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    rows = doctor.run_checks()
    assert {r['check'] for r in rows} >= {'python', 'open-pcm-expand', 'open-pcm', 'solver', 'excel', 'gui', 'cases folder', 'bundled example'}
    bad = [r for r in rows if r['status'] != 'OK']
    assert not bad, bad
    assert 'OK' in doctor.format_checks(rows)

def test_missing_excel_warns(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    real = builtins.__import__
    def fake(name, *a, **k):
        if name == 'openpyxl': raise ImportError('no openpyxl')
        return real(name, *a, **k)
    monkeypatch.delitem(sys.modules, 'openpyxl', raising=False)
    monkeypatch.setattr(builtins, '__import__', fake)
    rows = {r['check']: r for r in doctor.run_checks()}
    assert rows['excel']['status'] == 'WARN' and 'open-pcm-expand[excel]' in rows['excel']['hint']
    assert not any(r['status'] == 'FAIL' for r in rows.values())

def test_cli_json_exit_zero(tmp_path):
    import os
    r = subprocess.run([sys.executable, '-m', 'open_pcm_expand', 'doctor', '--json'], capture_output=True, text=True, env=dict(os.environ, HOME=str(tmp_path)))
    assert r.returncode == 0 and json.loads(r.stdout)
