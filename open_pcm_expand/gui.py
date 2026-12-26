"""Local map interface for open-pcm-expand: stdlib HTTP server on 127.0.0.1 and one HTML page (gui_page.html).
JSON endpoints: /api/examples, /api/network?case=, POST /api/run, /api/builds?run=, POST /api/export, POST /api/sweep, GET /api/sweep_status."""
import argparse, datetime, json, math, os, shutil, sys, threading, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import pandas as pd
from . import api
from . import routing as R

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / 'examples'
PAGE = ROOT / 'gui_page.html'
DEFAULT_HOST, DEFAULT_PORT = '127.0.0.1', 8761
CASES_DIR = Path.home() / 'open_pcm_expand_cases'   # user copies of cases live here; bundled examples are never edited
LINE_FACTOR = R.ROUTE_FACTOR   # route length = straight-line km x this (one constant, in routing.py)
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
    cfg = json.loads((p / 'case.json').read_text(encoding='utf-8')) if (p / 'case.json').is_file() else {}
    buses = [_feat(_pt(pos[int(r.node)]), id=int(r.node), name=str(getattr(r, 'name', r.node)), peak_MW=float(getattr(r, 'peak_MW', 0) or 0),
                   existing_MW=float(mw.get(int(r.node), 0))) for r in nodes.itertuples()]
    lines = [_feat(_ln(pos[int(r[2])], pos[int(r[3])]), name=str(r[1]), MVA=float(r.MVA), existing=True)
             for r in br.itertuples() if int(r[2]) in pos and int(r[3]) in pos] if len(br) else []
    cl = _read(p, 'candidates_lines.csv')
    cand = [_feat(_ln(pos[int(r.from_)], pos[int(r.to)]), name=str(r.name), max_mw=float(r.max_mw))
            for r in cl.rename(columns={'from': 'from_'}).itertuples() if int(r.from_) in pos and int(r.to) in pos] if len(cl) else []
    cg = _read(p, 'candidates_gen.csv')
    cands = [dict(kind='gen', name=str(r.name), node=int(r.node), type=str(r.type), max_mw=float(r.max_mw), cost=float(r.capex_usd_kw)) for r in cg.itertuples()] if len(cg) else []
    cands += [dict(kind='line', name=str(r.name), **{'from': int(r.from_), 'to': int(r.to)}, max_mw=float(r.max_mw), cost=float(r.capex_usd_mw)) for r in cl.rename(columns={'from': 'from_'}).itertuples()] if len(cl) else []
    off = lambda xy, k: [xy[0] + (0.012 if geo else 0.03) * (1 + k), xy[1] + (0.012 if geo else 0.03) * (1 + k)]
    seen = {}; cgf = []
    for r in (cg.itertuples() if len(cg) else []):
        k = seen[int(r.node)] = seen.get(int(r.node), -1) + 1
        if int(r.node) in pos: cgf.append(_feat(_pt(off(pos[int(r.node)], k)), name=str(r.name), type=str(r.type), max_mw=float(r.max_mw), user=str(r.name).startswith('user_')))
    for f in cand: f['properties']['user'] = f['properties']['name'].startswith('user_')
    return dict(geo=geo, editable=_managed(p), candidates=cands, candidate_gens=_fc(cgf), defaults=dict(gen=GEN_DEFAULTS, line=LINE_DEFAULTS), base_year=cfg.get('base_year'), description=cfg.get('description', ''), buses=_fc(buses), lines=_fc(lines), candidate_lines=_fc(cand))

GEN_DEFAULTS = dict(life={'solar': 25, 'wind': 25, 'thermal': 30, 'bess': 15}, heat_rate=6.5, fuel_usd_mmbtu=6.0, vom=3.0, energy_hours=4.0, rte=0.85)
LINE_DEFAULTS = dict(route_factor=R.ROUTE_FACTOR, life=40, x_pu_per_km=0.0004, x_pu_min=0.01)

def _opt(body, key, default, top=None):
    """Optional positive finite number (at most top); the default when absent."""
    if body.get(key) is None: return default
    v = _num(body, key)
    if top is not None and v > top: raise ValueError(f'{key} must be at most {top}')
    return v

