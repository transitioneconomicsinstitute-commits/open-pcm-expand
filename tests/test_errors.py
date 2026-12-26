import pytest
from open_pcm_expand.errors import explain_error, GENERIC
from open_pcm_expand import __main__ as cli

@pytest.mark.parametrize('exc,word', [
    (RuntimeError('Model is infeasible'), 'build plan'),
    ('problem is unbounded', 'no limit'),
    (FileNotFoundError('x.csv'), 'not found'),
    (MemoryError(), 'memory'),
    (RuntimeError('HiGHS hit the time limit'), 'solver'),
    (ValueError('generators.csv row 3: invalid pmax'), 'case inputs'),
])
def test_rules(exc, word):
    r = explain_error(exc)
    assert word in r['help'].lower() and r['detail']

def test_generic():
    assert explain_error(RuntimeError('boom')) == dict(help=GENERIC, detail='boom')

def test_cli_hint(monkeypatch, capsys):
    monkeypatch.setattr(cli, '_main', lambda: (_ for _ in ()).throw(RuntimeError('infeasible')))
    assert cli.main() == 1
    assert 'Hint: No build plan' in capsys.readouterr().err
