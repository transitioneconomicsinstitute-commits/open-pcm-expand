import json, os, threading, urllib.request, urllib.parse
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
    (d / 'nodes.csv').write_text('node,name,peak_MW\n1,A,1\n2,B,1\n3,C,1\n4,D,1\n',encoding='utf-8')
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
    bundled = gui.EXAMPLES / 'synthetic_4node'; before = (bundled / 'candidates_gen.csv').read_text(encoding='utf-8')
    r = post(server + '/api/candidates/add', dict(case='synthetic_4node', kind='gen', node=2, type='solar', max_mw=150, capex_usd_kw=800))
    assert r['name'] == 'user_gen_1' and r['case'].startswith(str(cases))
    assert (bundled / 'candidates_gen.csv').read_text(encoding='utf-8') == before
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

def test_candidate_fields_and_map_layers(server, cases):
    import pandas as pd
    n = get(server + '/api/network?case=synthetic_4node')
    assert len(n['candidate_gens']['features']) == len(pd.read_csv(gui.EXAMPLES / 'synthetic_4node' / 'candidates_gen.csv'))
    assert n['defaults']['gen']['rte'] == 0.85 and n['defaults']['line']['life'] == 40
    u = '/api/candidates/add'
    r = post(server + u, dict(case='synthetic_4node', kind='gen', node=2, type='thermal', max_mw=50, capex_usd_kw=900, life=20, heat_rate=8, fuel_usd_mmbtu=4, vom=2))
    post(server + u, dict(case=r['case'], kind='gen', node=2, type='bess', max_mw=50, capex_usd_kw=900, energy_hours=2, rte=0.9))
    post(server + u, dict(case=r['case'], kind='line', **{'from': 1, 'to': 4}, max_mw=100, cost_usd_mw_km=500, life=30, x_pu=0.2))
    g = pd.read_csv(cases / 'synthetic_4node' / 'candidates_gen.csv').iloc[-2:]
    assert (g.life.tolist(), g.heat_rate.iloc[0], g.fuel_usd_mmbtu.iloc[0], g.vom.iloc[0], g.energy_hours.iloc[1], g.rte.iloc[1]) == ([20, 15], 8, 4, 2, 2, 0.9)
    l = pd.read_csv(cases / 'synthetic_4node' / 'candidates_lines.csv').iloc[-1]
    assert l.life == 30 and l.x_pu == 0.2
    n = get(server + '/api/network?case=' + r['case'])
    assert sum(f['properties']['user'] for f in n['candidate_gens']['features']) == 2
    assert n['candidate_lines']['features'][-1]['properties']['user']

@pytest.mark.parametrize('body', [
    dict(kind='gen', node=1, type='solar', max_mw=1, capex_usd_kw=1, life=0),
    dict(kind='gen', node=1, type='thermal', max_mw=1, capex_usd_kw=1, heat_rate=-1),
    dict(kind='gen', node=1, type='bess', max_mw=1, capex_usd_kw=1, rte=1.5),
    dict(kind='gen', node=1, type='bess', max_mw=1, capex_usd_kw=1, energy_hours='x'),
    dict(kind='line', max_mw=1, cost_usd_mw_km=1, x_pu=0, **{'from': 1, 'to': 2}),
    dict(kind='line', max_mw=1, cost_usd_mw_km=1, life=-5, **{'from': 1, 'to': 2})])
def test_new_field_validation(server, cases, body):
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/candidates/add', dict(case='synthetic_4node', **body))
    assert e.value.code == 400 and not cases.exists()

