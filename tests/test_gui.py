import json, os, threading, urllib.request
import pytest
from open_pcm_expand import gui

@pytest.fixture(scope='module')
def server():
    h = gui.make_server(port=0); threading.Thread(target=h.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{h.server_address[1]}'
    h.shutdown(); h.server_close()

def get(u):
    return json.load(urllib.request.urlopen(u))
def post(u, b):
    return json.load(urllib.request.urlopen(urllib.request.Request(u, json.dumps(b).encode(), method='POST')))

def test_page_and_network(server):
    assert b'maplibre' in urllib.request.urlopen(server + '/').read()
    assert 'synthetic_4node' in get(server + '/api/examples')['examples']
    n = get(server + '/api/network?case=synthetic_4node')
    assert n['geo'] and len(n['buses']['features']) == 4 and len(n['lines']['features']) == 4
    assert len(n['candidate_lines']['features']) == 2

def test_auto_layout(tmp_path):
    import shutil
    d = tmp_path / 'c'; shutil.copytree(gui.EXAMPLES / 'synthetic_4node', d)
    (d / 'nodes.csv').write_text('node,name,peak_MW\n1,A,1\n2,B,1\n3,C,1\n4,D,1\n')
    assert gui.network(str(d))['geo'] is False

def test_run_builds_export(server, tmp_path):
    r = post(server + '/api/run', dict(case='synthetic_4node', years=[2027]))
    assert r['generators']['features'] and r['capex_musd_by_year'] and all(f['properties']['year'] == 2027 for f in r['builds'] and r['generators']['features'])
    assert any(f['geometry']['type'] == 'LineString' for f in r['lines']['features'])
    assert get(server + '/api/builds?run=' + r['run'])['builds'] == r['builds']
    s = post(server + '/api/export', dict(run=r['run'], out=str(tmp_path / 'pcm')))
    assert os.path.exists(tmp_path / 'pcm' / 'generators.csv') and s['generators'] > 0

def test_errors_and_loopback(server):
    with pytest.raises(urllib.error.HTTPError) as e: get(server + '/api/network?case=nope')
    assert e.value.code == 400
    with pytest.raises(ValueError): gui.make_server('0.0.0.0')

def test_summary_matches_table(server):
    r = post(server + '/api/run', dict(case='synthetic_4node', years=[2027]))
    assert r['summary'].startswith(f"{len(r['builds'])} builds") and r['out']

def test_build_summary_totals(server):
    r = post(server + '/api/run', dict(case='synthetic_4node', years=[2027]))
    assert r['by_tech'] and abs(sum(x['MW'] for x in r['by_tech']) - r['total']['MW']) < 1

def test_dispatch_endpoint(server):
    r = post(server + '/api/run', dict(case='synthetic_4node', years=[2027]))
    d = post(server + '/api/dispatch', dict(run=r['run'], hours=6))
    assert d['mean_price'] >= 0 and d['load_mwh'] > 0
    assert b'<' in urllib.request.urlopen(server + d['report']).read()


@pytest.fixture
def cases(tmp_path, monkeypatch):
    monkeypatch.setattr(gui, 'CASES_DIR', tmp_path / 'cases'); return tmp_path / 'cases'

def test_add_candidates_copy_and_delete(server, cases):
    import pandas as pd
    bundled = gui.EXAMPLES / 'synthetic_4node'; before = (bundled / 'candidates_gen.csv').read_text()
    r = post(server + '/api/candidates/add', dict(case='synthetic_4node', kind='gen', node=2, type='solar', max_mw=150, capex_usd_kw=800))
    assert r['name'] == 'user_gen_1' and r['case'].startswith(str(cases))
    assert (bundled / 'candidates_gen.csv').read_text() == before
    l = post(server + '/api/candidates/add', dict(case=r['case'], kind='line', **{'from': 1, 'to': 4}, max_mw=200, cost_usd_mw_km=1000))
    assert l['case'] == r['case'] and l['length_km'] > 0
    row = pd.read_csv(cases / 'synthetic_4node' / 'candidates_lines.csv').iloc[-1]
    assert abs(row.capex_usd_mw - 1000 * l['length_km']) < 100
    n = get(server + '/api/network?case=' + r['case'])
    assert n['editable'] and {c['name'] for c in n['candidates']} >= {'user_gen_1', 'user_line_1'}
    assert get(server + '/api/network?case=synthetic_4node')['editable'] is False
    post(server + '/api/candidates/delete', dict(case=r['case'], name='user_gen_1'))
    assert 'user_gen_1' not in {c['name'] for c in get(server + '/api/network?case=' + r['case'])['candidates']}
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/candidates/delete', dict(case='synthetic_4node', name='new_solar_4'))
    assert e.value.code == 400

@pytest.mark.parametrize('body', [
    dict(kind='gen', node=99, type='solar', max_mw=1, capex_usd_kw=1),
    dict(kind='gen', node=1, type='solar', max_mw=-1, capex_usd_kw=1),
    dict(kind='gen', node=1, type='solar', max_mw=1, capex_usd_kw=0),
    dict(kind='gen', node=1, type='coal', max_mw=1, capex_usd_kw=1),
    dict(kind='line', max_mw=1, cost_usd_mw_km=1, **{'from': 1, 'to': 1}),
    dict(kind='line', max_mw=1, cost_usd_mw_km=1, **{'from': 1, 'to': 77}),
    dict(kind='line', max_mw='x', cost_usd_mw_km=1, **{'from': 1, 'to': 2}),
    dict(kind='other')])
def test_add_candidate_validation(server, cases, body):
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/candidates/add', dict(case='synthetic_4node', **body))
    assert e.value.code == 400 and not cases.exists()

def test_run_uses_added_candidate(server, cases):
    r = post(server + '/api/candidates/add', dict(case='synthetic_4node', kind='gen', node=2, type='solar', max_mw=100, capex_usd_kw=300))
    out = post(server + '/api/run', dict(case=r['case'], years=[2027]))
    assert any(b['name'] == 'user_gen_1' for b in out['builds'])
