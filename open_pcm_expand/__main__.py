import os
"""Command line:
  python -m open_pcm_expand CASE_DIR OUT_DIR --year Y | --years Y1 Y2 ... [--mode foresight|rolling] [--basis B] [--pcm]
  open-pcm-expand gui [--port N] | new FOLDER [--empty] | check CASE | info CASE [--json] | examples [--json] | examples --copy NAME DEST | export-to-pcm RESULT OUT [--case CASE] [--year Y] | export-results CASE_OR_RESULT [--out F.xlsx] | doctor [--json] | runs [--json] | compare A B [--csv OUT] | dispatch RESULT [--year Y] [--hours N] | site CASE --tech solar|wind|thermal|bess
  python -m open_pcm_expand two-stage STAGE1_CASE STAGE2_CASE OUT_DIR --years1 ... --years2 ... [--pcm-years ...]"""
import argparse, json, os, shlex, subprocess, sys
from .export import export_to_pcm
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

def case_problems(case):
    from open_pcm.case import Case as BaseCase
    from open_pcm.validate import check_case
    from .check import check_expand_files
    try:
        base=BaseCase(case,validate=False); problems=list(check_case(base))
        nodes=None
        try: nodes=set(int(x) for x in base.nodes.node)
        except Exception: pass
        problems+=check_expand_files(case,nodes)
    except Exception as e: problems=[f'case: cannot be read ({e}). Fix: check that the folder holds the open-pcm case files']
    if not problems:
        try: Case(case)
        except Exception as e:
            problems=list(e.problems) if hasattr(e,'problems') else [f'case: invalid case: {e}. Fix: read the message above and correct that file']
    return problems

def case_info(path):
    """Short summary of a case folder, read with the same Case loader the run uses."""
    C=Case(path); g=C.generators; cg=getattr(C,'cand_gen',None); cl=getattr(C,'cand_lines',None)
    years=[int(y) for y in C.growth.index] if getattr(C,'growth',None) is not None else [int(C.cfg['base_year'])]
    by=[{'type':str(t),'count':int(len(d)),'mw':round(float(d.mw.sum()),1)} for t,d in g.groupby('type')] if len(g) else []
    return {'case':str(path),'years':years,'nodes':int(len(C.nodes)),'generators':by,'generators_total':{'count':int(len(g)),'mw':round(float(g.mw.sum()),1)},
        'candidate_generators':0 if cg is None else int(len(cg)),'candidate_lines':0 if cl is None else int(len(cl)),
        'peak_mw':{str(y):round(float(C.peaks(y).sum()),1) for y in years}}

