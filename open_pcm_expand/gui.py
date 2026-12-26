"""Local map interface for open-pcm-expand: stdlib HTTP server on 127.0.0.1 and one HTML page (gui_page.html).
JSON endpoints: /api/examples, /api/network?case=, POST /api/run, /api/builds?run=, POST /api/export."""
import argparse, json, math, os, sys, threading, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import pandas as pd
from . import api

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / 'examples'
PAGE = ROOT / 'gui_page.html'
DEFAULT_HOST, DEFAULT_PORT = '127.0.0.1', 8761
MIN_MW = 0.01          # builds below this are solver noise
RUNS = {}              # run id -> api.ExpandResult
_lock = threading.Lock()

def example_names():
    return sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir() and (p / 'case.json').is_file()) if EXAMPLES.is_dir() else []

def resolve_case(name):
    """An example name, or an absolute path of a case folder."""
    if not name or not isinstance(name, str): raise ValueError('choose a case folder')
    p = Path(os.path.expanduser(name))
    if not p.is_absolute():
        p = (EXAMPLES / name)
        if '/' in name or '\\' in name or name in ('.', '..'): raise ValueError('give an example name or an absolute path')
    p = p.resolve()
    if not (p / 'nodes.csv').is_file(): raise ValueError(f'no case folder at {p}')
    return p

def _read(path, name):
    f = Path(path) / name
    return pd.read_csv(f) if f.is_file() else pd.DataFrame()

def bus_positions(nodes):
    """{node: (lon, lat)} and whether they are real coordinates. Without lat/lon the buses are laid out on a circle (unit scale)."""
    ids = [int(n) for n in nodes['node']]
    if {'lat', 'lon'} <= set(nodes.columns) and nodes[['lat', 'lon']].notna().all().all() and len(nodes):
        return {i: (float(r.lon), float(r.lat)) for i, r in zip(ids, nodes.itertuples())}, True
    n = max(len(ids), 1)
    return {i: (math.cos(2 * math.pi * k / n), math.sin(2 * math.pi * k / n)) for k, i in enumerate(ids)}, False

def _feat(geom, **props): return dict(type='Feature', geometry=geom, properties=props)
def _pt(xy): return dict(type='Point', coordinates=list(xy))
def _ln(a, b): return dict(type='LineString', coordinates=[list(a), list(b)])
def _fc(f): return dict(type='FeatureCollection', features=f)

def network(case):
    """GeoJSON of buses and existing lines, plus new-line and generator candidates, for a case folder."""
    p = resolve_case(case)
    nodes = _read(p, 'nodes.csv'); pos, geo = bus_positions(nodes)
    gens = _read(p, 'generators.csv'); br = _read(p, 'branches.csv')
    mw = gens.groupby('node')['mw'].sum().to_dict() if len(gens) else {}
    cfg = json.loads((p / 'case.json').read_text()) if (p / 'case.json').is_file() else {}
    buses = [_feat(_pt(pos[int(r.node)]), id=int(r.node), name=str(getattr(r, 'name', r.node)), peak_MW=float(getattr(r, 'peak_MW', 0) or 0),
                   existing_MW=float(mw.get(int(r.node), 0))) for r in nodes.itertuples()]
    lines = [_feat(_ln(pos[int(r[2])], pos[int(r[3])]), name=str(r[1]), MVA=float(r.MVA), existing=True)
             for r in br.itertuples() if int(r[2]) in pos and int(r[3]) in pos] if len(br) else []
    cl = _read(p, 'candidates_lines.csv')
    cand = [_feat(_ln(pos[int(r.from_)], pos[int(r.to)]), name=str(r.name), max_mw=float(r.max_mw))
            for r in cl.rename(columns={'from': 'from_'}).itertuples() if int(r.from_) in pos and int(r.to) in pos] if len(cl) else []
    return dict(geo=geo, base_year=cfg.get('base_year'), description=cfg.get('description', ''), buses=_fc(buses), lines=_fc(lines), candidate_lines=_fc(cand))

def _costs(case_path, builds): return api.build_costs(str(case_path), builds)

def _summary(rows, years):
    if not rows: return f'No builds chosen for {years[0]}-{years[-1]}.'
    return f"{len(rows)} builds, {sum(r['MW'] for r in rows):,.0f} MW, years {years[0]}-{years[-1]}."

def builds_geojson(result):
    """GeoJSON of built generators (points near their bus, sized by MW) and built lines, each with year, plus capex by year."""
    case = result.case
    nodes = _read(case, 'nodes.csv'); pos, geo = bus_positions(nodes)
    xs = [v[0] for v in pos.values()] or [0]; ys = [v[1] for v in pos.values()] or [0]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-3)
    cg = _read(case, 'candidates_gen.csv'); cl = _read(case, 'candidates_lines.csv')
    node_of = {r.name: int(r.node) for r in cg.itertuples()} if len(cg) else {}
    ends = {r.name: (int(r[2]), int(r[3])) for r in cl.itertuples()} if len(cl) else {}
    bs = [b for b in result.builds if (b.get('MW') or 0) >= MIN_MW]
    cost = _costs(case, result.builds)
    capex = {}
    for b, c in zip(result.builds, cost):
        if (b.get('MW') or 0) >= MIN_MW: capex[int(b['year'])] = capex.get(int(b['year']), 0.0) + c
    slot, gen, lines, rows = {}, [], [], []
    for b in bs:
        y = int(b['year']); row = dict(year=y, name=b['name'], kind=b['kind'], type=b['type'], MW=round(float(b['MW']), 3)); rows.append(row)
        if b['kind'] == 'line' and b['name'] in ends and all(e in pos for e in ends[b['name']]):
            a, c = ends[b['name']]; lines.append(_feat(_ln(pos[a], pos[c]), **row))
        elif b['name'] in node_of and node_of[b['name']] in pos:
            n = node_of[b['name']]; k = slot.get(n, 0); slot[n] = k + 1
            ang = 2 * math.pi * k / 6 + 0.5; r = 0.05 * span
            x, y0 = pos[n]; gen.append(_feat(_pt((x + r * math.cos(ang), y0 + r * math.sin(ang))), node=n, **row))
    return dict(years=result.years, builds=rows, generators=_fc(gen), lines=_fc(lines),
                capex_musd_by_year=[dict(year=y, capex_musd=round(v, 3)) for y, v in sorted(capex.items())], summary=_summary(rows, result.years), out=result.out,
                by_tech=api.build_summary(result.builds, str(case))[0], total=api.build_summary(result.builds, str(case))[1])

