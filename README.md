# OPEN-PCM Expand

OPEN-PCM Expand finds least-cost builds of new generators, 4-hour batteries and transmission lines for a power system. Builds are co-optimised with hourly operations on 12 representative days (the 15th of each month, weighted by days in the month). It is solved as one linear program with HiGHS by default, using all CPU cores by default. An optional Gurobi backend can be selected when Gurobi is installed and licensed.

It is built on [OPEN-PCM](https://github.com/transitioneconomicsinstitute-commits/open-pcm), which supplies the case reader, calendar and LP builder.

## What is in v0.3.0

Version 0.3.0 adds what a two-stage hydro and transmission study needs. The base features from v0.2.0 follow.

- **Whole hydro projects:** hydro candidates are binary by default (`binary=1`), so a project is built at its full size or not at all. Candidates sharing a `site` are mutually exclusive, which lets one site carry alternative dam heights. Any generator or line can be made binary with the `binary` column. With binaries the problem becomes a MILP, solved by HiGHS with `mip_gap` and `time_limit` options.
- **River cascades and reservoirs:** `hydro_sites.csv` and `inflows.csv` add a monthly water balance per site, cyclic over the year. Turbined water and spill from a site flow to its `downstream` site, so an upstream reservoir raises output of every plant below it. Storage at a site exists only once its `reservoir` candidate is built, in proportion to the MW built. Hydro units convert water to energy with `mwh_per_hm3`.
- **Hydro in the chronological PCM:** `hydro_plan()` solves the water balance on representative days and gives monthly energy per hydro unit. `pcm()` uses that plan, rations each month's energy over the chunks of the month, and carries the energy left from one chunk to the next.
- **Long horizons:** fixed O&M (`fom_usd_kw_yr`), a `tail` of extra years after the last planning year for end effects, retirements (`retire` on existing generators and branches), and build-rate limits (`max_mw_per_year`).
- **Fixed and excluded builds:** `fixed_builds` accepts `{name: MW}` or dated builds `{name: [(year, MW), ...]}`. `exclude` removes candidate types from the decision, for example hydro in Stage 2.
- **Transmission costing:** candidate lines can be costed per km (`km`, `usd_per_km`) instead of per MW. Candidate lines to new buses let the plan connect new hydro sites.
- **Cross-border trade:** `imports.csv` adds priced imports and exports at a node, with an annual energy cap.
- **Representative days:** `rep_days(mode='peak_median')` takes the peak and median day of each month, and `extra_days` adds stress days.
- **Outputs for adequacy checks:** hourly unserved energy and congested line-hours from `pcm()`, and `stress_days()` to pick the days to add back.
- **Two-stage workflow:** `two_stage()` runs Stage 1 (usually zonal, long horizon, hydro decisions), fixes the chosen hydro projects with their years, runs Stage 2 (usually nodal, shorter horizon, transmission and the rest of the fleet), dispatches chosen years hour by hour, adds stress days and re-solves Stage 2. It reports both plans, the MW gap between them and their discounted costs over the Stage 2 years. Stage 2 cost includes the annuities of the fixed hydro, so the two totals compare like for like.
- **Reserve shortfall:** a short system now shows priced reserve shortfall (`reserve_shortfall_usd_mwh`, default VOLL) instead of an infeasible solve.

From v0.2.0:


- **Candidates:** thermal, solar, wind, **4h BESS** (`type=bess`), and transmission lines.
- **BESS and existing storage:** state of charge, round-trip efficiency (`rte`/`efficiency`, split evenly between charging and discharging), optional explicit `initial_mwh`, VOM, and a cyclic SOC on each representative day. Existing storage can be supplied in `storage.csv` or as `generators.csv` rows with `type=bess`/`storage`. Batteries can offer up and down reserves only if they have the stored energy (up) or the empty energy headroom (down) to hold them for `reserve_duration_h`.
- **Reserves (optional):** system-wide up and down requirements set as a fraction of load (`reserve_up_frac_load`, `reserve_down_frac_load` in `case.json`). Thermal plants and BESS can supply them.
- **Multi-year planning:**
  - `expand()`: perfect foresight in one LP. A build pays discounted annuities from the year it is commissioned to the last planning year. Each planning year's operations are weighted by the discount factors of the calendar years it stands for.
  - `expand_rolling()`: myopic steps (for example every 2 years). Each step optimises its own year with the earlier builds fixed, using one annuity against one year of operations. Each year is checkpointed to `builds_<year>.csv`, and a rerun resumes from those files.
- **Scenario-weighted blocks:** `scenarios.csv` lists `basis, name, load_factor, hydro_factor, prob`. Each scenario becomes its own block, weighted by its probability, and builds are shared across scenarios.
- **Built lines become DC lines:** in later years and in the PCM check, a built candidate line gets a DC power-flow equation. Built MW is treated as parallel circuits of the candidate design, so reactance is `x_pu * max_mw / built_MW`. Unbuilt candidates are transport links during expansion.
- **Post-build PCM check:** `pcm()` re-runs chronological dispatch on the chosen builds for the full year in chunks (default 168 h plus 24 h look-ahead). It carries BESS SOC and committed thermal MW from one chunk to the next, uses a linear relaxed unit commitment, and writes optional per-chunk checkpoints.
- **Demand growth:** `growth.csv` (`year, factor`) scales nodal peaks. Without it, the `demand_growth` setting from open-pcm applies.
- **Threads:** HiGHS uses every core available to the process. Override this with `OPEN_PCM_THREADS` or `--threads`.

## N-1 security

`case.json` may include an optional `n1` block:

```json
"n1": {"mode": "preventive", "contingencies": "lean", "monitored": "all",
       "emergency_rating": 1.0, "max_rounds": 6, "tol_mw": 1.0}
```

Only preventive N-1 is supported here; any mode other than `preventive` or `off` raises `ValueError`. With no `n1` block, or `"mode": "off"`, nothing changes. A DC power-flow check and iterative cut loop enforce post-outage flows within `emergency_rating` times the MVA limit, which defaults to 1.0, on every monitored branch for each contingency. `contingencies` is `lean` (also `auto`) for the most-loaded non-radial AC branch at each bus, `full` (also `all`) for every non-radial AC branch, or a list of branch names. `monitored` is `all` AC branches or a list. The check applies in `expand_year()`, `expand()` and every chunk of `pcm()`. During expansion, unbuilt candidate lines remain controllable transport links; once built they are AC lines and are included in the N-1 check on the new topology in `pcm()`. Planned lines to fix before the study go in `branches.csv` with a `cod` year, or in `fixed_builds`.

## Optional Gurobi backend

HiGHS remains the default. Select Gurobi with the environment variable `OPEN_PCM_SOLVER=gurobi` or the LP constructor option `engine.LP(solver='gurobi')` (`highs` or `gurobi`; anything else raises `ValueError`). Gurobi must be installed and licensed; if it is missing or unlicensed the solve raises instead of falling back to HiGHS. The backend uses the same sparse LP columns, bounds, row bounds and binary candidates as HiGHS, translates equality, lower-only, upper-only and ranged rows, and returns row duals in original row order and sign.

For a MILP, Gurobi first solves the integer problem and keeps its original status and gap in `model['report']` / `model['lp'].report` (`mip_status`, `mip_gap`, `mip_obj`). It then fixes the integer candidate variables at the incumbent values and re-solves the continuous LP for dispatch prices. Those duals are conditional on the chosen integer builds (the fixed-integer dispatch LP), not global MIP duals or a value-function envelope. Time/gap inputs are validated (`mip_gap` finite and >= 0; `time_limit` finite and >= 0), and an infeasible or no-incumbent solve is never reported as `Feasible`. Gurobi runs with an empty environment and `OutputFlag=0` set before start to suppress license output; license values are never read or printed.

Gurobi parity tests are gated on the licensed servers:

```
RUN_GUROBI_TESTS=1 python -m pytest -q tests/test_gurobi.py
```

## Not in it (yet)

- No integer unit commitment, and no minimum up/down times (UC is linear relaxed, and only in the PCM check).
- No corrective N-1 actions, and no planning reserve margin or reliability (LOLE) constraint.
- No lead times. `first_year` on a candidate only sets the earliest year it can be built.
- Batteries have a fixed duration (`energy_hours`, default 4). Power and energy are not sized separately.
- Candidate lines are transport links while they are being chosen. Their DC flow is only enforced once built.
- The water balance is monthly. Reservoir levels are not tracked hour by hour inside the PCM, which follows monthly energy from `hydro_plan()`.
- No wheeling charges or reserve sharing between zones.
- Representative days are fixed or peak and median days plus stress days. They are not clustered.

## Install

```
pip install -e ../open-pcm
pip install -e .[test]
```

## Quick start

```
open-pcm-expand demo out    # one command: expands the bundled synthetic example, writes out/builds.csv
open-pcm-expand new mycase     # start a case folder; then: open-pcm-expand check mycase
open-pcm-expand export-to-pcm out pcm_case   # a case open-pcm can dispatch (open-pcm pcm_case OUT --year 2027)
python -m open_pcm_expand examples/synthetic_4node out --year 2027
python -m open_pcm_expand examples/synthetic_4node out --years 2028 2030 2032 --mode rolling --pcm
python -m open_pcm_expand examples/synthetic_4node out --years 2028 2030 2032 --mode foresight --basis stochastic
```

This writes `out/builds.csv` (`year,name,kind,type,MW[,basis]`). With `--pcm` it also writes `pcm_<year>_{price,gen,use,flows,storage}.csv` for the last year.

From Python:

```python
import open_pcm_expand as ge
case = ge.Case('examples/synthetic_4node')
b = ge.expand_rolling(case, ge.rolling_years(2028, 2032), ckpt='ckpt')
res = ge.pcm(case, 2032, ge.cum_builds(b, 2032))
```

Two-stage run on the synthetic cascade:

```
python -m open_pcm_expand two-stage examples/cascade_zonal examples/cascade_nodal out_ts \
    --years1 2032 2037 2042 2052 --years2 2032 2037 2042 2052 --pcm-years 2037 2052 --tail 20 --max-iter 1
```

```python
r = ge.two_stage(ge.Case('examples/cascade_zonal'), ge.Case('examples/cascade_nodal'),
                 years1=[2032, 2037, 2042, 2052, 2062, 2077], years2=[2032, 2037, 2042, 2052],
                 pcm_years=[2037, 2052], tail=20, out='out_ts')
r['fixed_hydro']; r['stage2']; r['pcm_summary']; r['gap']; r['cost1']; r['cost2']
```

This writes `stage1_builds.csv`, `stage2_builds.csv`, `fixed_hydro.csv`, `pcm_summary.csv`, `stage_gap_MW.csv`, `stage_gap_cost.csv` and `pcm_<year>_*.csv`.

## Use from Python

```python
import open_pcm_expand

r = open_pcm_expand.run("my_case", years=[2027, 2028], out="plan")
print(r.summary())            # number of builds, MW, years
for b in r.builds:            # list of dicts, one per build
    print(b)
r.to_pcm("plan_case")         # writes a case that open-pcm can run
# then: open_pcm.run_case("plan_case", year=2028)
```

`run` uses the same expansion calls as the command line. `years` may be one year or a list.

## Map interface

`open-pcm-expand gui` (or `open-pcm-expand-gui`) starts a local page at http://127.0.0.1:8761/ (loopback only, stdlib server, one HTML file). Pick a case folder (default: the bundled example) or paste an absolute path, optionally enter years, and press Run. The map shows buses, existing lines, built generators (sized by MW, coloured by technology) and new lines (dashed). A year slider shows the cumulative builds up to that year, with a builds table and a capex chart beside the map, and an "Export to open-pcm" button writes a case for open-pcm (default folder `~/open_pcm_expand_export/RUN`).

`nodes.csv` takes optional `lat` and `lon` columns (the bundled synthetic example has invented ones). Without them the buses are laid out on a circle and drawn as a plain SVG diagram. MapLibre GL and the light basemap load from a CDN; offline, the page falls back to the same SVG drawing. The page calls `open_pcm_expand.run` and `.to_pcm`.

## Example data

`examples/synthetic_4node` is a **synthetic** four-node system made by `scripts/make_synthetic_case.py` (seed 42). It includes candidate plants, two 4h BESS candidates, two candidate lines, 4 %/yr demand growth and a three-scenario `stochastic` basis. All the numbers are invented for testing and do not describe any real power system. With these inputs the deterministic rolling plan builds solar, wind, CCGT and both lines but no batteries. The stochastic perfect-foresight plan also adds about 62 MW of 4h BESS at node 4 in 2032.

`examples/cascade_zonal` and `examples/cascade_nodal` are a **synthetic** river cascade made by `scripts/make_cascade_case.py`. Three sites sit on one river. The top site carries a 900 hm3 reservoir that exists only if `hydro_top` is built, and the middle site has two exclusive options (70 MW or 110 MW). An existing 60 MW plant sits at the bottom, and HFO and diesel units retire during the horizon. The nodal version has seven buses, two of them new and reachable only by candidate lines costed per km. The numbers are invented and do not describe Liberia or any other real system.

## Case format

Same as OPEN-PCM, plus:

| File | Columns |
|---|---|
| `candidates_gen.csv` | `name`, `node`, `type` (`thermal`, `solar`, `wind`, `bess`, `hydro`), `capex_usd_kw`, `life`, `max_mw`, optional `heat_rate`, `fuel_usd_mmbtu`, `vom`, `profile`, `min_frac`, `start_usd_mw`, `energy_hours`, `rte`, `first_year`, `fom_usd_kw_yr`, `max_mw_per_year`, `binary`, `site`, `mwh_per_hm3`, `fuel`, `co2_t_per_mmbtu` |
| `candidates_lines.csv` | `name`, `from`, `to`, `max_mw`, `x_pu`, `capex_usd_mw` (or `km` and `usd_per_km`), `life`, optional `first_year`, `binary`, `link_type` |
| `generators.csv` extra columns | `site`, `mwh_per_hm3` for hydro, `retire` (first year out of service), `fuel`, `co2_t_per_mmbtu` for thermal; for existing `bess`/`storage` rows `energy_hours` (or `mwh`), `rte` (or `efficiency`), `initial_mwh`, `vom`, `cod`/`retire` |
| `storage.csv` (optional) | `name`, `node`, `mw` (symmetric charge/discharge MW), `mwh` (MWh), optional `efficiency` (roundtrip, default 1), `initial_mwh` (default 0), `vom` (default 0), `cod`, `retire` |
| `fuel_prices.csv` (optional) | `fuel`, `year`, `month` (1-12), `price_per_mmbtu`, `currency` |
| `carbon_prices.csv` (optional) | `year`, `month` (1-12), `price_per_tonne`, `currency` |
| `branches.csv` extra column | `retire`, `link_type` |
| `hydro_sites.csv` (optional) | `site`, `inflow` (column in `inflows.csv`), `downstream`, `storage_hm3`, `min_frac`, `init_frac`, `reservoir` (candidate that creates the storage) |
| `inflows.csv` (with `hydro_sites.csv`) | `month`, then one column of monthly inflow (hm3) per inflow series |
| `imports.csv` (optional) | `name`, `node`, `max_mw`, `price_usd_mwh`, optional `annual_gwh`, `first_year`, `export_max_mw`, `export_price_usd_mwh` |
| `growth.csv` (optional) | `year`, `factor` |
| `scenarios.csv` (optional) | `basis`, `name`, `load_factor`, `hydro_factor`, `prob` (probabilities sum to 1 per basis) |

`link_type` on `branches.csv` and `candidates_lines.csv` is optional and case-insensitive: `ac` (the default when the column is absent or blank) or `dc` / `hvdc`. AC lines keep the DC power-flow angle equation. DC lines are controllable bidirectional links bounded by their capacity; they have no angle equation and do not join AC electrical islands for the reference angle, so an area connected only by DC stays a separate AC island. `x_pu` is ignored for DC links and is reported as NaN in flows results. Existing DC branches still need a positive `x_pu` because the core OPEN-PCM case validator requires one; treat it as a placeholder. DC candidate lines may leave `x_pu` blank. Losses are unchanged: `loss_pct` for existing branches and `line_loss_frac` from `case.json` for candidate lines.

`case.json` options: `reserve_up_frac_load`, `reserve_down_frac_load`, `reserve_duration_h`, `bess_init_soc_frac`, `storage_rte`, `reserve_shortfall_usd_mwh`, `s_base_mva` (default 1, meaning `x_pu` is read directly in MW-per-radian terms), `currency` (default `USD`), `fuel_prices_path`, `carbon_prices_path`.

## Existing storage: generators.csv and storage.csv

Existing storage is included in expansion and chronological PCM dispatch. `storage.csv` uses the OPEN-PCM column names; `generators.csv` rows with `type` `bess` or `storage` are also accepted. Both forms preserve their efficiency convention:

- `mw` is the symmetric charge and discharge power rating in MW; `mwh` (storage.csv) or `energy_hours` (generators.csv, default 4 h, or explicit `mwh`) sets the energy capacity in MWh.
- Round-trip efficiency must lie in `(0,1]`. `storage.csv` follows OPEN-PCM 0.8: `efficiency` is applied on charging and discharge efficiency is 1, so explicit stored MWh retains the core meaning. Existing generator rows and candidates retain the legacy symmetric `sqrt(rte)` convention on charging and discharging. At non-unit efficiency the two forms therefore use different internal SOC conventions; do not copy energy ratings or initial SOC between conventions without conversion. If `rte` is omitted on an existing generator, `case.json` `storage_rte` (default 0.85) is used; storage.csv defaults to 1. If both `rte` and `efficiency` or both `mwh` and `energy_hours` are given they must agree.
- `initial_mwh` is an optional explicit initial energy in MWh, and must lie between zero and the energy capacity. On representative days the storage stays cyclic per segment and initial energy is not used. In chronological blocks (`pcm()`), carried state from the previous chunk always takes precedence and is never reset at a chunk boundary; `initial_mwh` is used only for the first block when no carried state exists. Existing generators.csv rows without `initial_mwh` keep the legacy `bess_init_soc_frac * capacity` chronological default; storage.csv without `initial_mwh` defaults to 0.
- `vom` is money/MWh applied to both charging and discharging, weighted consistently with other operating costs. Existing generator `cod`/`retire` (and optional `cod`/`retire` on storage.csv) determine year eligibility.
- Power and energy capacities must be finite and positive; efficiency must be in `(0,1]`; `initial_mwh` must be finite, nonnegative and within capacity; node ids must exist; names/rows must be valid. Names must be unique across `storage.csv`, existing `generators.csv` rows and candidates, so collisions are rejected rather than double counted.

Unsupported OPEN-PCM advanced storage features are rejected when non-default, never silently ignored: asymmetric `charge_mw`/`discharge_mw` (equal to `mw` is accepted), separate `charge_efficiency`/`discharge_efficiency`, `min_mwh > 0`, `availability_profile`, `standing_loss_per_h > 0`, `cycle_cost_usd_mwh > 0`, `terminal_mwh`, and `terminal_value_usd_mwh`. Zero defaults for `min_mwh`, `standing_loss_per_h` and `cycle_cost_usd_mwh` are accepted. Existing bess candidates keep the candidate schema (`energy_hours`, `rte`); an explicit `initial_mwh` on a candidate is rejected because candidate capacity is endogenous.

## Dated fuel and carbon prices

By default, when no price files are supplied, thermal operating cost is unchanged: `heat_rate * fuel_usd_mmbtu + vom` money/MWh. To give explicit year/month prices, supply `fuel_prices.csv` and/or `carbon_prices.csv` in the case folder (or `fuel_prices_path` / `carbon_prices_path` in `case.json` or the `Case(..., fuel_prices_path=..., carbon_prices_path=...)` keyword arguments). Schema:

- `fuel_prices.csv`: `fuel,year,month,price_per_mmbtu,currency`
- `carbon_prices.csv`: `year,month,price_per_tonne,currency`

Thermal rows in `generators.csv` and `candidates_gen.csv` then name a fuel with `fuel` and give `co2_t_per_mmbtu` (finite, nonnegative; zero is valid for nuclear or hydrogen). When either price file is supplied, every thermal unit used in a block must have both fields. For each block's exact year and calendar month, operating cost is:

`heat_rate * fuel_price + heat_rate * co2_t_per_mmbtu * carbon_price + vom` (money/MWh)

Carbon is applied once; `heat_rate * co2_t_per_mmbtu` is tonnes/MWh. This applies identically to existing, fixed and endogenous candidate thermal units. Every fuel/year and carbon year used must have all 12 months in its table; a missing future year or month is rejected before solving, with no prior-year fallback or interpolation. Duplicate keys, non-finite or negative prices, unknown columns/units, currencies other than USD/EUR, and table currencies that do not exactly match `case.json` `currency` are rejected. There is no implicit FX conversion. All monetary inputs (including legacy columns spelled `*_usd_*` such as `fuel_usd_mmbtu`, and dated price tables) must be in the same declared currency and one declared real-terms money basis; no inflation conversion is applied, so the caller must use a consistent real money basis for all costs.

Set `require_dated_prices: true` in `case.json` for a reference case that requires both paths; then absent fuel or carbon files fail instead of allowing the optional legacy scalar fallback.

## Tests

```
python -m pytest -q            # all tests, about 30 s
python -m pytest -q -m 'not slow'
```
