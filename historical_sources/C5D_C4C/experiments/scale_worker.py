from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import time

from originrepair.evidence import write_json
from originrepair.model import load_scenario
from originrepair.resource_monitor import PeakRSSMonitor
from originrepair.synthesize import solve_exact_repair


def main() -> int:
    parser = argparse.ArgumentParser(description="Isolated exact-solver worker for C5C scale stress")
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--method", choices=("Proposed", "B4"), required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    mode = "pruned" if args.method == "Proposed" else "unpruned"

    monitor = PeakRSSMonitor(interval_s=0.01).start()
    started = time.perf_counter()
    try:
        result = solve_exact_repair(scenario, mode=mode)
    finally:
        runtime_ms = (time.perf_counter() - started) * 1000.0
        rss = monitor.stop()

    verification = result.verification
    path_values = list(result.path_counts.values())
    payload = {
        "stage": "c5c_scale_stress",
        "design_version": "c5c-v1.1-rss-self",
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "scenario_hash": scenario.stable_hash(),
        "method": args.method,
        "mode": mode,
        "status": result.status,
        "solver_runtime_ms": runtime_ms,
        "weighted_cost": result.weighted_cost,
        "edit_count": result.edit_count,
        "generated_candidate_count": result.generated_candidate_count,
        "pruned_candidate_count": result.pruned_candidate_count,
        "candidate_count": len(result.candidates),
        "z3_variables": result.z3_variables,
        "z3_constraints": result.z3_constraints,
        "locality_score": result.locality_score,
        "independent_verification": bool(verification and verification.specification_holds),
        "required_violations": None if verification is None else len(verification.required_violations),
        "forbidden_violations": None if verification is None else len(verification.forbidden_violations),
        "path_count_entries": len(path_values),
        "path_count_total": sum(path_values),
        "path_count_max": max(path_values) if path_values else 0,
        "selected": [edit.to_dict() for edit in result.selected],
        "peak_rss_mb": rss.peak_rss_mb,
        "initial_rss_mb": rss.initial_rss_mb,
        "peak_rss_delta_mb": rss.peak_delta_mb,
        "rss_sample_count": rss.sample_count,
        "rss_measurement": "self-process RSS sampled inside the solver worker",
    }
    write_json(Path(args.out), payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
