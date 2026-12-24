"""R1C1-B objective-preserving incidence reductions and independent exact search."""
import argparse, hashlib, json, random
from collections import Counter
from dataclasses import replace
from pathlib import Path
from experiments.run_r1c1_a import synthetic, mqtt_cases, require
from originrepair.protected_witness_mqtt import build, verify_selected, redundancy_control
from originrepair.structural_optimum import exact_search, exhaustive_objective
MODES=("none","baseline","equivalent","full")

def weighted_mqtt():
    yield from mqtt_cases()
    for seed in range(42,46):
        for depth in (1,2,3):
            s=redundancy_control(seed,depth)
            modified=[]
            for i,site in enumerate(s.repair_sites):
                # Explicit logical alternative declarations, not physical extra sites.
                modified.append(dict(site,cost=2+(seed+i)%3))
                modified.append(dict(site,id=site["id"]+".lowcost",cost=1))
            yield replace(s,repair_sites=modified,
                          metadata={"family":f"weighted_redundancy_{depth}","seed":seed})

def weights_for(scenario,c):
    sites={s["id"]:(s,i) for i,s in enumerate(scenario.repair_sites)}
    out=[]
    for key in c:
        site,rank=sites[key[0]]
        if "cost" in site: cost=int(site["cost"])
        elif site.get("cost_class") is not None: cost=int(scenario.repair_costs[str(site["cost_class"])])
        elif "namespace" in site["id"].lower(): cost=int(scenario.repair_costs.get("namespace_rewrite",10))
        elif "bridge" in site["id"].lower(): cost=int(scenario.repair_costs.get("bridge_acl",5))
        else: cost=int(scenario.repair_costs.get("local_acl",1))
        out.append((cost,rank))
    return out

def stress():
    for groups in (4,8,12,16):
        for copies in (2,3,4,8):
            w=[]; f=[]
            for g in range(groups):
                p=[]
                for j in range(copies):
                    p.append(len(w));w.append((j%3,g*copies+j))
                f.append(p)
            expected=[0,groups,sum(g*copies for g in range(groups))]
            yield f"equivalence_{groups}x{copies}",w,[[[]]],f,expected

def z3_abstract(w,r,f):
    from z3 import Optimize, Bool, Or, And, Not, If, Sum, IntVal, is_true
    v=[Bool(f"r1c1_b_{i}") for i in range(len(w))]
    solver=Optimize();solver.set(priority="lex")
    for g in r:
        solver.add(Or([And([Not(v[i]) for i in p]) for p in g]))
    for p in f: solver.add(Or([v[i] for i in p]))
    for i in (0,None,1):
        solver.minimize(Sum([If(v[j],1 if i is None else w[j][i],0) for j in range(len(w))]) if w else IntVal(0))
    status=str(solver.check())
    if status=="unsat": return None
    require(status=="sat","Z3 returned "+status)
    selected=[j for j in range(len(w)) if is_true(solver.model().eval(v[j],model_completion=True))]
    return [sum(w[j][0] for j in selected),len(selected),sum(w[j][1] for j in selected)]

