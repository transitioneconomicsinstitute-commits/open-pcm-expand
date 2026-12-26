"""Friendly case check for expand's own files: every problem names file, spreadsheet row (header = row 1),
column and ends with '. Fix: <hint>'. Core open-pcm files are checked by open-pcm itself."""
import os, pandas as pd
from .engine import GEN_TYPES

FILES={ # file -> (required columns, numeric columns that may not be negative)
    'candidates_gen.csv':(['name','node','type','capex_usd_kw','life'],['capex_usd_kw','life','max_mw','fom_usd_kw_yr','vom','heat_rate','fuel_usd_mmbtu','min_frac','first_year','max_mw_per_year','energy_hours']),
    'candidates_lines.csv':(['name','from','to','max_mw','life'],['max_mw','x_pu','capex_usd_mw','life','km','usd_per_km','first_year']),
    'scenarios.csv':(['basis','name','load_factor','hydro_factor','prob'],['load_factor','hydro_factor','prob']),
    'growth.csv':(['year','factor'],['factor']),
}

def _p(f,row,col,msg,fix): return f'{f} row {row}, column {col}: {msg}. Fix: {fix}'

def check_expand_files(path,nodes=None):
    """Problems (strings) in expand's own optional files of case folder `path`. `nodes` = set of known node ids."""
    out=[]
    for f,(req,nonneg) in FILES.items():
        fp=os.path.join(path,f)
        if not os.path.exists(fp): continue
        try: df=pd.read_csv(fp)
        except Exception as e: out.append(f'{f}: cannot be read ({e}). Fix: save it as a plain comma separated CSV with a header row'); continue
        miss=[c for c in req if c not in df.columns]
        if miss:
            out.append(f'{f} is missing column(s): {", ".join(miss)}. Fix: add the column(s) to the header row (row 1) and fill every row'); continue
        for c in nonneg:
            if c not in df.columns: continue
            v=pd.to_numeric(df[c],errors='coerce')
            for i in df.index[df[c].notna()&v.isna()]:
                out.append(_p(f,i+2,c,f'{df[c][i]!r} is not a number','enter a plain number without units or text'))
            for i in df.index[v<0]:
                out.append(_p(f,i+2,c,f'{df[c][i]} is negative','use zero or a positive number'))
        for i,r in df.iterrows():
            row=i+2
            if f=='candidates_gen.csv':
                if r['type'] not in GEN_TYPES: out.append(_p(f,row,'type',f'unknown type {r["type"]!r}','use one of '+', '.join(GEN_TYPES)))
            for c in (('node',) if f=='candidates_gen.csv' else ('from','to') if f=='candidates_lines.csv' else ()):
                n=pd.to_numeric(r[c],errors='coerce')
                if n!=n: out.append(_p(f,row,c,f'{r[c]!r} is not a node id','enter an integer node id from nodes.csv'))
                elif nodes is not None and int(n) not in nodes:
                    out.append(_p(f,row,c,f'node {int(n)} is not in nodes.csv','use a node id listed in nodes.csv or add the node there'))
    return out
