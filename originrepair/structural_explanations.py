"""Checkable global conflicts, adaptive permission resilience and restoration."""
from itertools import combinations
from .protected_witness import analyze, check_certificate
from .structural_optimum import exact_search

def subsets(items):
    items=tuple(items)
    for n in range(len(items)+1):
        yield from combinations(items,n)

def minima(sets):
    result=[]
    for s in sorted(set(sets),key=lambda x:(len(x),tuple(sorted(x)))):
        if not any(t<=s for t in result): result.append(s)
    return result

def _finite(sites,r,f):
    a=analyze(sites,r,f)
    if not check_certificate(sites,r,f,a): raise AssertionError("invalid witness certificate")
    return a

def _subproblem(r,f,obligations):
    return ([r[i] for kind,i in obligations if kind=="R"],
            [f[i] for kind,i in obligations if kind=="F"])

def conflict_core(sites,r,f):
    """Minimum-cardinality UNSAT obligation subset in the frozen candidate
    universe, with a SAT witness after deletion of each core obligation."""
    full=_finite(sites,r,f)
    if full["status"]=="sat": return None
    obligations=[("R",i) for i in range(len(r))]+[("F",i) for i in range(len(f))]
    if len(obligations)>16: raise RuntimeError("core search bound exceeded")
    checked=0
    for chosen in subsets(obligations):
        rr,ff=_subproblem(r,f,chosen);a=_finite(sites,rr,ff);checked+=1
        if a["status"]=="unsat":
            deletions=[]
            for item in chosen:
                reduced=tuple(x for x in chosen if x!=item)
                rr,ff=_subproblem(r,f,reduced);b=_finite(sites,rr,ff)
                if b["status"]!="sat": raise AssertionError("nonminimal core")
                deletions.append({"removed":list(item),"selected":b["selected"]})
            return {"obligations":[list(x) for x in chosen],"size":len(chosen),
                    "subsets_checked":checked,"unsat_certificate":a,
                    "deletion_witnesses":deletions}
    raise AssertionError("missing infeasible core")

def adaptive_failure(sites,r,f):
    """Minimum number of site permissions whose removal defeats ALL possible
    protected witness choices. None means no forbidden path and baseline SAT.
    Zero means baseline UNSAT. Not a broker-failure model."""
    a=_finite(sites,r,f)
    if a["status"]=="unsat": return {"minimum":0,"failed_sites":[],"layers":[[[]]]}
    if not f: return {"minimum":None,"failed_sites":None,"layers":None}
    frontier=[frozenset()];layers=[[[]]];work=0
    for protected in a["antichain_layers"][-1]:
        # Every fixed witness choice becomes infeasible if some forbidden
        # path loses ALL of its unprotected blocker sites.
        kill=[frozenset(sites[i] for i in p if i not in protected) for p in f]
        work+=len(frontier)*len(kill)
        if work>1_000_000: raise RuntimeError("adaptive failure bound exceeded")
        frontier=minima(x|y for x in frontier for y in kill)
        layers.append([sorted(p) for p in frontier])
    best=frontier[0]
    return {"minimum":len(best),"failed_sites":sorted(best),"layers":layers}

def restore_permissions(sites,r,f,enabled):
    """Minimum previously-disabled site labels to enable, allowing arbitrary
    witness reselection. Exact over the supplied hypothetical site universe."""
    universe=set(sites);enabled=set(enabled)
    if not enabled<=universe: raise ValueError("enabled site outside universe")
    a=_finite(sites,r,f)
    if a["status"]=="unsat": return {"minimum":None,"added_sites":None,"selected":None}
    disabled=sorted(universe-enabled);index={s:i for i,s in enumerate(disabled)}
    best=None;answer=None
    for protected in a["antichain_layers"][-1]:
        needed=[]
        for p in f:
            available={sites[i] for i in p if i not in protected}
            if available & enabled: continue
            needed.append([index[s] for s in sorted(available)])
        sol=exact_search([(1,0)]*len(disabled),[],needed)
        if sol["status"]!="sat": continue
        add=[disabled[i] for i in sol["selected"]]
        key=(len(add),tuple(add),tuple(protected))
        if best is None or key<best:
            best=key
            answer={"minimum":len(add),"added_sites":add,
                    "selected":[i for i,s in enumerate(sites) if s in enabled|set(add) and i not in protected and f]}
    if answer is None: raise AssertionError("restoration missing")
    return answer

