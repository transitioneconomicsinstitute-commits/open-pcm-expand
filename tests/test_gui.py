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