def run_case(body):
    p = resolve_case(body.get('case'))
    years = body.get('years') or [None]
    ys = [int(y) for y in (years if isinstance(years, list) else [years]) if y is not None]
    if not ys: ys = None
    r = api.run(str(p), ys, mode=body.get('mode', 'rolling'))
    rid = uuid.uuid4().hex[:10]
    with _lock:
        RUNS[rid] = r
        while len(RUNS) > 8: RUNS.pop(next(iter(RUNS)))
    d = builds_geojson(r); d['run'] = rid; return d

def export_run(body):
    r = RUNS.get(body.get('run'))
    if r is None: raise ValueError('run the case first')
    out = body.get('out') or os.path.join(os.path.expanduser('~'), 'open_pcm_expand_export', str(body['run']))
    if not os.path.isabs(out): raise ValueError('give an absolute output folder')
    s = r.to_pcm(out); s['out'] = out; return s

DISPATCH = {}          # run id -> open-pcm result folder report path

def dispatch_run(body):
    r = RUNS.get(body.get('run'))
    if r is None: raise ValueError('run the case first')
    h = body.get('hours')
    try: d = r.dispatch(body.get('year'), int(h) if h else None)
    except ImportError as e: raise ValueError(str(e))
    DISPATCH[body['run']] = str(d.report)
    return dict(mean_price=d.mean_price, unserved_mwh=d.unserved_mwh, load_mwh=d.load_mwh, report='/report?run=' + body['run'])

class Handler(BaseHTTPRequestHandler):
    server_version = 'open-pcm-expand-gui'
    def log_message(self, fmt, *a): sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % a))
    def _send(self, status, body, ct='application/json; charset=utf-8'):
        d = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(status); self.send_header('Content-Type', ct); self.send_header('Content-Length', str(len(d)))
        self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(d)
    def _guard(self, fn):
        try: self._send(200, json.dumps(fn(), allow_nan=False))
        except (ValueError, KeyError, json.JSONDecodeError, FileExistsError, FileNotFoundError) as e: self._send(400, json.dumps(dict(error=str(e))))
        except Exception:
            import traceback; traceback.print_exc(); self._send(500, json.dumps(dict(error='the request failed; see the server window')))
    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ('/', '/index.html'): return self._send(200, PAGE.read_text(encoding='utf-8'), 'text/html; charset=utf-8')
        if u.path == '/report':
            f = DISPATCH.get(q.get('run'))
            if not f or not os.path.exists(f): return self._send(404, json.dumps(dict(error='no report; dispatch first')))
            return self._send(200, open(f, 'rb').read(), 'text/html; charset=utf-8')
        routes = {'/api/examples': lambda: dict(examples=example_names(), default='synthetic_4node'),
                  '/api/network': lambda: network(q.get('case')),
                  '/api/builds': lambda: builds_geojson(RUNS[q.get('run')]) if q.get('run') in RUNS else (_ for _ in ()).throw(ValueError('unknown run'))}
        if u.path in routes: return self._guard(routes[u.path])
        self._send(404, json.dumps(dict(error='not found')))
    def do_POST(self):
        u = urlparse(self.path)
        def body(): return json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        routes = {'/api/run': run_case, '/api/export': export_run, '/api/dispatch': dispatch_run}
        if u.path in routes: return self._guard(lambda: routes[u.path](body()))
        self._send(404, json.dumps(dict(error='not found')))

def make_server(host=DEFAULT_HOST, port=DEFAULT_PORT):
    if host not in ('127.0.0.1', 'localhost', '::1'): raise ValueError('the map interface binds to the loopback address only')
    return ThreadingHTTPServer((host, port), Handler)

def main(argv=None):
    p = argparse.ArgumentParser(prog='open-pcm-expand-gui', description='Map interface for open-pcm-expand (local, 127.0.0.1 only).')
    p.add_argument('--port', type=int, default=DEFAULT_PORT); p.add_argument('--no-browser', action='store_true')
    a = p.parse_args(argv); url = f'http://127.0.0.1:{a.port}/'
    print(f'open-pcm-expand map interface  {url}  (Ctrl+C to stop)')
    h = make_server(port=a.port)
    if not a.no_browser: threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try: h.serve_forever()
    except KeyboardInterrupt: pass
    finally: h.server_close()
    return 0

if __name__ == '__main__': main()
