"""Python API: the same expansion calls as the command line, returning a result object."""
import os, tempfile
from .expand import Case, expand_year, expand, expand_rolling
from .export import export_to_pcm

class ExpandResult:
    """Outcome of an expansion run: builds (list of dicts), years, case path, out folder (builds.csv and case_path.txt)."""
    def __init__(s, df, years, case, out):
        s.df=df; s.builds=df.to_dict('records'); s.years=list(years); s.case=case; s.out=out
    def summary(s):
        if not s.builds: return f'No builds chosen for {s.years[0]}-{s.years[-1]}.'
        mw=sum(b.get('MW',0) or 0 for b in s.builds)
        return f"{len(s.builds)} builds, {mw:,.0f} MW, years {s.years[0]}-{s.years[-1]}. Results: {s.out}"
    def to_pcm(s, out):
        """Write an open-pcm case with the builds applied (see export_to_pcm); returns its summary dict."""
        return export_to_pcm(s.out, os.fspath(out), case=s.case)

def run(case, years=None, out=None, mode='rolling', basis='deterministic', threads=None):
    """case: case folder path or a Case. years: a year or list of years (default: the case base_year + 1).
    Writes builds.csv and case_path.txt into out (default: a temporary folder)."""
    path=case if isinstance(case,str) or hasattr(case,'__fspath__') else None
    if path is not None:
        path=os.fspath(path)
        if not os.path.isdir(path): raise FileNotFoundError(f'case folder not found: {path}')
        C=Case(path)
    else: C=case; path=getattr(case,'path',None) or getattr(case,'dir',None)
    if years is None: years=[C.cfg['base_year']+1]
    ys=[years] if isinstance(years,int) else list(years)
    out=os.fspath(out) if out is not None else tempfile.mkdtemp(prefix='open_pcm_expand_')
    os.makedirs(out,exist_ok=True)
    if len(ys)==1: b=expand_year(C,ys[0],basis,threads=threads,log=lambda *a,**k:None)
    elif mode=='foresight': b=expand(C,ys,basis,threads=threads,log=lambda *a,**k:None)
    else: b=expand_rolling(C,ys,basis,ckpt=os.path.join(out,'checkpoints'),threads=threads,log=lambda *a,**k:None)
    b.to_csv(os.path.join(out,'builds.csv'),index=False)
    if path: open(os.path.join(out,'case_path.txt'),'w').write(os.path.abspath(path))
    return ExpandResult(b,ys,path,out)
