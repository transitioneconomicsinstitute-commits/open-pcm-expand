# Changelog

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
