"""R1C1-A: structural feasibility, margin and joint conflicts.

Full run compares the independent construction with existing Z3 synthesis.
Local --kernel-only mode is explicitly not full validation.
"""
import argparse, hashlib, itertools, json, random
from collections import Counter
from pathlib import Path
from originrepair.generate import generate_c3_cases, make_c3_relaxed_counterpart
from originrepair.protected_witness import (
    analyze, check_certificate, raw_witness_oracle, exhaustive_feasibility)
from originrepair.protected_witness_mqtt import build, joint_conflict, redundancy_control, verify_selected

def require(x, message):
    if not x:
        raise RuntimeError(message)

def synthetic():
    # Every binary incidence assignment over two required flows with two
    # witnesses each, one forbidden path and two candidate edits: 4^5.
    masks = [tuple(i for i in range(2) if m & (1 << i)) for m in range(4)]
    for k, (a,b,c,d,f) in enumerate(itertools.product(masks, repeat=5)):
        yield f"exhaustive_{k:04d}", ["A","B"], [[a,b],[c,d]], [f]
    rng = random.Random(9191001)
    for k in range(512):
        n = rng.randint(0,8)
        sites = [str(rng.randrange(1+max(1,n//2))) for _ in range(n)]
        def path():
            return [i for i in range(n) if rng.randrange(2)]
        r = [[path() for _ in range(rng.randint(0,4))] for _ in range(rng.randint(0,4))]
        f = [path() for _ in range(rng.randint(0,5))]
        yield f"random_{k:04d}", sites,r,f

def mqtt_cases():
    cases = generate_c3_cases()
    yield from cases
    for s in cases:
        if s.metadata["family"] == "constrained_unrepairable":
            yield make_c3_relaxed_counterpart(s)
    for k in range(42,52):
        yield joint_conflict(k,False)
        yield joint_conflict(k,True)
        for depth in (1,2,3):
            yield redundancy_control(k,depth)

def check(sites,r,f):
    a = analyze(sites,r,f)
    require(check_certificate(sites,r,f,a),"certificate disagreement")
    require(raw_witness_oracle(sites,r,f)==(a["status"],a["site_margin"]),"raw-witness oracle disagreement")
    require(exhaustive_feasibility(len(sites),r,f,limit=20)==a["status"],"edit-subset oracle disagreement")
    return a

def run(kernel_only):
    if not kernel_only:
        from originrepair.synthesize import generate_candidates, solve_exact_repair
        import z3
    syn=[]; mqtt=[]; counts=Counter()
    for name,sites,r,f in synthetic():
        a=check(sites,r,f)
        syn.append({"id":name,"sites":sites,"required":r,"forbidden":f,"analysis":a})
        counts["synthetic_"+a["status"]]+=1
    for s in mqtt_cases():
        name=f'{s.metadata["family"]}_{s.metadata["seed"]}'
        c,r,f=build(s)
        sites=[x[0] for x in c]
        a=check(sites,r,f)
        if a["status"]=="sat":
            require(verify_selected(s,c,a["selected"]),name+" materialized envelope failed")
        expected=s.metadata.get("expected_status")
        require(expected is None or expected==a["status"],name+" generator expectation disagrees")
        solver_status=None
        if not kernel_only:
            old=generate_candidates(s,mode="pruned")
            keys=sorted((x.site_id,x.broker,x.principal,x.operation,x.topic_filter) for x in old)
            require(keys==c,name+" candidate-language mismatch")
            require(len(set(x.id for x in old))==len(old),name+" existing candidate ID collision")
            sol=solve_exact_repair(s,mode="pruned")
            solver_status=sol.status
            require(sol.status==a["status"],name+" Z3 disagreement")
            require(sol.status!="sat" or (sol.verification and sol.verification.specification_holds),
                    name+" existing solver verification failed")
        outages=[]
        if s.metadata["family"].startswith("redundancy_"):
            depth=s.metadata["expected_margin"]
            require(a["site_margin"]==depth,name+" wrong margin")
            groups=sorted(set(sites))
            for k in range(len(groups)+1):
                for unavailable in itertools.combinations(groups,k):
                    excluded={i for i,v in enumerate(sites) if v in unavailable}
                    reduced_r=[[set(p)-excluded for p in g] for g in r]
                    reduced_f=[set(p)-excluded for p in f]
                    outcome=exhaustive_feasibility(len(sites),reduced_r,reduced_f)
                    require(k>=depth or outcome=="sat",name+" robustness floor violated")
                    outages.append({"unavailable_sites":list(unavailable),"status":outcome})
            require(min(len(o["unavailable_sites"]) for o in outages if o["status"]=="unsat")==depth,
                    name+" wrong minimum site failure")
            counts["redundancy_controls"]+=1
            counts["site_outage_checks"]+=len(outages)
        joint=s.metadata["family"]=="joint_conflict"
        if joint:
            require(len(r)==1 and len(r[0])==2 and len(f)==2 and len(c)==2,name+" wrong joint structure")
            require(all(any(i not in p for p in r[0]) for i in range(len(c))),
                    name+" individual prune would remove a candidate")
            require(a["site_margin"]==0,name+" wrong joint margin")
            counts["joint_conflict_unsat"]+=1
        if s.metadata["family"]=="joint_conflict_relaxed":
            require(a["site_margin"]==1,name+" wrong relaxed margin")
            counts["joint_conflict_relaxed_sat"]+=1
        mqtt.append({"id":name,"scenario_hash":s.stable_hash(),"scenario":s.canonical_dict(),
                     "candidates":c,"required":r,"forbidden":f,"analysis":a,"solver_status":solver_status,"site_outages":outages})
        counts["mqtt_"+a["status"]]+=1
        print(name,a["status"],"margin",a["site_margin"],flush=True)
    require(len(syn)==1536 and len(mqtt)==120,"wrong campaign size")
    require(counts["joint_conflict_unsat"]==10 and counts["joint_conflict_relaxed_sat"]==10,"wrong matched-control size")
    require(counts["redundancy_controls"]==30 and counts["site_outage_checks"]==260,"wrong redundancy design")
    summary={"status":"KERNEL_ONLY_PASS" if kernel_only else "PASS",
             "synthetic_instances":len(syn),"mqtt_configurations":len(mqtt),
             "certificate_agreements":len(syn)+len(mqtt),
             "raw_witness_oracle_agreements":len(syn)+len(mqtt),
             "edit_subset_oracle_agreements":len(syn)+len(mqtt),
             "z3_agreements":0 if kernel_only else len(mqtt),
             "semantic_sat_verifications":counts["mqtt_sat"],
             "counts":dict(sorted(counts.items())),
             "z3_version":None if kernel_only else z3.get_version_string()}
    return summary,{"summary":summary,"synthetic":syn,"mqtt":mqtt}

def encode(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False)+"\n").encode("utf-8")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",default="results/R1C1_A")
    p.add_argument("--kernel-only",action="store_true")
    p.add_argument("--audit",action="store_true")
    args=p.parse_args()
    out=Path(args.out)
    if args.audit:
        require(out.is_dir(),"missing evidence directory")
    else:
        require(not out.exists(),"output already exists; choose a new path")
    summary,evidence=run(args.kernel_only)
    payload=encode(evidence)
    summ=encode(summary)
    manifest=encode({"summary.json":hashlib.sha256(summ).hexdigest(),
                     "evidence.json":hashlib.sha256(payload).hexdigest()})
    files={"summary.json":summ,"evidence.json":payload,"manifest.json":manifest}
    if args.audit:
        for name,raw in files.items():
            require((out/name).read_bytes()==raw,"reconstruction mismatch: "+name)
        print("R1C1-A DETERMINISTIC RECONSTRUCTION: PASS")
    else:
        out.mkdir(parents=True)
        for name,raw in files.items():
            (out/name).write_bytes(raw)
    print(json.dumps(summary,indent=2))
    print("R1C1-A "+summary["status"])

if __name__=="__main__":
    main()
