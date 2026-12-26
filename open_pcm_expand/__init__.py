"""OPEN-PCM Expand: economic expansion of generators, 4h batteries, hydro projects and transmission, with a
two-stage plan (long-horizon hydro choice, then nodal expansion) and a chronological PCM check."""
from .expand import (Case, rep_days, expand_year, expand, expand_rolling, rolling_years, pcm, cum_builds, dated_builds,
                     hydro_plan, stress_days, cost_breakdown, compare_stages, two_stage, write_two_stage)
from .engine import build, solve, carry_state, extract, default_threads
__version__='0.4.1'
from .api import run, ExpandResult, sweep, compare_plans
