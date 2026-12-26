# OPEN-PCM Expand

OPEN-PCM Expand finds least-cost builds of new generators, 4-hour batteries and transmission lines for a power system. Builds are co-optimised with hourly operations on 12 representative days (the 15th of each month, weighted by days in the month). It is solved as one linear program with HiGHS by default, using all CPU cores by default. An optional Gurobi backend can be selected when Gurobi is installed and licensed.

It is built on [OPEN-PCM](https://github.com/transitioneconomicsinstitute-commits/open-pcm), which supplies the case reader, calendar and LP builder.

## Install

Python 3.9 or later (the commands below were run on 3.12).

```
pip install -e ../open-pcm       # OPEN-PCM core, from a checkout next to this one
pip install -e ".[excel]"        # add ,test for the tests
```

The `excel` extra is only needed for `export-results` and `.to_excel()`.

## Quick start (demo)

```
open-pcm-expand demo out
```

This expands the bundled synthetic four-node case for 2027 and prints the builds by technology. It writes `out/builds.csv` (`year,name,kind,type,MW`) and `out/case_path.txt`. The data are invented. Check the plan with a dispatch run:

```
open-pcm-expand dispatch out --hours 48
```

## Your own case

```
open-pcm-expand new mycase            # copy of the synthetic example to edit (--empty gives headers only)
open-pcm-expand check mycase          # prints "ok" or what is wrong with the files
open-pcm-expand info mycase           # short summary: years, nodes, generators by technology, candidates, peak load; --json for machine output
open-pcm-expand examples            # lists the bundled example cases (name, nodes, years, path); --json for machine output
open-pcm-expand examples --copy NAME DEST   # copies one example to a new folder (refuses if DEST exists)
open-pcm-expand mycase out --year 2027
open-pcm-expand doctor                 # checks the installation; --json for machine output
open-pcm-expand runs                   # lists saved runs (date, case, years, total cost, folder); --json for machine output
open-pcm-expand mycase out --years 2028 2030 2032 --mode rolling --pcm
```

`check CASE --json` prints the problems as JSON rows, each with the file, row, column and a fix hint, for scripts and editors.

If a command fails, the message ends with a plain-language "Hint:" line. Set `OPEN_PCM_EXPAND_DEBUG=1` to print the full traceback. The "Next steps" commands printed after a run are quoted so they also work in Windows shells.

Compare two runs (results folders A and B) side by side, as B minus A, and optionally write the table to a CSV file:

```
open-pcm-expand compare outA outB --csv diff.csv
```

Edit the CSV files in `mycase` (see [Case format](#case-format)). `--mode` is `rolling` or `foresight`, `--basis` picks a scenario basis, `--pcm` adds a chronological full-year check of the last year, and `--threads` limits HiGHS threads.

## Map app tour

```
open-pcm-expand gui            # or open-pcm-expand-gui; --port 8761 by default, --no-browser to skip opening a tab
```

It serves one page at http://127.0.0.1:8761/ on the loopback interface only. The map uses MapLibre with OpenStreetMap tiles loaded from the internet. Offline, or when `nodes.csv` has no `lat` and `lon`, the buses are drawn as a plain SVG diagram.

- Case and run panel: choose a case folder (default the bundled example) or paste an absolute path, enter years and press Run.
- Map: buses, existing lines, built generators (sized by MW, coloured by technology) and new lines (dashed). A year slider shows cumulative builds up to that year.
- Candidate editing: add, change or remove candidate generators and lines from the page before a run.
- Siting panel: ranks buses for a new unit of a chosen technology, using the same heuristic as `site`.
- Line suggestions: proposes lines between unconnected buses, using the same heuristic as `route`.
- Problems table: opening a case checks it, lists any problems (file, row, column, fix) in a table and blocks Run until they are fixed.
- Compare plans panel: pick two saved runs and see their builds and costs side by side (B minus A), as `compare` does.
- Run status: elapsed time is shown while a run is going and Run stays disabled until it finishes. Errors show the same "Hint:" text as the CLI.
- Accessibility: form fields are labelled, status messages are announced as a live region, focus has a visible outline and the map is a labelled region.
- Saved runs: each GUI run is saved to `<case>/results/<timestamp>`. Bundled examples are read-only, so their runs go to `~/open_pcm_expand_cases/results/<example>/<timestamp>`.
- Results: a builds table and a capex chart beside the map, and an "Export to open-pcm" button that writes a case for open-pcm (default folder `~/open_pcm_expand_export/RUN`).

## Screening tools

`site` and `route` are heuristics for a first look. They do not solve the system and do not replace an expansion run.

```
open-pcm-expand site --tech solar mycase --top 3    # --tech: solar, wind, thermal or bess
open-pcm-expand route mycase --top 3
```

`site` ranks buses for a new unit of the chosen technology, with a score and the reasons (capacity factor, local peak load against existing capacity, connected lines). `route` suggests new lines between unconnected buses, with length, reactance and the net position of each end.

## Python API

```python
import open_pcm_expand

r = open_pcm_expand.run("mycase", years=[2027, 2028], out="plan")
print(r.summary())            # e.g. "14 builds, 1,627 MW, years 2027-2028. Results: plan"
for b in r.builds:            # list of dicts: year, name, kind, type, MW, basis
    print(b)
r.dispatch                    # method: chronological dispatch of the builds
r.to_pcm("plan_case")         # a case that open-pcm can run
r.to_excel("plan.xlsx")       # needs the excel extra
```

`run` uses the same expansion calls as the command line. `years` may be one year or a list.

## Export

To open-pcm:

```
open-pcm-expand export-to-pcm out pcm_case          # --case BASE_CASE, --year Y (only builds up to Y)
open-pcm pcm_case OUT --year 2027
```

To Excel:

```
open-pcm-expand export-results out --out out/results.xlsx
```

Without `--out` the workbook is `results.xlsx` in the results folder.

## More runs

```
python -m open_pcm_expand open_pcm_expand/examples/synthetic_4node out --year 2027
python -m open_pcm_expand open_pcm_expand/examples/synthetic_4node out --years 2028 2030 2032 --mode rolling --pcm
python -m open_pcm_expand open_pcm_expand/examples/synthetic_4node out --years 2028 2030 2032 --mode foresight --basis stochastic
```

This writes `out/builds.csv` (`year,name,kind,type,MW[,basis]`). With `--pcm` it also writes `pcm_<year>_{price,gen,use,flows,storage}.csv` for the last year.

From Python:

```python
import open_pcm_expand as ge
case = ge.Case('open_pcm_expand/examples/synthetic_4node')
b = ge.expand_rolling(case, ge.rolling_years(2028, 2032), ckpt='ckpt')
res = ge.pcm(case, 2032, ge.cum_builds(b, 2032))
```

Two-stage run on the synthetic cascade:

```
python -m open_pcm_expand two-stage open_pcm_expand/examples/cascade_zonal open_pcm_expand/examples/cascade_nodal out_ts \
    --years1 2032 2037 2042 2052 --years2 2032 2037 2042 2052 --pcm-years 2037 2052 --tail 20 --max-iter 1
```

```python
r = ge.two_stage(ge.Case('open_pcm_expand/examples/cascade_zonal'), ge.Case('open_pcm_expand/examples/cascade_nodal'),
                 years1=[2032, 2037, 2042, 2052, 2062, 2077], years2=[2032, 2037, 2042, 2052],
                 pcm_years=[2037, 2052], tail=20, out='out_ts')
r['fixed_hydro']; r['stage2']; r['pcm_summary']; r['gap']; r['cost1']; r['cost2']
```

This writes `stage1_builds.csv`, `stage2_builds.csv`, `fixed_hydro.csv`, `pcm_summary.csv`, `stage_gap_MW.csv`, `stage_gap_cost.csv` and `pcm_<year>_*.csv`.


## Features

Generator, 4h battery and line expansion with hydro cascades, reserves, N-1, scenarios and a two-stage workflow. Version history and the full feature notes are in [CHANGELOG.md](CHANGELOG.md).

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

## Example data

`open_pcm_expand/examples/synthetic_4node` is a **synthetic** four-node system made by `scripts/make_synthetic_case.py` (seed 42). It includes candidate plants, two 4h BESS candidates, two candidate lines, 4 %/yr demand growth and a three-scenario `stochastic` basis. All the numbers are invented for testing and do not describe any real power system. With these inputs the deterministic rolling plan builds solar, wind, CCGT and both lines but no batteries. The stochastic perfect-foresight plan also adds about 62 MW of 4h BESS at node 4 in 2032.

`open_pcm_expand/examples/cascade_zonal` and `open_pcm_expand/examples/cascade_nodal` are a **synthetic** river cascade made by `scripts/make_cascade_case.py`. Three sites sit on one river. The top site carries a 900 hm3 reservoir that exists only if `hydro_top` is built, and the middle site has two exclusive options (70 MW or 110 MW). An existing 60 MW plant sits at the bottom, and HFO and diesel units retire during the horizon. The nodal version has seven buses, two of them new and reachable only by candidate lines costed per km. The numbers are invented and do not describe Liberia or any other real system.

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