def main_new_check_export(cmd,argv):
    a=argparse.ArgumentParser(prog='open-pcm-expand '+cmd)
    if cmd=='new':
        a.add_argument('folder'); a.add_argument('--empty',action='store_true',help='headers only, instead of a copy of the synthetic example')
        A=a.parse_args(argv); new_case(A.folder,empty=A.empty)
        print(f'created {A.folder}. Edit the CSV files, then: open-pcm-expand check {A.folder}'); return 0
    if cmd=='check':
        a.add_argument('case'); a.add_argument('--json',action='store_true',help='print problems as JSON rows'); A=a.parse_args(argv)
        if not os.path.isdir(A.case): a.error(f'case folder not found: {A.case}')
        problems=case_problems(A.case)
        from open_pcm.validate import format_problems, problem_rows
        if A.json: print(json.dumps(problem_rows(problems),indent=2)); return 1 if problems else 0
        if problems: print(format_problems(problems)); return 1
        print('ok'); return 0
    if cmd=='info':
        a.add_argument('case'); a.add_argument('--json',action='store_true',help='print the summary as JSON'); A=a.parse_args(argv)
        if not os.path.isdir(A.case): a.error(f'case folder not found: {A.case}')
        problems=case_problems(A.case)
        if problems:
            from open_pcm.validate import format_problems
            print(format_problems(problems)); print(f'Fix the problems above, then: open-pcm-expand info {A.case}'); return 1
        i=case_info(A.case)
        if A.json: print(json.dumps(i,indent=2)); return 0
        print(f"Case {i['case']}: ok\nYears: {i['years'][0]}-{i['years'][-1]} ({len(i['years'])} years)\nNodes: {i['nodes']}")
        print('Existing generators: '+f"{i['generators_total']['count']}, {i['generators_total']['mw']:,.0f} MW")
        for r in i['generators']: print(f"  {r['type']}: {r['count']}, {r['mw']:,.0f} MW")
        print(f"Candidate generators: {i['candidate_generators']}\nCandidate lines: {i['candidate_lines']}")
        print('Peak load (MW): '+', '.join(f'{y} {v:,.0f}' for y,v in i['peak_mw'].items())); return 0
    if cmd=='dispatch':
        a.add_argument('result',help='folder with builds.csv from a run'); a.add_argument('--year',type=int); a.add_argument('--hours',type=int,help='dispatch only the first N hours')
        A=a.parse_args(argv)
        from .api import ExpandResult
        import pandas as pd
        f=os.path.join(A.result,'builds.csv'); cp=os.path.join(A.result,'case_path.txt')
        if not os.path.exists(f) or not os.path.exists(cp): a.error(f'{A.result} has no builds.csv and case_path.txt (run open-pcm-expand first)')
        df=pd.read_csv(f); ys=sorted(df['year'].unique()) if 'year' in df and len(df) else [A.year or 0]
        try: r=ExpandResult(df,ys,open(cp,encoding='utf-8').read().strip(),A.result).dispatch(A.year,A.hours)
        except ImportError as e: print(e); return 1
        except (FileNotFoundError,FileExistsError,ValueError) as e: a.error(str(e))
        print(f'mean price {r.mean_price:.2f} USD/MWh, unserved {r.unserved_mwh:,.1f} MWh of {r.load_mwh:,.0f} MWh. Report: {r.report}'); return 0
    if cmd=='export-results':
        a.add_argument('case',help='results folder of a run (builds.csv and case_path.txt)'); a.add_argument('--out',help='workbook path (default: results.xlsx in that folder)')
        A=a.parse_args(argv)
        from .api import ExpandResult
        import pandas as pd
        f=os.path.join(A.case,'builds.csv'); cp=os.path.join(A.case,'case_path.txt')
        if not os.path.exists(f): a.error(f'{A.case} has no builds.csv (run open-pcm-expand first)')
        df=pd.read_csv(f); ys=sorted(int(y) for y in df['year'].unique()) if 'year' in df and len(df) else [0]
        r=ExpandResult(df,ys,open(cp,encoding='utf-8').read().strip() if os.path.exists(cp) else None,A.case)
        try: p=r.to_excel(A.out or os.path.join(A.case,'results.xlsx'))
        except ImportError as e: print(e); return 1
        print(f'wrote {p}'); return 0
    a.add_argument('result',help='folder with builds.csv from a run'); a.add_argument('out')
    a.add_argument('--case',help='base case folder (default: the one recorded by the run)')
    a.add_argument('--year',type=int,help='only builds up to this year')
    A=a.parse_args(argv)
    try: s=export_to_pcm(A.result,A.out,case=A.case,year=A.year)
    except (FileNotFoundError,FileExistsError,ValueError) as e: a.error(str(e))
    print(f"wrote {A.out}: {s['generators']} generators, {s['storage']} storage, {s['lines']} lines"+(f", skipped {s['skipped']}" if s['skipped'] else '')+f". Run: open-pcm {A.out} OUT --year Y")
    return 0

def main_examples(argv):
    import shutil
    from .gui import example_names, EXAMPLES
    a=argparse.ArgumentParser(prog='open-pcm-expand examples')
    a.add_argument('--json',action='store_true',help='print the list as JSON')
    a.add_argument('--copy',nargs=2,metavar=('NAME','DEST'),help='copy one bundled example to a new folder DEST')
    A=a.parse_args(argv)
    if A.copy:
        name,dest=A.copy
        if name not in example_names(): a.error(f'unknown example {name}; choose from: '+', '.join(example_names()))
        if os.path.exists(dest): a.error(f'{dest} already exists')
        shutil.copytree(str(EXAMPLES/name),dest)
        print(f'copied {name} to {dest}. Next: open-pcm-expand check {dest}'); return 0
    rows=[]
    for n in example_names():
        i=case_info(str(EXAMPLES/n)); rows.append({'name':n,'nodes':i['nodes'],'years':i['years'],'path':str(EXAMPLES/n)})
    if A.json: print(json.dumps(rows,indent=2)); return 0
    for r in rows: print(f"{r['name']}: {r['nodes']} nodes, years {', '.join(map(str,r['years']))}\n  {r['path']}")
    return 0

