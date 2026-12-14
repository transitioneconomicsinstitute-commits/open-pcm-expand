"""Optional Gurobi backend for the sparse LP/MILP in engine.LP.

Built directly from engine.LP's sparse arrays (c, lb, ub, rows, I, J, V, integ). HiGHS stays the default;
importing this module never imports or starts Gurobi. Gurobi license values are never read or printed:
the environment is created empty with OutputFlag=0 before start."""
import numpy as np, scipy.sparse as sp

def _status_name(gp, code):
    for nm in ('OPTIMAL','INFEASIBLE','INF_OR_UNBD','UNBOUNDED','TIME_LIMIT','SOLUTION_LIMIT',
               'INTERRUPTED','SUBOPTIMAL','NUMERIC','USER_OBJ_LIMIT','WORK_LIMIT','MEM_LIMIT'):
        v=getattr(gp.GRB,nm,None)
        if v is not None and code==v: return nm
    return str(code)

def _map_status(gp, code, has_solution, mip):
    if code==gp.GRB.OPTIMAL: return 'Optimal'
    if code==gp.GRB.INFEASIBLE: return 'Infeasible'
    if code==gp.GRB.INF_OR_UNBD: return 'Infeasible or unbounded'
    if code==gp.GRB.UNBOUNDED: return 'Unbounded'
    if code==gp.GRB.TIME_LIMIT:
        return 'Feasible' if mip and has_solution else 'Time limit reached'
    if mip and has_solution:
        for nm in ('SOLUTION_LIMIT','INTERRUPTED','SUBOPTIMAL','USER_OBJ_LIMIT','WORK_LIMIT','MEM_LIMIT'):
            v=getattr(gp.GRB,nm,None)
            if v is not None and code==v: return 'Feasible'
    return _status_name(gp,code)

def _method_param(gp, method):
    m=str(method).lower()
    if m in ('ipm','ipx','hipo'): return 2
    if m in ('simplex','dual'): return 1
    if m=='primal': return 0
    raise ValueError('unsupported Gurobi method: '+str(method))

def solve(s, method='ipm', mip_gap=1e-4, time_limit=None):
    try:
        import gurobipy as gp
    except ImportError as e:
        raise RuntimeError('Gurobi solver selected but gurobipy is not installed') from e
    c=np.concatenate(s.c) if s.c else np.zeros(0)
    lb=np.concatenate(s.lb) if s.lb else np.zeros(0)
    ub=np.concatenate(s.ub) if s.ub else np.zeros(0)
    rl=np.concatenate(s.rl) if s.rl else np.zeros(0)
    ru=np.concatenate(s.ru) if s.ru else np.zeros(0)
    n=int(s.n); mrows=int(s.m)
    if len(c)!=n or len(lb)!=n or len(ub)!=n or len(rl)!=mrows or len(ru)!=mrows:
        raise ValueError('inconsistent LP dimensions')
    A=sp.csr_matrix((np.concatenate(s.V) if s.V else np.zeros(0),
                     (np.concatenate(s.I) if s.I else np.zeros(0,dtype=int),
                      np.concatenate(s.J) if s.J else np.zeros(0,dtype=int))),shape=(mrows,n))
    int_lists=list(s.integ)+list(getattr(s,'integer',[]) or [])
    ints=np.unique(np.concatenate(int_lists).astype(int)) if int_lists else np.zeros(0,dtype=int)
    is_mip=len(ints)>0
    vtype=['C']*n
    for j in ints:
        binary=(np.isfinite(lb[j]) and np.isfinite(ub[j]) and lb[j]>=-1e-9 and ub[j]<=1+1e-9)
        vtype[int(j)]='B' if binary else 'I'
    lo_vars=[float(v) if np.isfinite(v) else -gp.GRB.INFINITY for v in lb]
    hi_vars=[float(v) if np.isfinite(v) else gp.GRB.INFINITY for v in ub]

    env=gp.Env(empty=True)
    env.setParam('OutputFlag',0)
    try:
        env.start()
    except Exception:
        env.dispose()
        raise RuntimeError('Gurobi solver selected but Gurobi is unavailable or not licensed') from None
    model=None
    try:
        model=gp.Model(env=env)
        model.setParam('OutputFlag',0)
        model.setParam('Threads',int(s.threads))
        if time_limit is not None: model.setParam('TimeLimit',float(time_limit))
        if is_mip: model.setParam('MIPGap',float(mip_gap))
        vs=model.addMVar(n,lb=lo_vars,ub=hi_vars,obj=c,vtype=np.asarray(vtype))
        # Bulk sparse construction avoids a Python loop over millions of network-hour rows.
        # Split ranged rows and add both shadow prices back to the original row index.
        equal=np.isfinite(rl)&np.isfinite(ru)&(rl==ru)
        groups=[]
        for mask,sense,rhs in ((equal,gp.GRB.EQUAL,rl),
                               (np.isfinite(rl)&~equal,gp.GRB.GREATER_EQUAL,rl),
                               (np.isfinite(ru)&~equal,gp.GRB.LESS_EQUAL,ru)):
            indices=np.flatnonzero(mask)
            if len(indices): groups.append((indices,model.addMConstr(A[indices],vs,sense,rhs[indices])))
        def row_duals():
            dual=np.zeros(mrows)
            for indices,constraints in groups: dual[indices]+=np.asarray(constraints.Pi)
            return dual
        mpar=_method_param(gp,method)
        if not is_mip and mpar is not None:
            model.setParam('Method',mpar)
            if mpar==2: model.setParam('Crossover',1)
        model.optimize()
        code=model.Status
        has_sol=(getattr(model,'SolCount',0) or 0)>0
        if is_mip:
            mip_status=_status_name(gp,code)
            mip_gap=float('nan'); mip_obj=float('nan')
            if has_sol:
                try: mip_gap=float(model.MIPGap)
                except Exception: pass
                try: mip_obj=float(model.ObjVal)
                except Exception: pass
            rep=dict(mip_status=mip_status,mip_gap=mip_gap,mip_obj=mip_obj,solver_status=int(code))
            if not has_sol:
                s.report=rep
                return _map_status(gp,code,False,True),np.zeros(n),np.zeros(mrows)
            xmip=np.asarray(vs.X)
            vs[ints].VType=gp.GRB.CONTINUOUS
            vs[ints].LB=np.round(xmip[ints]); vs[ints].UB=np.round(xmip[ints])
            model.update()
            if mpar is not None:
                model.setParam('Method',mpar)
                if mpar==2: model.setParam('Crossover',1)
            model.optimize()
            lcode=model.Status
            rep['dispatch_status']=_status_name(gp,lcode)
            s.report=rep
            if lcode!=gp.GRB.OPTIMAL:
                has_l=(getattr(model,'SolCount',0) or 0)>0
                x=np.asarray(vs.X) if has_l else np.zeros(n)
                return _map_status(gp,lcode,has_l,False),x,np.zeros(mrows)
            x=np.asarray(vs.X)
            dual=row_duals()
            # Return the original MIP status (Optimal, or Feasible for a gap within the time limit);
            # duals are conditional on the fixed integer builds (not global MIP duals).
            return _map_status(gp,code,True,True),x,dual
        status=_map_status(gp,code,has_sol,False)
        x=np.asarray(vs.X) if has_sol else np.zeros(n)
        dual=np.zeros(mrows)
        if code==gp.GRB.OPTIMAL:
            dual=row_duals()
        s.report=dict(solver_status=int(code),status=_status_name(gp,code))
        return status,x,dual
    finally:
        try:
            if model is not None: model.dispose()
        except Exception: pass
        try: env.dispose()
        except Exception: pass
