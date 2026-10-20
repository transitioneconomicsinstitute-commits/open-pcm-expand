"""Command line: python -m gridloom_expand CASE_DIR OUT_DIR --year Y | --years Y1 Y2 ... [--mode foresight|rolling] [--basis B] [--pcm]"""
import argparse, os
from . import Case, expand_year, expand, expand_rolling, pcm, cum_builds

def main():
    a=argparse.ArgumentParser(prog='gridloom-expand')
    a.add_argument('case'); a.add_argument('out'); a.add_argument('--year',type=int); a.add_argument('--years',type=int,nargs='+')
    a.add_argument('--mode',choices=['foresight','rolling'],default='rolling'); a.add_argument('--basis',default='deterministic')
    a.add_argument('--pcm',action='store_true',help='chronological full-year check of the last year on the chosen builds')
    a.add_argument('--threads',type=int,default=None,help='HiGHS threads (default: all cores)')
    A=a.parse_args(); C=Case(A.case); os.makedirs(A.out,exist_ok=True)
    if A.years is None and A.year is None: a.error('give --year or --years')
    if A.years is None:
        b=expand_year(C,A.year,A.basis,threads=A.threads); ys=[A.year]
    elif A.mode=='foresight': b=expand(C,A.years,A.basis,threads=A.threads); ys=A.years
    else: b=expand_rolling(C,A.years,A.basis,ckpt=os.path.join(A.out,'checkpoints'),threads=A.threads); ys=A.years
    b.to_csv(os.path.join(A.out,'builds.csv'),index=False)
    if A.pcm:
        y=ys[-1]; r=pcm(C,y,cum_builds(b,y),ckpt=os.path.join(A.out,'pcm_ckpt'),threads=A.threads)
        for k,v in r.items():
            if k!='state': v.to_csv(os.path.join(A.out,f'pcm_{y}_{k}.csv'),index=False)
    print('done')

if __name__=='__main__':
    main()