def new_case(folder,empty=False):
    import shutil
    from open_pcm import workbook
    if os.path.exists(folder) and os.listdir(folder): raise SystemExit(f'{folder} already exists and is not empty')
    ex=os.path.join(os.path.dirname(os.path.abspath(__file__)),'examples','synthetic_4node')
    if not empty:
        shutil.copytree(ex,folder,dirs_exist_ok=True)
        rm=os.path.join(folder,'README.md')
        if os.path.exists(rm): os.remove(rm)
    else:
        workbook.new_case(folder,empty=True)
        open(os.path.join(folder,'candidates_gen.csv'),'w',encoding='utf-8',newline='').write('name,node,type,capex_usd_kw,life,max_mw,profile,heat_rate,fuel_usd_mmbtu,vom,energy_hours,rte\n')
        open(os.path.join(folder,'candidates_lines.csv'),'w',encoding='utf-8',newline='').write('name,from,to,max_mw,x_pu,capex_usd_mw,life\n')

def _quote(path):
    """Quote a path for the current shell: double quotes on Windows (cmd, PowerShell), shlex.quote elsewhere."""
    path=str(path)
    return subprocess.list2cmdline([path]) if sys.platform=='win32' else shlex.quote(path)

def next_steps(folder):
    q=_quote(folder)
    return ('\nNext steps:\n'
        f'  Export to Excel:        open-pcm-expand export-results {q}\n'
        f'  Compare with another:   open-pcm-expand compare {q} OTHER_RUN_FOLDER\n'
        f'  Hand to open-pcm:       open-pcm-expand export-to-pcm {q} PCM_CASE_FOLDER\n'
        '                          then: open-pcm PCM_CASE_FOLDER OUT --year Y')

def main():
    try: return _main()
    except Exception as e:
        if os.environ.get('OPEN_PCM_EXPAND_DEBUG'): raise
        from .errors import explain_error
        x=explain_error(e); print(f'error: {x["detail"]}',file=sys.stderr); print(f'Hint: {x["help"]} (set OPEN_PCM_EXPAND_DEBUG=1 for the full traceback)',file=sys.stderr); return 1