def siting(case, tech):
    """Buses ranked for a new unit of `tech` (open_pcm_expand.siting.rank_buses)."""
    from . import siting as S
    import open_pcm_expand as P
    return dict(tech=tech, ranking=S.rank_buses(P.Case(str(resolve_case(case))), tech))

def routing(case, top):
    """Line suggestions for a case (open_pcm_expand.routing.suggest_lines)."""
    from . import routing as R
    import open_pcm_expand as P
    try: k = int(top or 5)
    except ValueError: raise ValueError('top must be a whole number')
    if not 1 <= k <= 50: raise ValueError('top must be between 1 and 50')
    out = R.suggest_lines(P.Case(str(resolve_case(case))), k)
    return dict(suggestions=json.loads(json.dumps(out, default=lambda o: o.item() if hasattr(o, 'item') else str(o))))

def _managed(p):
    try: Path(p).resolve().relative_to(CASES_DIR.resolve()); return True
    except ValueError: return False

def _num(body, key, positive=True):
    v = body.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0: raise ValueError(f'{key} must be a finite number above zero')
    return float(v)

def _editable_case(case):
    """The case folder to edit: the case itself when it is already under CASES_DIR, else a fresh copy there (never the original)."""
    p = resolve_case(case)
    if _managed(p): return p
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    dst = CASES_DIR / p.name; k = 1
    while dst.exists(): k += 1; dst = CASES_DIR / f'{p.name}_{k}'
    shutil.copytree(p, dst); return dst

def _node_ids(p): return {int(n) for n in _read(p, 'nodes.csv')['node']}

def _save(p, name, df):
    df.to_csv(p / name, index=False)

def add_candidate(body):
    """Add a candidate generator or line to the user copy of a case; returns the case path in use."""
    kind = body.get('kind')
    if kind not in ('gen', 'line'): raise ValueError('kind must be gen or line')
    p0 = resolve_case(body.get('case')); ids = _node_ids(p0)
    def bus(k):
        v = body.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v not in ids: raise ValueError(f'{k} must be an existing bus id')
        return v
    if kind == 'gen':
        node = bus('node'); tech = body.get('type')
        if tech not in ('solar', 'wind', 'thermal', 'bess'): raise ValueError('type must be solar, wind, thermal or bess')
        mw = _num(body, 'max_mw'); capex = _num(body, 'capex_usd_kw')
        row = dict(node=node, type=tech, capex_usd_kw=capex, life=_opt(body, 'life', GEN_DEFAULTS['life'][tech]), max_mw=mw)
        if tech in ('solar', 'wind'): row['profile'] = tech
        elif tech == 'thermal': row.update(heat_rate=_opt(body, 'heat_rate', 6.5), fuel_usd_mmbtu=_opt(body, 'fuel_usd_mmbtu', 6.0), vom=_opt(body, 'vom', 3.0))
        else: row.update(energy_hours=_opt(body, 'energy_hours', 4.0), rte=_opt(body, 'rte', 0.85, 1.0))
        fname = 'candidates_gen.csv'
    else:
        a, b = bus('from'), bus('to')
        if a == b: raise ValueError('choose two different buses')
        mw = _num(body, 'max_mw'); per = _num(body, 'cost_usd_mw_km')
        pos, geo = bus_positions(_read(p0, 'nodes.csv'))
        km = line_km(pos[a], pos[b], geo)
        row = dict(**{'from': a, 'to': b}, max_mw=mw, x_pu=round(_opt(body, 'x_pu', max(LINE_DEFAULTS['x_pu_min'], LINE_DEFAULTS['x_pu_per_km'] * km)), 5), capex_usd_mw=round(per * km, 2), life=_opt(body, 'life', 40))
        fname = 'candidates_lines.csv'
    p = _editable_case(body.get('case'))
    df = _read(p, fname)
    n = 1 + max([int(str(x).rsplit('_', 1)[-1]) for x in df['name'] if str(x).startswith('user_') and str(x).rsplit('_', 1)[-1].isdigit()] or [0]) if len(df) else 1
    row = dict(name=f"user_{'gen' if kind == 'gen' else 'line'}_{n}", **row)
    _save(p, fname, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    return dict(case=str(p), name=row['name'], length_km=round(km, 1) if kind == 'line' else None)

def delete_candidate(body):
    p = resolve_case(body.get('case'))
    if not _managed(p): raise ValueError('only candidates in your own copy can be deleted')
    for fname in ('candidates_gen.csv', 'candidates_lines.csv'):
        df = _read(p, fname)
        if len(df) and body.get('name') in set(df['name'].astype(str)):
            _save(p, fname, df[df['name'].astype(str) != body['name']]); return dict(case=str(p))
    raise ValueError('no such candidate')

def line_km(a, b, geo):
    """Straight-line km (haversine on lon/lat, else unit-scale distance as km) times LINE_FACTOR."""
    if not geo: return math.dist(a, b) * LINE_FACTOR
    la1, la2 = math.radians(a[1]), math.radians(b[1]); dl = math.radians(b[0] - a[0]); dp = la2 - la1
    h = math.sin(dp / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h)) * LINE_FACTOR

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
                capex_musd_by_year=[dict(year=y, capex_musd=round(v, 3)) for y, v in sorted(capex.items())], summary=_summary(rows, result.years), out=result.out, cost_breakdown=result.cost_breakdown,
                by_tech=api.build_summary(result.builds, str(case))[0], total=api.build_summary(result.builds, str(case))[1])

