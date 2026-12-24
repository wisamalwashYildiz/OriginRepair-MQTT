"""Predeclared paired external-engine comparison, with durable per-run checkpoints."""
import argparse,csv,hashlib,itertools,json,os,platform,subprocess,sys,time
from pathlib import Path
from collections import Counter
from importlib import metadata

METHODS=list(itertools.product(("Z3","RC2","CP-SAT"),("pruned","unpruned")))
DESIGN="R1C5-v1"
TIMEOUT=180

def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,indent=2,sort_keys=True),encoding="utf-8")
    tmp.replace(p)

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p): return json.loads(p.read_text(encoding="utf-8"))

def cases(pilot):
    from originrepair.generate import generate_c3_cases
    from originrepair.heterogeneous_benchmark import generate_c5b_cases
    from experiments.r1c3_cases import SYNTHETIC,MODES,make_case
    for s in generate_c3_cases(seeds=[42] if pilot else [42,43]):
        if not pilot or s.metadata["family"] in ("parallel_paths","constrained_unrepairable","cycle_stress","rewrite_multiflow"):
            yield f'C3_{s.metadata["family"]}_{s.metadata["seed"]}',s
    for s in generate_c5b_cases(seeds=[42] if pilot else [42,43]):
        if not pilot or s.metadata["profile"].startswith("h1_"):
            yield f'C5B_{s.metadata["profile"]}_{s.metadata["seed"]}',s
    for p,m in itertools.product(SYNTHETIC,MODES):
        if not pilot or (p==SYNTHETIC[0] and m=="restricted_collision") or (p==SYNTHETIC[-2] and m=="restricted_separable"):
            s=make_case(p,m,42)
            yield f'R1C3_{s.metadata["case_id"]}',s

def kill_tree(proc):
    import psutil
    try:
        parent=psutil.Process(proc.pid)
        children=parent.children(recursive=True)
    except psutil.Error:
        children=[]
    for child in reversed(children):
        try: child.kill()
        except psutil.Error: pass
    try: proc.kill()
    except OSError: pass

def worker(sp,dest,engine,mode):
    start=time.monotonic()
    with dest.with_suffix(".log").open("w",encoding="utf-8") as f:
        p=subprocess.Popen([sys.executable,"-m","experiments.r1c5_worker","--scenario",str(sp),
            "--engine",engine,"--mode",mode,"--out",str(dest)],stdout=f,stderr=subprocess.STDOUT)
        try:
            exitcode=p.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            kill_tree(p); p.wait()
            return {"status":"timeout","error":f"wall limit {TIMEOUT}s","worker_wall_s":time.monotonic()-start}
        except BaseException:
            kill_tree(p); p.wait(); raise
    if exitcode or not dest.exists():
        return {"status":"error","error":f"worker exit={exitcode}","worker_wall_s":time.monotonic()-start}
    data=read(dest); data["worker_wall_s"]=time.monotonic()-start
    return data

def objective(d): return tuple(d.get(k) for k in ("status","weighted_cost","edit_count","locality_score"))

