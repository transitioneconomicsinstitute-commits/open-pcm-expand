# Changelog


## Unreleased

- `open-pcm-expand new FOLDER [--empty]` starts a case folder and `check CASE` validates one, as in open-pcm.
- `open-pcm-expand export-to-pcm RESULT OUT [--case CASE] [--year Y]` writes an open-pcm case from a run: the base case plus the built generators, batteries (storage.csv) and lines. Python: `open_pcm_expand.export.export_to_pcm`. Runs now record the case folder in `case_path.txt` next to builds.csv.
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
