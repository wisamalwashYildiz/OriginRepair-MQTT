import argparse,json,os,sys,time
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--scenario",required=True); p.add_argument("--engine",required=True,choices=["Z3","RC2","CP-SAT"])
    p.add_argument("--mode",required=True,choices=["pruned","unpruned"]); p.add_argument("--out",required=True)
    a=p.parse_args()
    if os.environ.get("R1C5_VENDOR"): sys.path.append(os.environ["R1C5_VENDOR"])
    from originrepair.model import load_scenario
    from originrepair.resource_monitor import PeakRSSMonitor
    from originrepair.synthesize import solve_exact_repair
    from experiments.r1c5_external import solve_external
    # Their imports are excluded from the timed region, as for Z3.
    if a.engine=="RC2":
        from pysat.examples.rc2 import RC2
    elif a.engine=="CP-SAT":
        from ortools.sat.python import cp_model
    s=load_scenario(a.scenario)
    monitor=PeakRSSMonitor().start()
    t=time.perf_counter()
    try:
        if a.engine=="Z3":
            r=solve_exact_repair(s,mode=a.mode)
            data=r.to_dict()
            data.update(candidate_count=len(r.candidates),candidate_ids=[c.id for c in r.candidates],
                independent_verification=bool(r.verification and r.verification.specification_holds),
                encoding_variables=r.z3_variables,encoding_hard_constraints=r.z3_constraints)
            data.pop("candidates"); data.pop("pruned_candidates")
        else:
            data=solve_external(s,a.engine,a.mode)
    finally:
        elapsed=time.perf_counter()-t
        rss=monitor.stop()
    data.update(engine=a.engine,mode=a.mode,scenario_hash=s.stable_hash(),runtime_ms=elapsed*1000,
        peak_rss_mb=rss.peak_rss_mb,initial_rss_mb=rss.initial_rss_mb,peak_rss_delta_mb=rss.peak_delta_mb,
        rss_samples=rss.sample_count)
    path=Path(a.out)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2,sort_keys=True),encoding="utf-8")
    tmp.replace(path)
if __name__=="__main__": main()