def run(kernel_only):
    if not kernel_only:
        import z3
        from originrepair.synthesize import generate_candidates, solve_exact_repair
    rows=[]; counts=Counter(); totals={k:Counter() for k in ("synthetic","mqtt","stress")}
    reasons={k:Counter() for k in ("synthetic","mqtt","stress")}
    def record(kind,name,w,r,f,expected,*,scenario=None,candidates=None,solver_obj=None,
               modes=MODES):
        results={m:exact_search(w,r,f,mode=m) for m in modes}
        for m,a in results.items():
            require(a["objective"]==expected,name+" objective mismatch "+m)
        full=results["full"]
        counts[kind+"_"+full["status"]]+=1
        counts[kind+"_agreements"]+=1
        if scenario is not None:
            for m,a in results.items():
                if a["status"]=="sat":
                    require(verify_selected(scenario,candidates,a["selected"]),name+" verifier "+m)
            if full["status"]=="sat": counts["mqtt_semantic_sat"]+=1
        t=totals[kind]
        t["candidates_before"]+=full["candidates_before"]
        t["paths_before"]+=full["paths_before"]
        for m,a in results.items():
            t["candidates_"+m]+=a["candidates_after"]; t["paths_"+m]+=a["paths_after"]
            t["nodes_"+m]+=a["search_nodes"]
        if "baseline" in results and full["candidates_after"]<results["baseline"]["candidates_after"]:
            t["improved_beyond_baseline"]+=1
        for e in full["reductions"]: reasons[kind][e["reason"]]+=1
        row={"kind":kind,"id":name,"weights":w,"required":r,"forbidden":f,"expected":expected,
             "results":results,"solver_objective":solver_obj}
        if scenario is not None:
            row.update(scenario=scenario.canonical_dict(),scenario_hash=scenario.stable_hash(),candidates=candidates)
        rows.append(row)
    rng=random.Random(9191002)
    for name,sites,r,f in synthetic():
        w=[(rng.randrange(4),rng.randrange(5)) for _ in sites]
        expected=exhaustive_objective(w,r,f)
        record("synthetic",name,w,r,f,expected)
    for s in weighted_mqtt():
        name=f'{s.metadata["family"]}_{s.metadata["seed"]}'
        c,r,f=build(s);w=weights_for(s,c)
        expected=exhaustive_objective(w,r,f)
        solver_obj=None
        if not kernel_only:
            orig=generate_candidates(s,mode="pruned")
            old=sorted(((x.site_id,x.broker,x.principal,x.operation,x.topic_filter),x.cost) for x in orig)
            require([x[0] for x in old]==c,name+" candidate language mismatch")
            require([x[1] for x in old]==[x[0] for x in w],name+" candidate cost mismatch")
            require(len(set(x.id for x in orig))==len(orig),name+" candidate ID collision")
            a=solve_exact_repair(s,mode="pruned")
            require(a.status in ("sat","unsat"),name+" nonfinal Z3 status")
            solver_obj=[a.weighted_cost,a.edit_count,a.locality_score] if a.status=="sat" else None
            require(solver_obj==expected,name+" Z3 objective mismatch")
            require(a.status!="sat" or (a.verification and a.verification.specification_holds),name+" old solver verifier")
            counts["mqtt_z3_agreements"]+=1
        record("mqtt",name,w,r,f,expected,scenario=s,candidates=c,solver_obj=solver_obj)
        print(name,"optimum",expected,flush=True)
    for name,w,r,f,expected in stress():
        sol=None
        if not kernel_only:
            sol=z3_abstract(w,r,f)
            require(sol==expected,name+" Z3 stress disagreement")
            counts["stress_z3_agreements"]+=1
        record("stress",name,w,r,f,expected,solver_obj=sol,modes=("equivalent","full"))
    require(counts["synthetic_agreements"]==1536 and counts["mqtt_agreements"]==132 and counts["stress_agreements"]==16,"wrong campaign design")
    summary={"status":"KERNEL_ONLY_PASS" if kernel_only else "PASS",
        "counts":dict(sorted(counts.items())),"totals":{k:dict(sorted(v.items())) for k,v in totals.items()},
        "elimination_reasons":{k:dict(sorted(v.items())) for k,v in reasons.items()},
        "z3_version":None if kernel_only else z3.get_version_string()}
    return summary,{"summary":summary,"rows":rows}

def encode(o): return (json.dumps(o,sort_keys=True,indent=2,ensure_ascii=False)+"\n").encode("utf-8")
def main():
    p=argparse.ArgumentParser();p.add_argument("--out",default="results/R1C1_B")
    p.add_argument("--kernel-only",action="store_true");p.add_argument("--audit",action="store_true")
    a=p.parse_args();out=Path(a.out)
    require(out.is_dir() if a.audit else not out.exists(),"invalid output state")
    summary,data=run(a.kernel_only)
    files={"summary.json":encode(summary),"evidence.json":encode(data)}
    files["manifest.json"]=encode({n:hashlib.sha256(b).hexdigest() for n,b in files.items()})
    if a.audit:
        for n,b in files.items(): require((out/n).read_bytes()==b,"reconstruction mismatch "+n)
        print("R1C1-B DETERMINISTIC RECONSTRUCTION: PASS")
    else:
        out.mkdir(parents=True)
        for n,b in files.items(): (out/n).write_bytes(b)
    print(json.dumps(summary,indent=2));print("R1C1-B "+summary["status"])
if __name__=="__main__": main()
