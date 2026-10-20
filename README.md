# Gridloom Expand

Gridloom Expand finds least-cost builds of new generators, 4-hour batteries and transmission lines for a power system. Builds are co-optimised with hourly operations on 12 representative days (the 15th of each month, weighted by days in the month). It is solved as one linear program with HiGHS, using all CPU cores by default.

It is built on [Gridloom Dispatch](https://github.com/transitioneconomicsinstitute-commits/gridloom-dispatch), which supplies the case reader, calendar and LP builder.

## What is in v0.2.0

- **Candidates:** thermal, solar, wind, **4h BESS** (`type=bess`), and transmission lines.
- **BESS:** state of charge, round-trip efficiency (`rte`, split evenly between charging and discharging), and a cyclic SOC on each representative day. Batteries can offer up and down reserves only if they have the stored energy (up) or the empty energy headroom (down) to hold them for `reserve_duration_h`.
- **Reserves (optional):** system-wide up and down requirements set as a fraction of load (`reserve_up_frac_load`, `reserve_down_frac_load` in `case.json`). Thermal plants and BESS can supply them.
- **Multi-year planning:**
  - `expand()`: perfect foresight in one LP. A build pays discounted annuities from the year it is commissioned to the last planning year. Each planning year's operations are weighted by the discount factors of the calendar years it stands for.
  - `expand_rolling()`: myopic steps (for example every 2 years). Each step optimises its own year with the earlier builds fixed, using one annuity against one year of operations. Each year is checkpointed to `builds_<year>.csv`, and a rerun resumes from those files.
- **Scenario-weighted blocks:** `scenarios.csv` lists `basis, name, load_factor, hydro_factor, prob`. Each scenario becomes its own block, weighted by its probability, and builds are shared across scenarios.
- **Built lines become DC lines:** in later years and in the PCM check, a built candidate line gets a DC power-flow equation. Built MW is treated as parallel circuits of the candidate design, so reactance is `x_pu * max_mw / built_MW`. Unbuilt candidates are transport links during expansion.
- **Post-build PCM check:** `pcm()` re-runs chronological dispatch on the chosen builds for the full year in chunks (default 168 h plus 24 h look-ahead). It carries BESS SOC and committed thermal MW from one chunk to the next, uses a linear relaxed unit commitment, and writes optional per-chunk checkpoints.
- **Demand growth:** `growth.csv` (`year, factor`) scales nodal peaks. Without it, the `demand_growth` setting from gridloom-dispatch applies.
- **Threads:** HiGHS uses every core available to the process. Override this with `GRIDLOOM_THREADS` or `--threads`.

## Not in it (yet)

- No integer unit commitment, and no minimum up/down times (UC is linear relaxed, and only in the PCM check).
- No N-1 or other security constraints, and no planning reserve margin or reliability (LOLE) constraint.
- No retirements, lead times or build-rate limits. `first_year` on a candidate only sets the earliest year it can be built.
- Batteries have a fixed duration (`energy_hours`, default 4). Power and energy are not sized separately.
- Candidate lines are transport links while they are being chosen. Their DC flow is only enforced once built.
- No hydro reservoir chronology across PCM chunks (monthly hydro budgets are applied per window only), and no wheeling charges or reserve sharing between zones.
- The 12 fixed representative days are not clustered or selected.

## Install

```
pip install -e ../gridloom-dispatch
pip install -e .[test]
```

## Quick start

```
python -m gridloom_expand examples/synthetic_4node out --year 2027
python -m gridloom_expand examples/synthetic_4node out --years 2028 2030 2032 --mode rolling --pcm
python -m gridloom_expand examples/synthetic_4node out --years 2028 2030 2032 --mode foresight --basis stochastic
```

This writes `out/builds.csv` (`year,name,kind,type,MW[,basis]`). With `--pcm` it also writes `pcm_<year>_{price,gen,use,flows,storage}.csv` for the last year.

From Python:

```python
import gridloom_expand as ge
case = ge.Case('examples/synthetic_4node')
b = ge.expand_rolling(case, ge.rolling_years(2028, 2032), ckpt='ckpt')
res = ge.pcm(case, 2032, ge.cum_builds(b, 2032))
```

## Example data

`examples/synthetic_4node` is a **synthetic** four-node system made by `scripts/make_synthetic_case.py` (seed 42). It includes candidate plants, two 4h BESS candidates, two candidate lines, 4 %/yr demand growth and a three-scenario `stochastic` basis. All the numbers are invented for testing and do not describe any real power system. With these inputs the deterministic rolling plan builds solar, wind, CCGT and both lines but no batteries. The stochastic perfect-foresight plan also adds about 62 MW of 4h BESS at node 4 in 2032.

## Case format

Same as Gridloom Dispatch, plus:

| File | Columns |
|---|---|
| `candidates_gen.csv` | `name`, `node`, `type` (`thermal`, `solar`, `wind`, `bess`), `capex_usd_kw`, `life`, `max_mw`, optional `heat_rate`, `fuel_usd_mmbtu`, `vom`, `profile`, `min_frac`, `start_usd_mw`, `energy_hours`, `rte`, `first_year` |
| `candidates_lines.csv` | `name`, `from`, `to`, `max_mw`, `x_pu`, `capex_usd_mw`, `life`, optional `first_year` |
| `growth.csv` (optional) | `year`, `factor` |
| `scenarios.csv` (optional) | `basis`, `name`, `load_factor`, `hydro_factor`, `prob` (probabilities sum to 1 per basis) |

`case.json` options: `reserve_up_frac_load`, `reserve_down_frac_load`, `reserve_duration_h`, `bess_init_soc_frac`, `storage_rte`, `s_base_mva` (default 1, meaning `x_pu` is read directly in MW-per-radian terms).

## Tests

```
python -m pytest -q
```
