"""R1C1-C checkable explanations and adaptive site-permission analysis."""
import argparse,hashlib,json
from pathlib import Path
from collections import Counter
from experiments.run_r1c1_a import synthetic,mqtt_cases,require
from experiments.run_r1c1_b import z3_abstract
from originrepair.structural_explanations import (conflict_core,adaptive_failure,restore_permissions,check_outputs)
from originrepair.explanation_cases import adaptive_case
from originrepair.protected_witness import analyze
from originrepair.protected_witness_mqtt import build,verify_selected

def run(kernel_only):
    if not kernel_only:
        import z3
        from originrepair.synthesize import solve_exact_repair,generate_candidates
    rows=[];counts=Counter();core_sizes={"synthetic":Counter(),"mqtt":Counter()}
    gap_sizes={"synthetic":Counter(),"mqtt":Counter()}
    def record(kind,name,sites,r,f,enabled,scenario=None,candidates=None):
        a=analyze(sites,r,f)
        core=conflict_core(sites,r,f);failure=adaptive_failure(sites,r,f)
        restoring=restore_permissions(sites,r,f,enabled)
        require(check_outputs(sites,r,f,enabled,core,failure,restoring),name+" raw oracle disagreement")
        counts[kind+"_agreements"]+=1
        if core:
            core_sizes[kind][core["size"]]+=1
            counts[kind+"_cores"]+=1
            counts[kind+"_core_deletion_controls"]+=len(core["deletion_witnesses"])
        if a["status"]=="sat" and a["site_margin"] is not None:
            require(failure["minimum"]>=a["site_margin"],name+" adaptive margin below fixed")
            gap=failure["minimum"]-a["site_margin"]
            gap_sizes[kind][gap]+=1
            if gap>0:counts[kind+"_strict_adaptive_gap"]+=1
        if scenario is not None:
            family=scenario.metadata["family"]
            if family=="adaptive_witness_switch":
                require(a["site_margin"]==1 and failure["minimum"]==2,name+" unexpected adaptive gap")
                counts["mqtt_new_adaptive_controls"]+=1
            if family in ("joint_conflict_relaxed","constrained_unrepairable_relaxed_oracle"):
                require(restoring["minimum"]==1 and restoring["added_sites"]==["B0.publisher_acl"],
                        name+" wrong site restoration")
                counts["mqtt_matched_restoration_controls"]+=1
            if restoring["minimum"] is not None:
                require(verify_selected(scenario,candidates,restoring["selected"]),name+" restoration semantic verification")
                counts["mqtt_semantic_restorations"]+=1
            if not kernel_only:
                def solve(allowed,expected_status,key):
                    sol=solve_exact_repair(scenario,allowed_site_ids=set(allowed),mode="pruned")
                    require(sol.status==expected_status,name+" Z3 "+key)
                    require(sol.status!="sat" or (sol.verification and sol.verification.specification_holds),
                            name+" Z3 semantic "+key)
                    counts[key]+=1
                original=generate_candidates(scenario,mode="pruned")
                require(sorted((x.site_id,x.broker,x.principal,x.operation,x.topic_filter) for x in original)==candidates,
                        name+" candidate mismatch")
                solve(set(sites),a["status"],"mqtt_z3_baseline")
                if a["status"]=="sat" and failure["minimum"] is not None:
                    solve(set(sites)-set(failure["failed_sites"]),"unsat","mqtt_z3_failure")
                    solve(set(enabled)|set(restoring["added_sites"]),"sat","mqtt_z3_restoration")
                if family in ("joint_conflict_relaxed","constrained_unrepairable_relaxed_oracle"):
                    solve(enabled,"unsat","mqtt_z3_restricted_controls")
                if core is not None:
                    ids=[tuple(x) for x in core["obligations"]]
                    def core_z3(obs):
                        rr=[r[i] for k,i in obs if k=="R"];ff=[f[i] for k,i in obs if k=="F"]
                        return z3_abstract([(1,0)]*len(sites),rr,ff)
                    require(core_z3(ids) is None,name+" Z3 core disagreement")
                    counts["mqtt_z3_cores"]+=1
                    for i in ids:
                        require(core_z3([x for x in ids if x!=i]) is not None,name+" Z3 core deletion disagreement")
                        counts["mqtt_z3_core_deletions"]+=1
        row={"kind":kind,"id":name,"sites":sites,"required":r,"forbidden":f,"enabled":sorted(enabled),
             "fixed_margin":a["site_margin"],"status":a["status"],"core":core,
             "adaptive_failure":failure,"restoration":restoring}
        if scenario is not None: row.update(scenario=scenario.canonical_dict(),scenario_hash=scenario.stable_hash(),candidates=candidates)
        rows.append(row)
    for name,s,r,f in synthetic():
        # Deterministically allow one label (if any) in the initial policy.
        e=sorted(set(s))[:1]
        record("synthetic",name,s,r,f,e)
    for n in range(2,9):
        record("synthetic",f"strict_gap_{n}",[f"S{i}" for i in range(n)],
               [[[i] for i in range(n)]],[list(range(n))],[])
        row=rows[-1]
        require(row["fixed_margin"]==n-1 and row["adaptive_failure"]["minimum"]==n,
                "strict gap analytical result")
    for q in list(mqtt_cases())+[adaptive_case(s) for s in range(42,52)]:
        c,r,f=build(q);s=[x[0] for x in c];family=q.metadata["family"]
        e=sorted(set(s)-{"B0.publisher_acl"}) if family in ("joint_conflict_relaxed","constrained_unrepairable_relaxed_oracle") else []
        record("mqtt",f'{family}_{q.metadata["seed"]}',s,r,f,e,q,c)
        print(rows[-1]["id"],"core",None if rows[-1]["core"] is None else rows[-1]["core"]["size"],
              "fixed",rows[-1]["fixed_margin"],"adaptive",rows[-1]["adaptive_failure"]["minimum"],
              "restore",rows[-1]["restoration"]["minimum"],flush=True)
    require(counts["synthetic_agreements"]==1543 and counts["mqtt_agreements"]==130,"wrong campaign size")
    require(counts["mqtt_new_adaptive_controls"]==10 and counts["mqtt_matched_restoration_controls"]==20,"wrong controlled design")
    summary={"status":"KERNEL_ONLY_PASS" if kernel_only else "PASS","counts":dict(sorted(counts.items())),
             "core_sizes":{k:dict(sorted(v.items())) for k,v in core_sizes.items()},
             "adaptive_minus_fixed":{k:dict(sorted(v.items())) for k,v in gap_sizes.items()},
             "z3_version":None if kernel_only else z3.get_version_string()}
    return summary,{"summary":summary,"rows":rows}

def encode(o):return (json.dumps(o,sort_keys=True,indent=2,ensure_ascii=False)+"\n").encode("utf-8")
def main():
    p=argparse.ArgumentParser();p.add_argument("--out",default="results/R1C1_C")
    p.add_argument("--kernel-only",action="store_true");p.add_argument("--audit",action="store_true")
    a=p.parse_args();out=Path(a.out)
    require(out.is_dir() if a.audit else not out.exists(),"invalid output state")
    summary,data=run(a.kernel_only)
    files={"summary.json":encode(summary),"evidence.json":encode(data)}
    files["manifest.json"]=encode({n:hashlib.sha256(b).hexdigest() for n,b in files.items()})
    if a.audit:
        for n,b in files.items():require((out/n).read_bytes()==b,"reconstruction mismatch "+n)
        print("R1C1-C DETERMINISTIC RECONSTRUCTION: PASS")
    else:
        out.mkdir(parents=True)
        for n,b in files.items():(out/n).write_bytes(b)
    print(json.dumps(summary,indent=2));print("R1C1-C "+summary["status"])
if __name__=="__main__":main()