def case_problems(case):
    """Structured problems (file, row, column, problem, fix) of a case folder; [] when it is fine. Same checks as the check command."""
    from open_pcm.case import Case as BaseCase
    from open_pcm.validate import check_case, problem_rows
    from .check import check_expand_files
    from . import Case
    p = resolve_case(case)
    try:
        base = BaseCase(str(p), validate=False); problems = list(check_case(base)); nodes = None
        try: nodes = set(int(x) for x in base.nodes.node)
        except Exception: pass
        problems += check_expand_files(str(p), nodes)
    except Exception as e: problems = [f'case: cannot be read ({e}). Fix: check that the folder holds the open-pcm case files']
    if not problems:
        try: Case(str(p))
        except Exception as e: problems = list(e.problems) if hasattr(e, 'problems') else [f'case: invalid case: {e}. Fix: read the message above and correct that file']
    return problem_rows(problems)

def results_root(p):
    """Where runs of case folder p are saved: <case>/results when the case is writable and not a bundled example, else CASES_DIR/results/<case name>."""
    p = Path(p).resolve()
    try: p.relative_to(EXAMPLES.resolve()); bundled = True
    except ValueError: bundled = False
    if not bundled and os.access(p, os.W_OK): return p / 'results'
    return CASES_DIR / 'results' / p.name

def _new_run_folder(p):
    """A fresh <results root>/<YYYYmmdd-HHMMSS> folder, or None when it cannot be created (the run then goes to a temporary folder)."""
    root = results_root(p); name = datetime.datetime.now().strftime('%Y%m%d-%H%M%S'); d = root / name; k = 1
    while d.exists(): k += 1; d = root / f'{name}_{k}'
    try: d.mkdir(parents=True); return d
    except OSError: return None

def run_case(body):
    p = resolve_case(body.get('case'))
    n = len(case_problems(body.get('case')))
    if n: raise ValueError(f'the case has {n} problem(s); fix them (see the table) and open it again before running')
    years = body.get('years') or [None]
    ys = [int(y) for y in (years if isinstance(years, list) else [years]) if y is not None]
    if not ys: ys = None
    out = _new_run_folder(p)
    r = api.run(str(p), ys, out=out, mode=body.get('mode', 'rolling'))
    rid = uuid.uuid4().hex[:10]
    with _lock:
        RUNS[rid] = r
        while len(RUNS) > 8: RUNS.pop(next(iter(RUNS)))
    d = builds_geojson(r); d['run'] = rid; d['saved'] = out is not None; return d

def export_run(body):
    r = RUNS.get(body.get('run'))
    if r is None: raise ValueError('run the case first')
    out = body.get('out') or os.path.join(os.path.expanduser('~'), 'open_pcm_expand_export', str(body['run']))
    if not os.path.isabs(out): raise ValueError('give an absolute output folder')
    s = r.to_pcm(out); s['out'] = out; return s

