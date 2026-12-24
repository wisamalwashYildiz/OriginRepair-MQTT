"""Run from project root: python -m experiments.run_r1c3 --tier all --out results/r1c3_v1."""
from __future__ import annotations
import argparse, csv, json, subprocess, sys, platform, time, traceback, os
from pathlib import Path
from itertools import product
from collections import Counter
from datetime import datetime, timezone
from .r1c3_cases import SYNTHETIC, REAL, MODES, SEEDS, make_case

def jsonout(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,indent=2,sort_keys=True),encoding="utf-8")

def csvout(path,rows):
    keys=sorted({k for x in rows for k in x})
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=keys); w.writeheader(); w.writerows(rows)

def synth(out, timeout, reps, pilot):
    from originrepair.evidence import sha256_file
    rows,checks=[],[]
    profiles = (SYNTHETIC[0], SYNTHETIC[1], SYNTHETIC[-2]) if pilot else SYNTHETIC
    modes = ("collision","restricted_separable","restricted_collision") if pilot else MODES
    seeds = SEEDS[:1] if pilot else SEEDS
    for p,mode,seed in product(profiles,modes,seeds):
        s=make_case(p,mode,seed); case=s.metadata["case_id"]
        print("SOLVER",case,flush=True)
        sp=out/"scenarios"/(case+".json"); jsonout(sp,s.canonical_dict())
        expected=s.metadata["independent_paths_per_flow"]
        for rep in range(reps):
            result={}
            order=("Proposed","B4") if (seed+rep)%2==0 else ("B4","Proposed")
            for position,m in enumerate(order,1):
                dest=out/"solver"/case/f"rep{rep}_{m}.json"; dest.parent.mkdir(parents=True,exist_ok=True)
                row={**s.metadata,"scenario_hash":s.stable_hash(),"rep":rep,"method":m,"run_position":position}
                try:
                    proc=subprocess.run([sys.executable,"-m","experiments.scale_worker","--scenario",str(sp),"--method",m,"--out",str(dest)],capture_output=True,text=True,timeout=timeout)
                    dest.with_suffix(".log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
                    if proc.returncode or not dest.exists(): raise RuntimeError(f"worker exited {proc.returncode}")
                    data=json.loads(dest.read_text(encoding="utf-8"))
                    row.update({k:v for k,v in data.items() if k not in ("selected","stage")})
                    assert data["scenario_hash"]==s.stable_hash()
                    assert data["path_count_entries"]==len(s.required_flows)+len(s.forbidden_flows)
                    assert data["path_count_total"]==expected*data["path_count_entries"]
                    assert data["path_count_max"]==expected
                    assert data["status"]==s.metadata["expected_status"]
                    if data["status"]=="sat": assert data["independent_verification"]
                    row["valid"]=True; result[m]=data
                except BaseException as exc:
                    if isinstance(exc,(KeyboardInterrupt,SystemExit)): raise
                    row.update(valid=False,error=repr(exc))
                rows.append(row); csvout(out/"solver_runs.csv",rows)
            fields=("status","weighted_cost","edit_count","locality_score")
            match=len(result)==2 and all(result["Proposed"][k]==result["B4"][k] for k in fields)
            checks.append({**s.metadata,"rep":rep,"agreement":match})
            csvout(out/"solver_pairs.csv",checks)
    return {"cases":len(profiles)*len(modes)*len(seeds),"runs":len(rows),"valid_runs":sum(r["valid"] for r in rows),"pairs":len(checks),"agreed_pairs":sum(c["agreement"] for c in checks)}

def replay(out, hint, timeout, pilot):
    from originrepair.mosquitto_adapter import (locate_mosquitto,prepare_bundle,_start_brokers,_stop_brokers,_observe_one_flow,validate_replay_subset)
    from originrepair.synthesize import solve_exact_repair,materialize_repair
    tools=locate_mosquitto(hint)
    rows,checks=[],[]
    profiles = (REAL[0],REAL[3]) if pilot else REAL
    seeds = SEEDS[:1] if pilot else SEEDS
    for p,mode,seed in product(profiles,("collision","separable"),seeds):
        s=make_case(p,mode,seed); case=s.metadata["case_id"]
        print("BROKERS",case,flush=True)
        jsonout(out/"scenarios"/(case+".json"),s.canonical_dict())
        try:
            result=solve_exact_repair(s)
            assert result.status=="sat" and result.verification.specification_holds
            jsonout(out/"replay_repairs"/(case+".json"),result.to_dict())
            repaired=materialize_repair(s,result.selected)
        except Exception as exc:
            checks.append({**s.metadata,"phase":"repair","valid":False,"error":repr(exc)})
            csvout(out/"replay_deployments.csv",checks); continue
        for phase,dep in (("baseline",s),("repaired",repaired)):
            ds=[]; processes=[]
            depid=f"{case}_{phase}"
            record={**s.metadata,"phase":phase,"mosquitto":tools.version,"scenario_hash":dep.stable_hash(),"timeout_s":timeout}
            try:
                validate_replay_subset(dep)
                ddir=out/"deployments"/depid
                jsonout(ddir/"scenario.json",dep.canonical_dict())
                bundle=prepare_bundle(dep,tools,ddir)
                processes=_start_brokers(dep,tools,bundle)
                # Count all attempts; post-controls must succeed before negative probes are credited.
                for label,flows in (("required_pre",dep.required_flows),("forbidden",dep.forbidden_flows),("required_post",dep.required_flows)):
                    for flow in flows:
                        d=_observe_one_flow(dep,flow,bundle["ports"],depid,phase,label,timeout)
                        expected=(label!="forbidden" or phase=="baseline")
                        ds.append({**s.metadata,**d.to_dict(),"probe":label,"expected_delivered":expected,
                                   "matches_declared":d.observed_delivered==expected and d.predicted_delivered==expected})
                    if label=="required_pre" and any(not d["matches_declared"] for d in ds):
                        raise RuntimeError("pre-control failed; forbidden probes not interpretable")
                if any(p.process.poll() is not None for p in processes): raise RuntimeError("broker exited during probes")
                record["valid"]=all(d["matches_declared"] for d in ds)
            except Exception as exc:
                record.update(valid=False,error=repr(exc),traceback=traceback.format_exc())
            finally:
                _stop_brokers(processes)
            for d in ds:
                d["deployment_valid"]=record["valid"]
                rows.append(d)
            checks.append(record)
            csvout(out/"replay_decisions.csv",rows); csvout(out/"replay_deployments.csv",checks)
    return {"cases":len(profiles)*2*len(seeds),"deployments_expected":len(profiles)*2*len(seeds)*2,
            "valid_deployments":sum(c["valid"] for c in checks),"all_observations":len(rows),
            "accepted_observations":sum(r["deployment_valid"] for r in rows),
            "accepted_main_observations":sum(r["deployment_valid"] and r["probe"]!="required_post" for r in rows),
            "mosquitto":tools.version}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--tier",choices=("synthetic","real","all"),default="all")
    ap.add_argument("--out",required=True)
    ap.add_argument("--worker-timeout",type=int,default=600)
    ap.add_argument("--reps",type=int,default=3)
    ap.add_argument("--observation-timeout",type=float,default=5.0)
    ap.add_argument("--mosquitto")
    ap.add_argument("--pilot",action="store_true")
    a=ap.parse_args()
    if a.reps<1 or a.worker_timeout<1 or a.observation_timeout<=0: ap.error("invalid repetition or timeout")
    out=Path(a.out).resolve(); out.mkdir(parents=True,exist_ok=False)
    from originrepair.evidence import environment_manifest,sha256_file
    import psutil
    env=environment_manifest(Path.cwd())
    env.update(cpu=platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER") or platform.machine(),logical_cpu=psutil.cpu_count(),physical_cpu=psutil.cpu_count(logical=False),ram_bytes=psutil.virtual_memory().total,args=vars(a),started_utc=datetime.now(timezone.utc).isoformat())
    jsonout(out/"environment.json",env)
    source_files=[*Path("originrepair").glob("*.py"),Path("experiments/r1c3_cases.py"),Path("experiments/run_r1c3.py"),Path("experiments/scale_worker.py")]
    jsonout(out/"source_sha256.json",{str(p):sha256_file(p) for p in source_files})
    summary={"design":"R1C3-v1","tier":a.tier,"pilot":a.pilot}
    try:
        if a.tier in ("synthetic","all"): summary["synthetic"]=synth(out,a.worker_timeout,a.reps,a.pilot)
        if a.tier in ("real","all"): summary["real"]=replay(out,a.mosquitto,a.observation_timeout,a.pilot)
    except Exception as exc:
        summary["fatal_error"]=repr(exc); summary["traceback"]=traceback.format_exc()
    finally:
        jsonout(out/"summary.json",summary)
        jsonout(out/"sha256.json",{str(p.relative_to(out)):sha256_file(p) for p in sorted(out.rglob("*")) if p.is_file() and p.name!="sha256.json"})
    print(json.dumps(summary,indent=2))
    ok="fatal_error" not in summary
    if "synthetic" in summary:
        s=summary["synthetic"]; ok &= s["valid_runs"]==s["runs"] and s["agreed_pairs"]==s["pairs"]
    if "real" in summary:
        r=summary["real"]; ok &= r["valid_deployments"]==r["deployments_expected"]
    return 0 if ok else 1
if __name__=="__main__": raise SystemExit(main())
