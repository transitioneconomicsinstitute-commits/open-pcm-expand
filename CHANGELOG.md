# Changelog


## Unreleased

- A run prints a build summary (MW and capex by technology and year, plus total); the map interface shows the same totals in its side panel.
- README: quick start first, the v0.3.0 and v0.2.0 feature notes moved here.

- `open-pcm-expand new FOLDER [--empty]` starts a case folder and `check CASE` validates one, as in open-pcm.
- `open-pcm-expand export-to-pcm RESULT OUT [--case CASE] [--year Y]` writes an open-pcm case from a run: the base case plus the built generators, batteries (storage.csv) and lines. Python: `open_pcm_expand.export.export_to_pcm`. Runs now record the case folder in `case_path.txt` next to builds.csv.

### Added

- Map interface: candidate markers drawn on the map, editable assumed defaults in the add forms with server-side validation, and markers that scale with zoom.
- Siting ranking and a siting panel on the map (`rank_buses`, `site` CLI), with an optional mean nodal price term from open-pcm dispatch results (`--prices-from`).
- Line suggestions (`suggest_lines`, `route` CLI) with a suggestions panel and a dashed orange map layer.
- Excel export: `ExpandResult.to_excel`, the `export-results` CLI and a Download Excel button.
- Capex sweep: `open_pcm_expand.sweep` and `open-pcm-expand sweep CASE --tech --scales`, plus a capex sensitivity panel in the GUI that runs in the background.
- Cost breakdown after a run (capex, fixed O&M, operations, total system cost) in the summary, sweep, Excel and `cost.json`, with a cost table in the GUI.
- `check --json` for machine-readable results.
- `open-pcm-expand compare A B [--csv OUT]` compares two runs side by side (B minus A).
- GUI: a Compare plans panel, and runs saved to `<case>/results/<timestamp>` (bundled examples: `~/open_pcm_expand_cases/results/<example>/<timestamp>`).

### Changed

- The capital charge is labelled as a present value, with overnight capex shown beside it.
- `check` is friendlier: it names the file, row and column and gives a fix hint for expand's own files.
- Suggested lines and the add-line form use one route length convention (factor 1.2).
- The GUI shows structured case problems as a table on opening a case and blocks Run until they are fixed.

### Fixed

- Stale hints are cleared on line suggestion rows.
- Tests run with a temporary HOME and GUI cases folder, and fail if the real cases folder gains entries.
- Tests also use a temporary home on Windows (`USERPROFILE` as well as `HOME`).
- Errors are shown with a plain-language hint: a "Hint:" line in the CLI and in the GUI. Set `OPEN_PCM_EXPAND_DEBUG=1` to see the full traceback.
- The "Next steps" commands printed after a run are quoted so they paste correctly on Windows.
- The GUI shows elapsed time while a run is going and disables Run until it finishes.
- GUI accessibility: labelled form fields, a live status region, a visible focus outline and a labelled map region.

## 0.4.1

- Hourly import and export prices: `price_profile` and `export_price_profile` in `imports.csv` name columns of `profiles.csv`; a `<column>_<year>` column is used for that year when present. These columns are exempt from the capacity-factor check.
- Economic load shedding in expansion and dispatch (`shed_usd_mwh`, `shed_frac` in `case.json`, as in open-pcm core). Shed energy is counted in `unserved_MWh` and reported separately as `shed_MWh` / `shed_MW`.

## 0.4.0

- Preventive N-1 security for `expand_year()`, `expand()` and `pcm()`, configured by an optional `n1` block in `case.json`.
- Lean contingency sets (most-loaded non-radial AC branch per bus) and full sets (every non-radial AC branch), with monitored branch selection, emergency rating, tolerance and iterative pair rounds.
- Built candidate lines enter the AC topology and the N-1 check in `pcm()`; unbuilt candidate lines stay controllable transport links during expansion.
- Requires open-pcm >= 0.8.2.

## 0.3.0

- Binary candidates (MILP), on by default for hydro, with site exclusivity for alternative projects at one site.
- Monthly cascade water balance from `hydro_sites.csv` and `inflows.csv`, with reservoir storage enabled by a built candidate.
- `hydro_plan()` and monthly hydro budgets carried across PCM chunks.
- Fixed O&M, `tail` years for end effects, retirements, build-rate limits, dated fixed builds and excluded types.
- Candidate lines costed per km. Priced imports and exports with an annual energy cap.
- Peak and median representative days, extra stress days, hourly unserved energy and congestion outputs, `stress_days()`.
- `two_stage()`, `compare_stages()`, `cost_breakdown()` and the `two-stage` CLI command.
- Priced reserve shortfall (`reserve_shortfall_usd_mwh`, default VOLL).
- Synthetic cascade examples (`scripts/make_cascade_case.py`) and tests in `tests/test_two_stage.py`.

## 0.2.0

- BESS candidates, reserves, perfect foresight and rolling expansion, scenario blocks, built lines as DC lines, chunked PCM check.

## 0.3.0 and 0.2.0 feature notes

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

## Unreleased
- `ExpandResult.dispatch()`, `open-pcm-expand dispatch RESULT`, and a "Dispatch in open-pcm" button in the map interface (needs open-pcm).
