"""Generator siting, v0: a screening heuristic, not an optimisation.

rank_buses(case, tech) scores every bus for a new unit of one technology using only data already in the case:
resource quality (mean capacity factor of the profile, solar and wind only), local need (bus peak load minus
existing capacity at the bus, scaled by the largest value in the case) and connectivity (number of connected
lines). Scores run 0 to 1. Use it to shortlist buses before running the expansion; it ignores costs, line limits
and the rest of the system, so it never replaces the expansion model.

Optional price term: pass prices (bus -> mean nodal price, USD/MWh, e.g. from mean_nodal_prices on an open-pcm run
folder) and a fourth score term is added, the min-max normalised mean price (higher scores higher). Weights without
prices are (resource, need, lines) as in WEIGHTS and sum to 1; with prices every weight is scaled by 1 - PRICE_WEIGHT
and the price term gets PRICE_WEIGHT (0.25), so they still sum to 1. Averages only; hourly prices are not used."""
import glob, os
import pandas as pd

TECHS = ('solar', 'wind', 'thermal', 'bess')
WEIGHTS = {'solar': (0.5, 0.3, 0.2), 'wind': (0.5, 0.3, 0.2), 'thermal': (0.0, 0.6, 0.4), 'bess': (0.0, 0.6, 0.4)}  # resource, need, lines

PRICE_WEIGHT = 0.25

def mean_nodal_prices(results_dir):
    """Mean nodal price per bus (USD/MWh) from an open-pcm results folder (prices_hourly_<year>.csv, one column per
    bus). Returns {bus: mean}; with several years the latest file is used."""
    fs = sorted(glob.glob(os.path.join(os.fspath(results_dir), 'prices_hourly_*.csv')))
    if not fs: raise FileNotFoundError(f'no prices_hourly_*.csv in {results_dir}')
    df = pd.read_csv(fs[-1]).drop(columns=['hour'], errors='ignore')
    return {int(c) if str(c).lstrip('-').isdigit() else c: float(v) for c, v in df.mean().items()}

def _norm(x):
    x = pd.Series(x, dtype=float); r = x.max() - x.min()
    return (x - x.min()) / r if r > 0 else x * 0 + 0.5

def rank_buses(case, tech, prices=None):
    """Return a list of dicts (bus, name, score, reasons), best first, for a new `tech` unit.
    prices: optional dict bus -> mean nodal price (USD/MWh); adds a price term (see module doc). Buses missing from it get the lowest price given."""
    if tech not in TECHS: raise ValueError(f'tech must be one of {TECHS}, got {tech!r}')
    n = case.nodes.reset_index(drop=True); b = case.branches; g = case.generators
    buses = n['node'].tolist()
    names = n['name'].tolist() if 'name' in n.columns else [str(x) for x in buses]
    load = pd.Series(n['peak_MW'].astype(float).values, index=buses)
    cap = g.groupby('node')['mw'].sum().reindex(buses).fillna(0.0)
    need = (load - cap).clip(lower=0)
    lines = pd.Series(0, index=buses)
    for col in ('from', 'to'):
        lines = lines.add(b[col].value_counts().reindex(buses).fillna(0), fill_value=0)
    cf = None
    if tech in ('solar', 'wind'):
        gp = g[g.type == tech].groupby('node')['profile'].first() if 'profile' in g.columns else pd.Series(dtype=object)
        cands = case.cand_gen if getattr(case, 'cand_gen', None) is not None else None
        cp = cands[cands.type == tech].groupby('node')['profile'].first() if cands is not None and len(cands) else pd.Series(dtype=object)
        default = tech if tech in case.profiles.columns else None
        vals = {}
        for bus in buses:
            p = cp.get(bus, gp.get(bus, default)); p = default if p is None or p != p else p
            vals[bus] = float(case.profiles[p].mean()) if p in case.profiles.columns else None
        cf = pd.Series(vals)
    wr, wn, wl = WEIGHTS[tech]
    rs = _norm(cf.fillna(cf.min() if cf.notna().any() else 0)) if cf is not None else pd.Series(0.0, index=buses)
    if cf is None: wn, wl = wn / (wn + wl), wl / (wn + wl)
    ns, ls = _norm(need), _norm(lines)
    wp = 0.0; ps = None
    if prices:
        pr = pd.Series({b_: prices.get(b_, prices.get(str(b_))) for b_ in buses}, dtype=float)
        pr = pr.fillna(pr.min() if pr.notna().any() else 0.0); ps = _norm(pr)
        wp = PRICE_WEIGHT; wr, wn, wl = (w * (1 - wp) for w in (wr, wn, wl))
    out = []
    for i, bus in enumerate(buses):
        score = wr * rs[bus] + wn * ns[bus] + wl * ls[bus] + (wp * ps[bus] if ps is not None else 0.0)
        why = []
        if cf is not None and pd.notna(cf[bus]): why.append(f'{tech} capacity factor {cf[bus]:.2f}')
        why.append(f'peak load {load[bus]:.0f} MW vs {cap[bus]:.0f} MW existing (need {need[bus]:.0f} MW)')
        why.append(f'{int(lines[bus])} connected lines')
        if ps is not None: why.append(f'mean nodal price {pr[bus]:.1f} USD/MWh')
        out.append(dict(bus=bus, name=names[i], score=round(float(score), 4), reasons='; '.join(why)))
    return sorted(out, key=lambda d: -d['score'])