def test_siting_endpoint(server, tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    d = get(server + '/api/siting?case=synthetic_4node&tech=solar')
    assert d['tech'] == 'solar' and len(d['ranking']) == 4 and {'bus', 'name', 'score', 'reasons'} <= set(d['ranking'][0])
    with pytest.raises(urllib.error.HTTPError) as e: get(server + '/api/siting?case=synthetic_4node&tech=coal')
    assert e.value.code == 400
    assert b'id="st"' in urllib.request.urlopen(server + '/').read()

def test_routing_endpoint(server, tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    d = get(server + '/api/routing?case=synthetic_4node&top=3')
    s = d['suggestions']
    assert 0 < len(s) <= 3 and {'from_bus', 'to_bus', 'names', 'km', 'score', 'reasons', 'reactance'} <= set(s[0])
    with pytest.raises(urllib.error.HTTPError) as e: get(server + '/api/routing?case=synthetic_4node&top=x')
    assert e.value.code == 400
    assert b'id="sugt"' in urllib.request.urlopen(server + '/').read()

def test_excel_download(server, tmp_path, monkeypatch):
    pytest.importorskip('openpyxl')
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    r = post(server + '/api/run', dict(case='synthetic_4node', years=[2027]))
    resp = urllib.request.urlopen(server + '/api/excel?run=' + r['run'])
    assert 'attachment' in resp.headers['Content-Disposition']
    f = tmp_path / 'x.xlsx'; f.write_bytes(resp.read())
    import openpyxl
    assert openpyxl.load_workbook(f).sheetnames == ['Summary', 'Builds', 'By technology and year', 'Candidates']
    with pytest.raises(urllib.error.HTTPError) as e: get(server + '/api/excel?run=nope')
    assert e.value.code == 400


def test_cost_breakdown_and_sweep(server, tmp_path, monkeypatch):
    import time
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    r = post(server + '/api/run', dict(case='synthetic_4node', years=[2027]))
    assert 'cost_breakdown' in r and (r['cost_breakdown'] is None or r['cost_breakdown']['overnight_capex'] > 0)
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/sweep', dict(case='synthetic_4node', tech='coal', scales=[1]))
    assert e.value.code == 400
    gate = threading.Event()
    import pandas as pd
    monkeypatch.setattr(gui.api, 'sweep', lambda c, t, s: (gate.wait(10), pd.DataFrame([dict(scale=1.0, tech_mw=1.0, total_mw=2.0, total_capex_musd=3.0, total_cost_musd=float('nan'))]))[1])
    assert post(server + '/api/sweep', dict(case='synthetic_4node', tech='solar', scales=[1.0]))['state'] == 'running'
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/sweep', dict(case='synthetic_4node', tech='solar', scales=[1.0]))
    assert e.value.code == 409
    assert get(server + '/api/sweep_status')['state'] == 'running'
    gate.set()
    for _ in range(50):
        d = get(server + '/api/sweep_status')
        if d['state'] != 'running': break
        time.sleep(0.1)
    assert d['state'] == 'done' and d['rows'][0]['total_cost_musd'] is None and d['rows'][0]['total_mw'] == 2.0


def test_cases_dir_is_isolated(tmp_path):
    assert gui.CASES_DIR.resolve().is_relative_to(tmp_path.resolve())

def test_check_table_blocks_run(server, tmp_path):
    import shutil
    d = tmp_path / 'bad'; shutil.copytree(gui.EXAMPLES / 'synthetic_4node', d)
    assert get(server + '/api/check?case=synthetic_4node')['problems'] == []
    f = d / 'candidates_gen.csv'; t = f.read_text(encoding='utf-8').splitlines(); f.write_text('\n'.join([t[0]] + [l.replace('solar', 'sun') for l in t[1:]]) + '\n',encoding='utf-8')
    pr = get(server + '/api/check?case=' + str(d))['problems']
    assert pr and set(pr[0]) >= {'file', 'row', 'column', 'problem', 'fix'}
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/run', dict(case=str(d), years=[2027]))
    assert e.value.code == 400
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/sweep', dict(case=str(d), tech='solar', scales=[1.0]))
    assert e.value.code == 400 and 'problem' in e.value.read().decode()
    assert get(server + '/api/sweep_status')['state'] != 'running'
    page = urllib.request.urlopen(server + '/').read().decode()
    assert 'id="chk" hidden' in page and 'style="display' not in page.split('id="chk"')[1][:40]

def test_compare_plans_panel(server, tmp_path):
    import shutil
    d = tmp_path / 'c'; shutil.copytree(gui.EXAMPLES / 'synthetic_4node', d)
    for n, mw in (('r1', 10), ('r2', 25)):
        (d / 'results' / n).mkdir(parents=True)
        (d / 'results' / n / 'builds.csv').write_text(f'year,kind,name,type,node,MW\n2027,gen,g,solar,1,{mw}\n',encoding='utf-8')
    q = 'case=' + urllib.parse.quote(str(d))
    assert [r['id'] for r in get(server + '/api/runs?' + q)['runs']] == ['dir:r1', 'dir:r2']
    t = get(server + '/api/compare?' + q + '&a=dir:r1&b=dir:r2')
    assert t['columns'] == ['item', 'A', 'B', 'B minus A'] and ['MW built: solar', 10, 25, 15] in t['rows']
    c = urllib.request.urlopen(server + '/api/compare_csv?' + q + '&a=dir:r1&b=dir:r2')
    assert c.headers['Content-Type'].startswith('text/csv') and b'MW built: solar' in c.read()
    for bad in ('dir:../..', 'dir:..', 'dir:/etc', 'dir:r1/../../c'):
        for path in ('/api/compare?', '/api/compare_csv?'):
            with pytest.raises(urllib.error.HTTPError) as e: get(server + path + q + '&a=dir:r1&b=' + urllib.parse.quote(bad))
            assert e.value.code == 400

def test_run_is_saved(tmp_path):
    import shutil
    d = tmp_path / 'mycase'; shutil.copytree(gui.EXAMPLES / 'synthetic_4node', d)
    r = gui.run_case(dict(case=str(d), years=[2027]))
    assert r['saved'] and os.path.dirname(r['out']) == str(d.resolve() / 'results')
    assert os.path.isfile(os.path.join(r['out'], 'builds.csv'))
    assert any(x['id'].startswith('dir:') for x in gui.list_runs(str(d))['runs'])

def test_bundled_run_saved_under_user_area():
    before = sorted(os.listdir(gui.EXAMPLES / 'synthetic_4node'))
    r = gui.run_case(dict(case='synthetic_4node', years=[2027]))
    assert r['saved'] and os.path.dirname(r['out']) == str(gui.CASES_DIR / 'results' / 'synthetic_4node')
    assert os.path.isfile(os.path.join(r['out'], 'builds.csv'))
    assert sorted(os.listdir(gui.EXAMPLES / 'synthetic_4node')) == before
    assert gui.list_runs('synthetic_4node')['runs'][0]['id'].startswith('dir:')


def test_page_accessibility(server):
    from html.parser import HTMLParser
    page = urllib.request.urlopen(server + '/').read().decode()

    class P(HTMLParser):
        def __init__(s):
            super().__init__(); s.ctl = []; s.wrapped = 0; s.fors = set(); s.live = 0
        def handle_starttag(s, t, a):
            a = dict(a)
            if t == 'label':
                s.wrapped += 1
                if a.get('for'): s.fors.add(a['for'])
            if a.get('aria-live'): s.live += 1
            if t in ('input', 'select', 'textarea') and a.get('type') != 'hidden':
                s.ctl.append((a.get('id'), 'aria-label' in a, s.wrapped))
        def handle_endtag(s, t):
            if t == 'label': s.wrapped -= 1
    p = P(); p.feed(page)
    assert p.ctl and p.live
    assert [c[0] for c in p.ctl if not (c[1] or c[2] or c[0] in p.fors)] == []

def test_error_carries_help(server):
    with pytest.raises(urllib.error.HTTPError) as e: post(server + '/api/run', dict(case='nope_case', years=[2027]))
    d = json.load(e.value)
    assert e.value.code == 400 and d['error'] and d['help']

def test_page_has_run_elapsed_status(server):
    page = urllib.request.urlopen(server + '/').read().decode()
    assert 'id="msg" aria-live="polite"' in page
    assert "'Running, '" in page and 'elapsed' in page and "$('run').disabled=true" in page

def test_non_ascii_case_round_trip(tmp_path):
    import shutil
    d = tmp_path / 'c'; shutil.copytree(gui.EXAMPLES / 'synthetic_4node', d)
    (d / 'nodes.csv').write_text('node,name,peak_MW\n1,Zürich–Ost,1\n2,B,1\n3,C,1\n4,D,1\n', encoding='utf-8')
    cfg = json.loads((d / 'case.json').read_text(encoding='utf-8')); cfg['description'] = 'Zürich–Ost test'
    (d / 'case.json').write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
    names = [f['properties']['name'] for f in gui.network(str(d))['buses']['features']]
    assert 'Zürich–Ost' in names


def test_page_narrow_layout(server):
    import re
    h = urllib.request.urlopen(server + '/').read().decode()
    assert '@media (max-width:600px)' in h and 'name="viewport"' in h
    n = len(re.findall(r'<table', h))
    wrapped = len(re.findall(r'<div class="tw" tabindex="0" role="region" aria-label="[^"]+"><table', h))
    assert n and n == wrapped

def test_doctor_endpoint_and_button(server):
    rows = get(server + '/api/doctor')['rows']
    assert rows and {'status', 'check', 'detail', 'hint'} <= set(rows[0])
    page = urllib.request.urlopen(server + '/').read().decode()
    assert 'Check installation' in page and 'Installation check table' in page


def test_page_has_builds_list_and_reduced_motion(server):
    h = urllib.request.urlopen(server + '/').read().decode()
    assert 'id="byl"' in h and 'Builds in this year' in h
    assert 'prefers-reduced-motion: reduce' in h and 'jumpTo' in h and 'flyTo' in h


def test_page_has_map_summary(server):
    h = urllib.request.urlopen(server + '/').read().decode()
    assert 'id="mapsum"' in h and 'aria-live="polite"' in h and 'function mapSummary' in h and 'mapSummary(v,y)' in h


def test_year_slider_accessible_and_play(server):
    h = urllib.request.urlopen(server + '/').read().decode()
    assert 'aria-label="Year shown on map"' in h and 'aria-describedby="yrl"' in h
    assert "setAttribute('aria-valuetext'" in h
    assert '<button id="play" type="button" aria-pressed="false">Play</button>' in h
    assert "'Pause'" in h and 'setInterval' in h and 'playStop();try{' in h