def list_runs(case):
    """Saved runs of a case: folders with builds.csv under <case>/results, plus this session's runs of the case. id -> label."""
    p = resolve_case(case); out = []
    root = results_root(p)
    if root.is_dir(): out += [dict(id='dir:' + d.name, label=d.name) for d in sorted(root.iterdir()) if (d / 'builds.csv').is_file()]
    saved = {str(d.resolve()) for d in root.iterdir()} if root.is_dir() else set()
    with _lock: out += [dict(id='run:' + k, label='this session: ' + k) for k, r in RUNS.items()
                        if r.case and Path(r.case).resolve() == p and not (r.out and str(Path(r.out).resolve()) in saved)]
    return dict(runs=out)

def saved_runs():
    """Every saved run of the user's cases (CASES_DIR) and of cases that left runs under CASES_DIR/results, newest first, for `open-pcm-expand runs`.
    Rows: date, case, years, total_cost_musd, folder. Uses list_runs and results_root for what counts as a run."""
    cases = {}
    if CASES_DIR.is_dir():
        for d in CASES_DIR.iterdir():
            if (d / 'nodes.csv').is_file(): cases[d.resolve()] = 1
        for f in CASES_DIR.glob('results/*/*/case_path.txt'):
            try: q = Path(f.read_text(encoding='utf-8').strip()).resolve()
            except OSError: continue
            if (q / 'nodes.csv').is_file(): cases[q] = 1
    rows = []
    for p in cases:
        root = results_root(p)
        for r in list_runs(str(p))['runs']:
            if not r['id'].startswith('dir:'): continue
            d = root / r['label']
            try: when = datetime.datetime.strptime(r['label'][:15], '%Y%m%d-%H%M%S')
            except ValueError: when = datetime.datetime.fromtimestamp(d.stat().st_mtime)
            try: ys = pd.read_csv(d / 'builds.csv', encoding='utf-8')['year'].dropna().astype(int)
            except Exception: ys = []
            yrs = '-' if len(ys) == 0 else (str(ys.min()) if ys.min() == ys.max() else f'{ys.min()}-{ys.max()}')
            try: cost = round(json.loads((d / 'cost.json').read_text(encoding='utf-8'))['total'] / 1e6, 3)
            except Exception: cost = None
            rows.append(dict(date=when.strftime('%Y-%m-%d %H:%M:%S'), case=p.name, years=yrs, total_cost_musd=cost, folder=str(d)))
    return sorted(rows, key=lambda x: x['date'], reverse=True)

def _run_folder(case, rid):
    """Folder of a run id. A dir: id is a name under <case>/results and must stay inside it (ValueError if it escapes)."""
    kind, _, name = str(rid or '').partition(':')
    if kind == 'run' and name in RUNS: return RUNS[name].out
    if kind != 'dir' or not name: raise ValueError('choose two runs')
    root = results_root(resolve_case(case)).resolve()
    try: d = (root / name).resolve(); d.relative_to(root)
    except (ValueError, OSError): raise ValueError('run folder is outside the results folder')
    if d == root or not (d / 'builds.csv').is_file(): raise ValueError('no such saved run')
    return str(d)

def compare_runs(case, a, b):
    t = api.compare_plans(_run_folder(case, a), _run_folder(case, b))
    return t.astype(object).where(t.notna(), None)

from .errors import explain_error

SWEEP = dict(state='idle')   # capex sweep: one at a time, run in a background thread

def _sweep_worker(case, tech, scales):
    try:
        df = api.sweep(str(case), tech, scales)
        rows = [{k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in r.items()} for r in df.to_dict('records')]
        res = dict(state='done', tech=tech, rows=rows)
    except Exception as e:
        res = dict(state='error', error=str(e), help=explain_error(e)['help'])
    with _lock: SWEEP.clear(); SWEEP.update(res)

def start_sweep(body):
    p = resolve_case(body.get('case')); tech = body.get('tech')
    n = len(case_problems(body.get('case')))
    if n: raise ValueError(f'the case has {n} problem(s); fix them (see the table) and open it again before running')
    if tech not in ('solar', 'wind', 'thermal', 'bess'): raise ValueError('tech must be solar, wind, thermal or bess')
    sc = body.get('scales')
    if not isinstance(sc, list) or not 1 <= len(sc) <= 10 or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in sc): raise ValueError('scales must be 1 to 10 numbers above zero')
    with _lock:
        if SWEEP.get('state') == 'running': raise Busy('a sweep is already running')
        SWEEP.clear(); SWEEP.update(state='running')
    threading.Thread(target=_sweep_worker, args=(p, tech, [float(x) for x in sc]), daemon=True).start()
    return dict(state='running')