def summarize(out,rows,expected_runs,expected_groups):
    flat=[]
    for d in rows:
        flat.append({k:v for k,v in d.items() if not isinstance(v,(dict,list))})
    cols=sorted({k for d in flat for k in d})
    if cols:
        with (out/"runs.csv").open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=cols); w.writeheader(); w.writerows(flat)
    groups={}
    for d in rows: groups.setdefault((d["case"],d["rep"]),[]).append(d)
    checks=[]
    for (case,rep),ds in groups.items():
        complete=len(ds)==6 and all(d["valid"] for d in ds)
        agree=complete and len({objective(d) for d in ds})==1
        # Check within-mode candidate universe and path-bank counts.
        shared=complete and all(
            len({tuple(d["candidate_ids"]) for d in ds if d["mode"]==m})==1
            for m in ("pruned","unpruned")) and len({json.dumps(d["path_counts"],sort_keys=True) for d in ds})==1
        checks.append(dict(case=case,rep=rep,complete=complete,objective_agreement=agree,shared_inputs=shared))
    save(out/"checks.json",checks)
    result=dict(design=DESIGN,expected_runs=expected_runs,recorded_runs=len(rows),
        valid_runs=sum(d["valid"] for d in rows),expected_groups=expected_groups,
        agreed_groups=sum(c["objective_agreement"] and c["shared_inputs"] for c in checks),
        statuses=dict(Counter(f'{d["engine"]}/{d["mode"]}/{d["status"]}' for d in rows)))
    save(out/"summary.json",result)
    save(out/"sha256.json",{str(p.relative_to(out)):sha(p) for p in sorted(out.rglob("*")) if p.is_file() and p.name!="sha256.json"})
    return result

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--out",required=True); ap.add_argument("--pilot",action="store_true")
    ap.add_argument("--resume",action="store_true"); a=ap.parse_args()
    import psutil
    if os.environ.get("R1C5_VENDOR"): sys.path.append(os.environ["R1C5_VENDOR"])
    import z3,pysat,ortools
    out=Path(a.out).resolve()
    reps=1 if a.pilot else 2
    sc=list(cases(a.pilot))
    expected=7 if a.pilot else 63
    assert len(sc)==expected and len({name for name,_ in sc})==expected
    files=[*Path("originrepair").glob("*.py"),*Path("experiments").glob("r1c5*.py"),
           Path("experiments/run_r1c5.py"),Path("experiments/r1c3_cases.py"),Path("tests/test_r1c5.py")]
    manifest=dict(design=DESIGN,pilot=a.pilot,repetitions=reps,timeout_s=TIMEOUT,
        source_hashes={str(p):sha(p) for p in files},
        scenario_hashes={k:s.stable_hash() for k,s in sc},python=sys.version,
        engine_versions={"z3":z3.get_version_string(),"python-sat":pysat.__version__,"ortools":ortools.__version__},
        installed_distributions=sorted((d.metadata["Name"],d.version) for d in metadata.distributions() if d.metadata["Name"]),
        platform=platform.platform(),cpu=platform.processor(),logical_cpu=psutil.cpu_count(),ram_bytes=psutil.virtual_memory().total)
    # Round trip removes tuple/list distinction in serialized distributions.
    manifest=json.loads(json.dumps(manifest))
    if a.resume:
        if read(out/"design.json")!=manifest: raise RuntimeError("Resume design, dependencies, or inputs changed")
    else:
        out.mkdir(parents=True,exist_ok=False); save(out/"design.json",manifest)
    rows=[]; total=len(sc)*reps*6; start=time.monotonic()
    try:
        for idx,(name,s) in enumerate(sc):
            sp=out/"scenarios"/f"{name}.json"
            save(sp,s.canonical_dict())
            for rep in range(reps):
                rotation=idx%6
                order=METHODS[rotation:]+METHODS[:rotation]
                if rep%2: order=list(reversed(order))
                for position,(engine,mode) in enumerate(order):
                    dest=out/"raw"/name/f"{rep}_{engine}_{mode}.json"
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    checkpoint=out/"records"/name/f"{rep}_{engine}_{mode}.json"
                    if checkpoint.exists():
                        d=read(checkpoint)
                        label="RESUMED"
                    else:
                        print(f"[{len(rows)+1}/{total}] {name} repeat={rep+1} {engine}/{mode}",flush=True)
                        if dest.exists(): dest.unlink()
                        d=worker(sp,dest,engine,mode)
                        valid=(d.get("engine")==engine and d.get("mode")==mode and
                               d.get("scenario_hash")==s.stable_hash() and d.get("status") in ("sat","unsat") and
                               (d["status"]=="unsat" or d.get("independent_verification") is True))
                        expected_status=s.metadata.get("expected_status")
                        if expected_status in ("sat","unsat"): valid=valid and d.get("status")==expected_status
                        d.update(case=name,rep=rep,position=position,engine=engine,mode=mode,valid=bool(valid))
                        save(checkpoint,d); label="DONE"
                    rows.append(d)
                    print(f"  {label}: {d['status']}; valid={d['valid']}; elapsed={(time.monotonic()-start)/60:.1f} min",flush=True)
    finally:
        result=summarize(out,rows,total,len(sc)*reps)
        print(json.dumps(result,indent=2),flush=True)
    return 0 if result["valid_runs"]==total and result["agreed_groups"]==len(sc)*reps else 1

if __name__=="__main__": raise SystemExit(main())
