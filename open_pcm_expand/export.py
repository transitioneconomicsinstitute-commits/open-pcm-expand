"""Write an open-pcm case from an expansion result: the base case plus the units and lines that were built."""
import json, os, shutil
import pandas as pd

CAND_FILES=('candidates_gen.csv','candidates_lines.csv','growth.csv','scenarios.csv')
GEN_COLS=['name','node','type','mw','heat_rate','fuel_usd_mmbtu','vom','profile']

def export_to_pcm(result, out, case=None, year=None):
    """result: folder holding builds.csv (or the csv itself). case: base case folder (default: the one recorded in
    the result folder by a run). year: builds up to and including this year (default: all). Returns a summary dict."""
    rdir=result if os.path.isdir(result) else os.path.dirname(os.path.abspath(result))
    bp=os.path.join(result,'builds.csv') if os.path.isdir(result) else result
    if not os.path.exists(bp): raise FileNotFoundError(f'builds.csv not found in {result}')
    if case is None:
        rec=os.path.join(rdir,'case_path.txt')
        if not os.path.exists(rec): raise ValueError('base case unknown: pass --case CASE')
        case=open(rec,encoding='utf-8').read().strip()
    if not os.path.isdir(case): raise FileNotFoundError(f'base case folder not found: {case}')
    if os.path.exists(out) and os.listdir(out): raise FileExistsError(f'{out} already exists and is not empty')
    b=pd.read_csv(bp)
    if year is not None: b=b[b.year<=year]
    b=b[b.MW>1].groupby(['name','kind','type'],as_index=False).MW.sum()
    shutil.copytree(case,out,dirs_exist_ok=True)
    for f in CAND_FILES:
        p=os.path.join(out,f)
        if os.path.exists(p): os.remove(p)
    cg=pd.read_csv(os.path.join(case,'candidates_gen.csv')).set_index('name') if os.path.exists(os.path.join(case,'candidates_gen.csv')) else pd.DataFrame()
    cl=pd.read_csv(os.path.join(case,'candidates_lines.csv')).set_index('name') if os.path.exists(os.path.join(case,'candidates_lines.csv')) else pd.DataFrame()
    gens,sto,br,skipped=[],[],[],[]
    for r in b.itertuples():
        if r.kind=='line' and r.name in cl.index:
            c=cl.loc[r.name]; br.append(dict(name=r.name,**{'from':int(c['from'])},to=int(c['to']),MVA=round(r.MW,3),x_pu=c['x_pu'],loss_pct=0))
        elif r.kind=='gen' and r.name in cg.index:
            c=cg.loc[r.name]
            if r.type=='bess':
                sto.append(dict(name=r.name,node=int(c['node']),mw=round(r.MW,3),mwh=round(r.MW*float(c['energy_hours']),3),
                                efficiency=c['rte'],initial_mwh=round(r.MW*float(c['energy_hours'])/2,3),vom=0))
            elif r.type in ('thermal','solar','wind'):
                gens.append({k:c.get(k) for k in GEN_COLS if k not in ('name','mw')}|dict(name=r.name,mw=round(r.MW,3)))
            else: skipped.append(r.name)
        else: skipped.append(r.name)
    def add(f,rows,cols=None):
        if not rows: return
        p=os.path.join(out,f); new=pd.DataFrame(rows)
        old=pd.read_csv(p) if os.path.exists(p) else pd.DataFrame(columns=cols or list(new.columns))
        pd.concat([old,new],ignore_index=True)[list(old.columns) if len(old.columns) else list(new.columns)].to_csv(p,index=False)
    add('generators.csv',gens); add('branches.csv',br); add('storage.csv',sto)
    cj=os.path.join(out,'case.json'); c=json.load(open(cj,encoding='utf-8'))
    c['description']=(c.get('description','')+' Expansion result exported by open-pcm-expand.').strip()
    json.dump(c,open(cj,'w',encoding='utf-8'),indent=1)
    return dict(generators=len(gens),storage=len(sto),lines=len(br),skipped=skipped)
