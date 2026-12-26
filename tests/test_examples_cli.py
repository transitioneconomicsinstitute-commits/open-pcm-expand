import json, os, subprocess, sys

def cli(*a): return subprocess.run([sys.executable,'-m','open_pcm_expand',*a],capture_output=True,text=True)

def test_examples_list():
    r=cli('examples'); assert r.returncode==0, r.stderr
    assert 'synthetic_4node: 4 nodes' in r.stdout and 'cascade_nodal' in r.stdout

def test_examples_json():
    r=cli('examples','--json'); assert r.returncode==0, r.stderr
    d={x['name']:x for x in json.loads(r.stdout)}
    assert d['synthetic_4node']['nodes']==4 and d['synthetic_4node']['years'] and os.path.isfile(os.path.join(d['synthetic_4node']['path'],'case.json'))

def test_examples_copy(tmp_path):
    dest=str(tmp_path/'mine'); r=cli('examples','--copy','synthetic_4node',dest); assert r.returncode==0, r.stderr
    assert os.path.isfile(os.path.join(dest,'case.json'))

def test_examples_copy_refuses_existing(tmp_path):
    assert cli('examples','--copy','synthetic_4node',str(tmp_path)).returncode!=0
    assert cli('examples','--copy','nope',str(tmp_path/'x')).returncode!=0
