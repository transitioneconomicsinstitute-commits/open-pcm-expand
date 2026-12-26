import os
from pathlib import Path
import pytest

REAL_CASES = Path(os.path.expanduser('~')) / 'open_pcm_expand_cases'
_BEFORE = set(REAL_CASES.iterdir()) if REAL_CASES.exists() else set()


@pytest.fixture(autouse=True)
def _temp_home(tmp_path, monkeypatch):
    """gui.CASES_DIR is computed at import time, so patch it (and HOME) per test: nothing may touch the real home folder."""
    monkeypatch.setenv('HOME', str(tmp_path)); monkeypatch.setenv('USERPROFILE', str(tmp_path))
    from open_pcm_expand import gui
    monkeypatch.setattr(gui, 'CASES_DIR', tmp_path / 'open_pcm_expand_cases')


def pytest_sessionfinish(session, exitstatus):
    now = set(REAL_CASES.iterdir()) if REAL_CASES.exists() else set()
    if now - _BEFORE:
        session.exitstatus = 1
        print(f'\nERROR: tests created folders in the real {REAL_CASES}: {sorted(p.name for p in now - _BEFORE)}')
