"""Installation checks for `open-pcm-expand doctor`: one row per check with status OK, WARN or FAIL and a fix hint."""
import os, sys, tempfile
from pathlib import Path

def _row(name, status, detail, hint=''):
    return {'check': name, 'status': status, 'detail': detail, 'hint': hint}

def _import(mod):
    __import__(mod); return sys.modules[mod]

def _dist_version(name, default='unknown'):
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return default

def run_checks():
    from . import __version__
    rows=[]
    v=sys.version_info
    rows.append(_row('python', 'OK' if v>=(3,9) else 'FAIL', f'{v.major}.{v.minor}.{v.micro}', '' if v>=(3,9) else 'Install Python 3.9 or newer.'))
    rows.append(_row('open-pcm-expand', 'OK', _dist_version('open-pcm-expand', __version__)))
    try:
        _import('open_pcm')
        rows.append(_row('open-pcm', 'OK', _dist_version('open-pcm')))
    except Exception as e:
        rows.append(_row('open-pcm', 'FAIL', f'{type(e).__name__}: {e}', 'Install it: pip install open-pcm'))
    try:
        h=_import('highspy'); _import('scipy.sparse')
        h.Highs()
        rows.append(_row('solver', 'OK', 'HiGHS (highspy) and scipy available'))
    except Exception as e:
        rows.append(_row('solver', 'FAIL', f'{type(e).__name__}: {e}', 'Reinstall: pip install --upgrade open-pcm'))
    try:
        _import('openpyxl'); rows.append(_row('excel', 'OK', 'openpyxl available'))
    except Exception:
        rows.append(_row('excel', 'WARN', 'openpyxl not installed (Excel export disabled)', 'pip install "open-pcm-expand[excel]"'))
    try:
        _import('open_pcm_expand.gui'); rows.append(_row('gui', 'OK', 'GUI importable'))
    except Exception as e:
        rows.append(_row('gui', 'WARN', f'{type(e).__name__}: {e}', 'Reinstall: pip install --upgrade open-pcm-expand'))
    try:
        root=Path.home()/'open_pcm_expand_cases'; root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root): pass
        rows.append(_row('cases folder', 'OK', f'{root} is writable'))
    except Exception as e:
        rows.append(_row('cases folder', 'FAIL', f'{type(e).__name__}: {e}', 'Make the folder writable or set HOME to a writable folder.'))
    case=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'examples', 'synthetic_4node')
    fix='Reinstall: pip install --force-reinstall open-pcm-expand'
    if not os.path.isdir(case):
        rows.append(_row('bundled example', 'FAIL', f'{case} not found', fix))
    else:
        try:
            from .__main__ import case_problems
            problems=case_problems(case)
            rows.append(_row('bundled example', 'FAIL' if problems else 'OK', f'{len(problems)} problem(s)' if problems else 'passes the check', fix if problems else ''))
        except Exception as e:
            rows.append(_row('bundled example', 'FAIL', f'{type(e).__name__}: {e}', fix))
    return rows

def format_checks(rows):
    return '\n'.join(f"{r['status']:<4}  {r['check']:<16} {r['detail']}"+(f"  -> {r['hint']}" if r['hint'] and r['status']!='OK' else '') for r in rows)