def brute_oracle(sites,r,f,enabled):
    """Independent raw candidate-subset universe. Builds obligation satisfaction
    masks and feasible edit-site sets; does not call structural algorithms."""
    if len(sites)>16 or len(r)+len(f)>16: raise RuntimeError("oracle bound exceeded")
    r=[[set(p) for p in g] for g in r];f=[set(p) for p in f]
    n=len(r)+len(f);full=(1<<n)-1; masks=set();feasible_site_sets=set()
    for mask in range(1<<len(sites)):
        selected={i for i in range(len(sites)) if mask&(1<<i)}
        tests=[any(not(p&selected) for p in g) for g in r]+[bool(p&selected) for p in f]
        covered=sum(1<<i for i,x in enumerate(tests) if x)
        masks.add(covered)
        if covered==full: feasible_site_sets.add(frozenset(sites[i] for i in selected))
    if not feasible_site_sets:
        core_size=next(len(q) for q in subsets(range(n))
                       if not any(m&sum(1<<i for i in q)==sum(1<<i for i in q) for m in masks))
        return {"core_size":core_size,"failure":0,"restoration":None}
    failure=None
    for q in subsets(sorted(set(sites))):
        fail=set(q)
        if all(s&fail for s in feasible_site_sets):
            failure=len(q);break
    restoration=min(len(s-set(enabled)) for s in feasible_site_sets)
    return {"core_size":None,"failure":failure,"restoration":restoration}

def check_outputs(sites,r,f,enabled,core,failure,restoration):
    oracle=brute_oracle(sites,r,f,enabled)
    if (None if core is None else core["size"])!=oracle["core_size"]: return False
    if failure["minimum"]!=oracle["failure"] or restoration["minimum"]!=oracle["restoration"]: return False
    def feasible(selected,rr,ff):
        return (selected<=set(range(len(sites))) and all(any(not(set(p)&selected) for p in g) for g in rr)
                and all(set(p)&selected for p in ff))
    if core is not None:
        obligations=[tuple(x) for x in core["obligations"]]
        if len(set(obligations))!=core["size"]: return False
        rr,ff=_subproblem(r,f,obligations)
        if core["unsat_certificate"]["status"]!="unsat" or not check_certificate(sites,rr,ff,core["unsat_certificate"]): return False
        if set(tuple(x["removed"]) for x in core["deletion_witnesses"])!=set(obligations): return False
        for w in core["deletion_witnesses"]:
            rr,ff=_subproblem(r,f,[o for o in obligations if o!=tuple(w["removed"])])
            if not feasible(set(w["selected"]),rr,ff): return False
    if failure["minimum"] is not None:
        removed=set(failure["failed_sites"])
        if len(removed)!=failure["minimum"] or not removed<=set(sites): return False
        excluded={i for i,s in enumerate(sites) if s in removed}
        if _finite(sites,[[set(p)-excluded for p in g] for g in r],[set(p)-excluded for p in f])["status"]!="unsat": return False
    if restoration["minimum"] is not None:
        added=set(restoration["added_sites"]);selected=set(restoration["selected"])
        if len(added)!=restoration["minimum"] or added&set(enabled) or not added<=set(sites): return False
        if any(i<0 or i>=len(sites) or sites[i] not in added|set(enabled) for i in selected): return False
        if not feasible(selected,r,f): return False
    return True
