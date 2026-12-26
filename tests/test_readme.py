"""Run the README's fast, offline commands for real (temp HOME, own process) and check the README still shows them."""
import os, subprocess, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
CASE = ROOT / 'open_pcm_expand' / 'examples' / 'synthetic_4node'


def run(cwd, home, *a):
    env = dict(os.environ, HOME=str(home))
    return subprocess.run([sys.executable, '-m', 'open_pcm_expand', *map(str, a)], cwd=cwd, env=env, capture_output=True, text=True)


@pytest.fixture(scope='module')
def work(tmp_path_factory):
    w = tmp_path_factory.mktemp('readme'); (w / 'home').mkdir()
    return w


def ok(work, *a):
    r = run(work, work / 'home', *a)
    assert r.returncode == 0, f'{a}: {r.stdout}\n{r.stderr}'
    return r


def test_readme_check_and_new(work):
    ok(work, 'new', 'mycase')
    assert 'ok' in ok(work, 'check', 'mycase').stdout
    ok(work, 'check', 'mycase', '--json')


def test_readme_run_export_compare(work):
    for o in ('outA', 'outB'):
        ok(work, CASE, o, '--year', 2027)
        assert (work / o).is_dir() and any((work / o).iterdir())
    ok(work, 'export-results', 'outA', '--out', 'outA/results.xlsx')
    assert (work / 'outA' / 'results.xlsx').stat().st_size > 0
    ok(work, 'compare', 'outA', 'outB', '--csv', 'diff.csv')
    assert (work / 'diff.csv').exists()


def test_readme_doctor(work):
    r = ok(work, 'doctor')
    assert 'bundled example' in r.stdout
    ok(work, 'doctor', '--json')


def test_readme_site_and_route(work):
    if not (work / 'mycase').exists(): ok(work, 'new', 'mycase')
    ok(work, 'site', '--tech', 'solar', 'mycase', '--top', 3)
    ok(work, 'route', 'mycase', '--top', 3)


def test_readme_still_shows_commands():
    t = (ROOT / 'README.md').read_text(encoding='utf-8')
    for c in ('open-pcm-expand doctor', 'open-pcm-expand check mycase', 'open-pcm-expand mycase out --year 2027',
              'open-pcm-expand compare outA outB --csv diff.csv',
              'open-pcm-expand site --tech solar mycase --top 3', 'open-pcm-expand route mycase --top 3',
              'open-pcm-expand export-results out --out out/results.xlsx',
              'python -m open_pcm_expand open_pcm_expand/examples/synthetic_4node out --year 2027'):
        assert c in t, c
