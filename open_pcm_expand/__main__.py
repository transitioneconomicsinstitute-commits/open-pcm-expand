"""Command line:
  python -m open_pcm_expand CASE_DIR OUT_DIR --year Y | --years Y1 Y2 ... [--mode foresight|rolling] [--basis B] [--pcm]
  python -m open_pcm_expand two-stage STAGE1_CASE STAGE2_CASE OUT_DIR --years1 ... --years2 ... [--pcm-years ...]"""
import argparse, os, sys
from . import Case, expand_year, expand, expand_rolling, pcm, cum_builds, two_stage

def main_two_stage(argv):
    a=argparse.ArgumentParser(prog='open-pcm-expand two-stage')
    a.add_argument('case1'); a.add_argument('case2'); a.add_argument('out')
    a.add_argument('--years1',type=int,nargs='+',required=True,help='Stage 1 planning years (hydro decisions)')
    a.add_argument('--years2',type=int,nargs='+',required=True,help='Stage 2 planning years (hydro fixed)')
    a.add_argument('--pcm-years',type=int,nargs='+',default=None,help='years dispatched hour by hour (default: years2)')
    a.add_argument('--basis',default='deterministic'); a.add_argument('--tail',type=int,default=0,help='end-effect years added to the last Stage 1 year')
    a.add_argument('--max-iter',type=int,default=2,help='Stage 2 re-solves with PCM stress days added')
    a.add_argument('--hydro-types',nargs='+',default=['hydro']); a.add_argument('--mip-gap',type=float,default=1e-4)
    a.add_argument('--time-limit',type=float,default=None); a.add_argument('--threads',type=int,default=None)
    A=a.parse_args(argv)
    two_stage(Case(A.case1),Case(A.case2),A.years1,A.years2,A.basis,tuple(A.hydro_types),A.tail,A.pcm_years,A.max_iter,
              threads=A.threads,mip_gap=A.mip_gap,time_limit=A.time_limit,out=A.out)
    print('done')

def main():
    if len(sys.argv)>1 and sys.argv[1]=='two-stage': return main_two_stage(sys.argv[2:])
    if len(sys.argv)>1 and sys.argv[1]=='demo':
        out=sys.argv[2] if len(sys.argv)>2 else 'open_pcm_expand_demo'
        case=os.path.join(os.path.dirname(os.path.abspath(__file__)),'examples','synthetic_4node')
        print('Expanding the bundled synthetic 4-node example (year 2027).')
        sys.argv=['open-pcm-expand',case,out,'--year','2027']
    a=argparse.ArgumentParser(prog='open-pcm-expand')
    a.add_argument('case'); a.add_argument('out'); a.add_argument('--year',type=int); a.add_argument('--years',type=int,nargs='+')
    a.add_argument('--mode',choices=['foresight','rolling'],default='rolling'); a.add_argument('--basis',default='deterministic')
    a.add_argument('--pcm',action='store_true',help='chronological full-year check of the last year on the chosen builds')
    a.add_argument('--threads',type=int,default=None,help='HiGHS threads (default: all cores)')
    A=a.parse_args()
    if not os.path.isdir(A.case): a.error(f'case folder not found: {A.case} (try: open-pcm-expand demo out)')
    C=Case(A.case); os.makedirs(A.out,exist_ok=True)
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