def _main():
    if len(sys.argv)>1 and sys.argv[1]=='gui':
        from .gui import main as gui_main; return gui_main(sys.argv[2:])
    if len(sys.argv)>1 and sys.argv[1]=='examples': return main_examples(sys.argv[2:])
    if len(sys.argv)>1 and sys.argv[1] in ('new','check','info','export-to-pcm','dispatch','export-results'): return main_new_check_export(sys.argv[1],sys.argv[2:])
    if len(sys.argv)>1 and sys.argv[1]=='doctor':
        a=argparse.ArgumentParser(prog='open-pcm-expand doctor',description='Check the installation. Exit 0 if no check FAILs, 1 otherwise.')
        a.add_argument('--json',action='store_true',help='print the checks as JSON rows'); A=a.parse_args(sys.argv[2:])
        from .doctor import run_checks, format_checks
        rows=run_checks(); print(json.dumps(rows,indent=2) if A.json else format_checks(rows))
        return 1 if any(r['status']=='FAIL' for r in rows) else 0
    if len(sys.argv)>1 and sys.argv[1]=='runs':
        a=argparse.ArgumentParser(prog='open-pcm-expand runs',description='List saved expansion runs (the same runs the GUI lists): date, case, years, total cost, folder.')
        a.add_argument('--json',action='store_true',help='print the runs as JSON rows'); A=a.parse_args(sys.argv[2:])
        from .gui import saved_runs
        rows=saved_runs()
        if A.json: print(json.dumps(rows,indent=2))
        elif not rows: print('No saved runs yet. Make one with: open-pcm-expand new mycase, then open-pcm-expand mycase out --year 2027 (or run it in the GUI).')
        else:
            for r in rows: print(f"{r['date']}  {r['case']}  years {r['years']}  cost {'n/a' if r['total_cost_musd'] is None else format(r['total_cost_musd'],',.1f')+' MUSD'}  {r['folder']}")
        return 0
    if len(sys.argv)>1 and sys.argv[1]=='site':
        a=argparse.ArgumentParser(prog='open-pcm-expand site',description='Screening heuristic: rank buses for a new unit.')
        a.add_argument('case'); a.add_argument('--tech',required=True,choices=['solar','wind','thermal','bess']); a.add_argument('--top',type=int,default=10)
        a.add_argument('--prices-from',help='open-pcm results folder; adds a mean nodal price term')
        A=a.parse_args(sys.argv[2:])
        if not os.path.isdir(A.case): a.error(f'case folder not found: {A.case}')
        from .siting import rank_buses, mean_nodal_prices
        if A.prices_from and not os.path.isdir(A.prices_from): a.error(f'results folder not found: {A.prices_from}')
        pr=mean_nodal_prices(A.prices_from) if A.prices_from else None
        for i,r in enumerate(rank_buses(Case(A.case),A.tech,prices=pr)[:A.top],1): print(f"{i}. bus {r['bus']} ({r['name']}) score {r['score']:.2f}: {r['reasons']}")
        return 0
    if len(sys.argv)>1 and sys.argv[1]=='compare':
        a=argparse.ArgumentParser(prog='open-pcm-expand compare',description='Compare two expansion runs side by side (B minus A).')
        a.add_argument('a',help='results folder A'); a.add_argument('b',help='results folder B'); a.add_argument('--csv',help='also write the table to this CSV file')
        A=a.parse_args(sys.argv[2:])
        from .api import compare_plans
        try: t=compare_plans(A.a,A.b)
        except FileNotFoundError as e: a.error(str(e))
        print(t.to_string(index=False))
        if A.csv: t.to_csv(A.csv,index=False)
        return 0
    if len(sys.argv)>1 and sys.argv[1]=='sweep':
        a=argparse.ArgumentParser(prog='open-pcm-expand sweep',description='Rerun the expansion with the capex of one technology scaled.')
        a.add_argument('case'); a.add_argument('--tech',required=True); a.add_argument('--scales',type=float,nargs='+',required=True)
        a.add_argument('--year',type=int); a.add_argument('--years',type=int,nargs='+'); a.add_argument('--out'); a.add_argument('--threads',type=int,default=None)
        a.add_argument('--skip-check',action='store_true',help='do not validate the case before solving')
        A=a.parse_args(sys.argv[2:])
        if not A.skip_check and os.path.isdir(A.case):
            problems=case_problems(A.case)
            if problems:
                from open_pcm.validate import format_problems
                print(format_problems(problems)); print('Nothing was solved. Fix the problems above, or pass --skip-check to run anyway.'); return 1
        from .api import sweep
        try: t=sweep(A.case,A.tech,A.scales,A.years or A.year,A.out,threads=A.threads)
        except (FileNotFoundError,ValueError) as e: a.error(str(e))
        print(t.to_string(index=False)); return 0
    if len(sys.argv)>1 and sys.argv[1]=='route':
        a=argparse.ArgumentParser(prog='open-pcm-expand route',description='Screening heuristic: suggest new lines between unconnected buses.')
        a.add_argument('case'); a.add_argument('--top',type=int,default=5)
        A=a.parse_args(sys.argv[2:])
        if not os.path.isdir(A.case): a.error(f'case folder not found: {A.case}')
        from .routing import suggest_lines
        for i,r in enumerate(suggest_lines(Case(A.case),A.top),1): print(f"{i}. {r['names'][0]} -> {r['names'][1]} ({r['from_bus']}-{r['to_bus']}) score {r['score']:.2f}, x {r['reactance']}: {r['reasons']}")
        return 0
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
    a.add_argument('--skip-check',action='store_true',help='do not validate the case before solving')
    A=a.parse_args()
    if not os.path.isdir(A.case): a.error(f'case folder not found: {A.case} (try: open-pcm-expand demo out)')
    if not A.skip_check:
        problems=case_problems(A.case)
        if problems:
            from open_pcm.validate import format_problems
            print(format_problems(problems)); print('Nothing was solved. Fix the problems above, or pass --skip-check to run anyway.'); return 1
    C=Case(A.case); os.makedirs(A.out,exist_ok=True)
    if A.years is None and A.year is None: a.error('give --year or --years')
    if A.years is None:
        b=expand_year(C,A.year,A.basis,threads=A.threads); ys=[A.year]
    elif A.mode=='foresight': b=expand(C,A.years,A.basis,threads=A.threads); ys=A.years
    else: b=expand_rolling(C,A.years,A.basis,ckpt=os.path.join(A.out,'checkpoints'),threads=A.threads); ys=A.years
    b.to_csv(os.path.join(A.out,'builds.csv'),index=False)
    open(os.path.join(A.out,'case_path.txt'),'w',encoding='utf-8').write(os.path.abspath(A.case))
    if A.pcm:
        y=ys[-1]; r=pcm(C,y,cum_builds(b,y),ckpt=os.path.join(A.out,'pcm_ckpt'),threads=A.threads)
        for k,v in r.items():
            if k!='state': v.to_csv(os.path.join(A.out,f'pcm_{y}_{k}.csv'),index=False)
    from .api import format_summary
    print(format_summary(b.to_dict('records'),A.case)); print(f'results: {A.out}')
    print(next_steps(A.out))

if __name__=='__main__':
    sys.exit(main())
