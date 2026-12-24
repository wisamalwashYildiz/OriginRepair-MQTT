"""Exact lexicographic optimization with incidence-aware reductions.

Finite static deny-only path model. Independent of Z3.
"""
from itertools import combinations

def _normalize(weights, required, forbidden):
    weights = tuple(tuple(w) for w in weights)
    if any(len(w)!=2 or any(not isinstance(x,int) or x<0 for x in w) for w in weights):
        raise ValueError("cost and rank must be nonnegative integers")
    r=tuple(tuple(frozenset(p) for p in g) for g in required)
    f=tuple(frozenset(p) for p in forbidden)
    for p in [p for g in r for p in g]+list(f):
        if any(not isinstance(i,int) or not 0<=i<len(weights) for i in p):
            raise ValueError("invalid candidate index")
    return weights,r,f

def score(weights, selected):
    return (sum(weights[i][0] for i in selected),len(selected),
            sum(weights[i][1] for i in selected))

def feasible(selected,r,f):
    return all(any(not (p & selected) for p in g) for g in r) and all(p & selected for p in f)

def _minimal(paths):
    out=[]
    for p in sorted(set(paths),key=lambda s:(len(s),tuple(sorted(s)))):
        if not any(q<=p for q in out):
            out.append(p)
    return tuple(out)

def reduce_problem(weights,required,forbidden,*,mode="full"):
    """Candidate elimination sequence, followed by path-clause subsumption.

    Modes: none, baseline (forbidden relevance and single-candidate
    preservation), equivalent (adds equal-incidence replacement),
    full (adds asymmetric dominance and path subsumption).
    """
    if mode not in ("none","baseline","equivalent","full"):
        raise ValueError("invalid mode")
    w,r,f=_normalize(weights,required,forbidden)
    active=set(range(len(w))); log=[]
    if mode!="none":
        for i in sorted(active):
            if not any(i in p for p in f):
                active.remove(i); log.append({"remove":i,"reason":"irrelevant"})
            elif any(g and all(i in p for p in g) for g in r):
                active.remove(i); log.append({"remove":i,"reason":"single_required_cut"})
    if mode in ("equivalent","full"):
        req_paths=[p for g in r for p in g]
        rh={i:frozenset(k for k,p in enumerate(req_paths) if i in p) for i in active}
        fh={i:frozenset(k for k,p in enumerate(f) if i in p) for i in active}
        # Ordered substitutions: equal price/rank ties point toward lower index
        # for equal incidence only. Strict incidence dominance cannot cycle.
        for i in sorted(tuple(active)):
            if i not in active:
                continue
            eligible=[]
            for j in active-{i}:
                eq=(rh[j]==rh[i] and fh[j]==fh[i])
                dom=(rh[j]<=rh[i] and fh[j]>=fh[i])
                if mode=="equivalent" and not eq:
                    continue
                if not dom or w[j]>w[i] or (eq and w[j]==w[i] and j>i):
                    continue
                eligible.append((w[j],j,"equivalent" if eq else "asymmetric_dominance"))
            if eligible:
                _,j,reason=min(eligible)
                active.remove(i);log.append({"remove":i,"replace":j,"reason":reason})
    rr=tuple(tuple(p & active for p in g) for g in r)
    ff=tuple(p & active for p in f)
    if mode=="full":
        rr=tuple(_minimal(g) for g in rr)
        ff=_minimal(ff)
    return active,rr,ff,log

def check_reductions(weights,required,forbidden,active,rr,ff,log,mode):
    """Replay elimination justifications independently; confirm exact projection."""
    w,r,f=_normalize(weights,required,forbidden)
    remaining=set(range(len(w)))
    for event in log:
        i=event["remove"]; reason=event["reason"]
        if i not in remaining:
            return False
        if reason=="irrelevant":
            if any(i in p for p in f): return False
        elif reason=="single_required_cut":
            if not any(g and all(i in p for p in g) for g in r): return False
        elif reason in ("equivalent","asymmetric_dominance"):
            j=event["replace"]
            if j==i or j not in remaining or w[j]>w[i]: return False
            if any(j in p and i not in p for g in r for p in g): return False
            if any(i in p and j not in p for p in f): return False
            same=all((i in p)==(j in p) for p in [p for g in r for p in g]+list(f))
            if (reason=="equivalent")!=same: return False
        else:
            return False
        remaining.remove(i)
    if remaining!=active: return False
    r0=tuple(tuple(p & active for p in g) for g in r);f0=tuple(p & active for p in f)
    if mode!="full": return rr==r0 and ff==f0
    def equivalent_reduced(original, retained):
        return (len(set(retained))==len(retained)
                and set(retained)<=set(original)
                and all(any(q<=p for q in retained) for p in original)
                and all(not any(q<p for q in retained) for p in retained))
    return len(rr)==len(r0) and all(equivalent_reduced(a,b) for a,b in zip(r0,rr)) and equivalent_reduced(f0,ff)

def exact_search(weights,required,forbidden,*,mode="full",max_nodes=1_000_000):
    """Branch on an uncovered forbidden path, not an arbitrary Boolean vector."""
    w,r,f=_normalize(weights,required,forbidden)
    active,rr,ff,log=reduce_problem(w,r,f,mode=mode)
    if not check_reductions(w,r,f,active,rr,ff,log,mode):
        raise AssertionError("invalid reductions")
    best=None; chosen=None; seen=set(); nodes=0
    stack=[frozenset()]
    while stack:
        d=stack.pop()
        if d in seen: continue
        seen.add(d); nodes+=1
        if nodes>max_nodes:
            raise RuntimeError("search budget exceeded; no exact verdict")
        obj=score(w,d)
        if best is not None and obj>=best: continue
        if not all(any(not (p & d) for p in g) for g in rr): continue
        unmet=[p for p in ff if not (p & d)]
        if not unmet:
            best=obj; chosen=d; continue
        p=min(unmet,key=lambda s:(len(s),tuple(sorted(s))))
        # Every feasible extension must add at least one blocker in p.
        for i in reversed(sorted(p,key=lambda i:(w[i],i))):
            stack.append(d|{i})
    if chosen is not None and not feasible(chosen,r,f):
        raise AssertionError("optimal solution does not preserve original constraints")
    return {"status":"sat" if chosen is not None else "unsat",
            "objective":None if best is None else list(best),
            "selected":None if chosen is None else sorted(chosen),
            "candidates_before":len(w),"candidates_after":len(active),
            "paths_before":sum(map(len,r))+len(f),
            "paths_after":sum(map(len,rr))+len(ff),"search_nodes":nodes,
            "reductions":log,"retained_candidates":sorted(active)}

def exhaustive_objective(weights,required,forbidden,*,limit=20):
    """Independent raw-subset objective oracle for bounded cases."""
    w,r,f=_normalize(weights,required,forbidden)
    if len(w)>limit: raise RuntimeError("exhaustive oracle limit exceeded")
    best=None
    for mask in range(1<<len(w)):
        selected={i for i in range(len(w)) if mask & (1<<i)}
        if not all(any(all(i not in selected for i in p) for p in g) for g in r): continue
        if not all(any(i in selected for i in p) for p in f): continue
        obj=(sum(w[i][0] for i in selected),len(selected),sum(w[i][1] for i in selected))
        if best is None or obj<best: best=obj
    return None if best is None else list(best)
