"""Line routing, v0: a screening heuristic, not an optimisation.

suggest_lines(case, top) proposes new lines between bus pairs that have no direct line, using only case data.
Score runs 0 to 1: 0.5 * closeness + 0.5 * imbalance. Closeness is 1 - km / longest candidate (route length from
bus lat/lon, shorter is better). Imbalance is the gap between the two ends in (peak load minus existing capacity),
scaled by the largest gap, so pairing a surplus bus with a deficit bus scores higher. Suggested reactance is
max(0.01, 0.0004 * km) per unit,
where km is the route length (straight line x ROUTE_FACTOR). It ignores costs, limits and the rest of the system."""
import math
import pandas as pd

ROUTE_FACTOR = 1.2   # route length = great-circle km x this, used by suggestions and the Add candidate line form

def _km(la1, lo1, la2, lo2):
    p1, p2 = math.radians(la1), math.radians(la2); dp = p2 - p1; dl = math.radians(lo2 - lo1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))

def suggest_lines(case, top=5):
    """Return up to `top` dicts (from_bus, to_bus, names, km, score, reasons, reactance), best first."""
    n = case.nodes.reset_index(drop=True); b = case.branches; g = case.generators
    if not {'lat', 'lon'} <= set(n.columns) or n[['lat', 'lon']].isna().any().any():
        raise ValueError('routing needs lat and lon for every bus')
    buses = n['node'].tolist()
    names = dict(zip(buses, n['name'].tolist() if 'name' in n.columns else [str(x) for x in buses]))
    pos = {r.node: (float(r.lat), float(r.lon)) for r in n.itertuples()}
    load = pd.Series(n['peak_MW'].astype(float).values, index=buses)
    cap = g.groupby('node')['mw'].sum().reindex(buses).fillna(0.0)
    net = load - cap  # positive = deficit
    linked = {frozenset((r['from'], r['to'])) for _, r in b.iterrows()}
    cands = []
    for i, u in enumerate(buses):
        for v in buses[i + 1:]:
            if frozenset((u, v)) in linked: continue
            cands.append((u, v, _km(*pos[u], *pos[v]) * ROUTE_FACTOR, abs(net[u] - net[v])))
    if not cands: return []
    kmax = max(c[2] for c in cands) or 1.0; gmax = max(c[3] for c in cands) or 1.0
    out = []
    for u, v, km, gap in cands:
        s = 0.5 * (1 - km / kmax) + 0.5 * (gap / gmax)
        a, c = (u, v) if net[u] <= net[v] else (v, u)  # from the surplus end to the deficit end
        why = f'{km:.0f} km; {names[a]} net {net[a]:+.0f} MW vs {names[c]} net {net[c]:+.0f} MW (gap {gap:.0f} MW)'
        out.append(dict(from_bus=a, to_bus=c, names=(names[a], names[c]), km=round(km, 1), score=round(float(s), 4),
                        reasons=why, reactance=round(max(0.01, 0.0004 * km), 4)))
    return sorted(out, key=lambda d: -d['score'])[:top]