class Busy(Exception): pass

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
    def _send(self, status, body, ct='application/json; charset=utf-8', disp=None):
        d = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(status); self.send_header('Content-Type', ct); self.send_header('Content-Length', str(len(d)))
        self.send_header('Cache-Control', 'no-store')
        if disp: self.send_header('Content-Disposition', disp)
        self.end_headers(); self.wfile.write(d)
    def _guard(self, fn):
        try: self._send(200, json.dumps(fn(), allow_nan=False))
        except Busy as e: self._send(409, json.dumps(dict(error=str(e))))
        except (ValueError, KeyError, json.JSONDecodeError, FileExistsError, FileNotFoundError) as e: self._send(400, json.dumps(dict(error=str(e), help=explain_error(e)['help'])))
        except Exception:
            import traceback; traceback.print_exc(); self._send(500, json.dumps(dict(error='the request failed; see the server window', help=explain_error(sys.exc_info()[1])['help'])))
    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ('/', '/index.html'): return self._send(200, PAGE.read_text(encoding='utf-8'), 'text/html; charset=utf-8')
        if u.path == '/report':
            f = DISPATCH.get(q.get('run'))
            if not f or not os.path.exists(f): return self._send(404, json.dumps(dict(error='no report; dispatch first')))
            return self._send(200, open(f, 'rb').read(), 'text/html; charset=utf-8')
        if u.path == '/api/excel':
            r = RUNS.get(q.get('run'))
            if r is None: return self._send(400, json.dumps(dict(error='run the case first')))
            import tempfile
            try:
                with tempfile.TemporaryDirectory() as t: data = open(r.to_excel(os.path.join(t, 'results.xlsx')), 'rb').read()
            except ImportError as e: return self._send(400, json.dumps(dict(error=str(e))))
            self._send(200, data, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'attachment; filename="open_pcm_expand_results.xlsx"'); return
        if u.path == '/api/compare_csv':
            try: t = compare_runs(q.get('case'), q.get('a'), q.get('b'))
            except (ValueError, KeyError, FileNotFoundError) as e: return self._send(400, json.dumps(dict(error=str(e))))
            return self._send(200, t.to_csv(index=False), 'text/csv; charset=utf-8', 'attachment; filename="compare_plans.csv"')
        if u.path == '/api/sweep_status':
            with _lock: d = dict(SWEEP)
            return self._send(200, json.dumps(d, allow_nan=False))
        routes = {'/api/runs': lambda: list_runs(q.get('case')),
                  '/api/compare': lambda: (lambda t: dict(columns=list(t.columns), rows=t.values.tolist()))(compare_runs(q.get('case'), q.get('a'), q.get('b'))),
                  '/api/examples': lambda: dict(examples=example_names(), default='synthetic_4node'),
                  '/api/doctor': lambda: dict(rows=__import__('open_pcm_expand.doctor', fromlist=['run_checks']).run_checks()),
                  '/api/check': lambda: dict(problems=case_problems(q.get('case'))),
                  '/api/network': lambda: network(q.get('case')),
                  '/api/siting': lambda: siting(q.get('case'), q.get('tech')),
                  '/api/routing': lambda: routing(q.get('case'), q.get('top')),
                  '/api/builds': lambda: builds_geojson(RUNS[q.get('run')]) if q.get('run') in RUNS else (_ for _ in ()).throw(ValueError('unknown run'))}
        if u.path in routes: return self._guard(routes[u.path])
        self._send(404, json.dumps(dict(error='not found')))
    def do_POST(self):
        u = urlparse(self.path)
        def body(): return json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        routes = {'/api/run': run_case, '/api/export': export_run, '/api/dispatch': dispatch_run, '/api/sweep': start_sweep,
                  '/api/candidates/add': add_candidate, '/api/candidates/delete': delete_candidate}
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
