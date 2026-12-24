from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import numpy as np
import psutil
from scipy.stats import rankdata, wilcoxon

from originrepair.evidence import environment_manifest, sha256_file, write_json
from originrepair.model import Flow, Scenario
from originrepair.scale_benchmark import SCALE_PROFILES, generate_c5c_cases
from originrepair.verify import explain_flow, verify_scenario

ROOT = Path(__file__).resolve().parents[1]


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = sorted({k for row in rows for k in row}) if rows else []
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _fmt_seconds(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds / 60.0:.1f}m"
    return f"{seconds / 3600.0:.1f}h"


def _background_flows(scenario: Scenario) -> list[Flow]:
    return [Flow(**x) for x in scenario.metadata.get("background_flows", [])]


def _baseline_admitted(scenario: Scenario) -> bool:
    report = verify_scenario(scenario)
    if report.required_violations or len(report.forbidden_violations) != len(scenario.forbidden_flows):
        return False
    return all(explain_flow(scenario, flow).delivered for flow in _background_flows(scenario))


def _run_worker(
    scenario_file: Path,
    method: str,
    worker_dir: Path,
    *,
    timeout_s: float,
    sample_s: float = 0.02,
) -> dict[str, Any]:
    worker_dir.mkdir(parents=True, exist_ok=True)
    result_path = worker_dir / f"{method.lower()}_result.json"
    stdout_path = worker_dir / f"{method.lower()}_stdout.log"
    stderr_path = worker_dir / f"{method.lower()}_stderr.log"
    cmd = [
        sys.executable,
        "-m",
        "experiments.scale_worker",
        "--scenario",
        str(scenario_file),
        "--method",
        method,
        "--out",
        str(result_path),
    ]

    wall0 = time.perf_counter()
    timed_out = False
    launcher_peak_rss = 0
    with stdout_path.open("w", encoding="utf-8") as out_f, stderr_path.open("w", encoding="utf-8") as err_f:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=out_f, stderr=err_f, env=os.environ.copy())
        try:
            child = psutil.Process(proc.pid)
        except psutil.Error:
            child = None
        while True:
            code = proc.poll()
            if child is not None:
                try:
                    launcher_peak_rss = max(launcher_peak_rss, child.memory_info().rss)
                except psutil.Error:
                    pass
            if code is not None:
                break
            if time.perf_counter() - wall0 > timeout_s:
                timed_out = True
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                break
            time.sleep(sample_s)

    wall_ms = (time.perf_counter() - wall0) * 1000.0
    if timed_out:
        return {
            "method": method,
            "status": "timeout",
            "worker_exit_code": None,
            "worker_wall_ms": wall_ms,
            "peak_rss_mb": None,
            "parent_launcher_peak_rss_mb": launcher_peak_rss / (1024.0 * 1024.0),
            "result_file": result_path.relative_to(worker_dir.parent.parent).as_posix(),
            "stdout_log": stdout_path.relative_to(worker_dir.parent.parent).as_posix(),
            "stderr_log": stderr_path.relative_to(worker_dir.parent.parent).as_posix(),
        }

    exit_code = proc.returncode
    if exit_code != 0 or not result_path.exists():
        return {
            "method": method,
            "status": "worker_error",
            "worker_exit_code": exit_code,
            "worker_wall_ms": wall_ms,
            "peak_rss_mb": None,
            "parent_launcher_peak_rss_mb": launcher_peak_rss / (1024.0 * 1024.0),
            "result_file": result_path.relative_to(worker_dir.parent.parent).as_posix(),
            "stdout_log": stdout_path.relative_to(worker_dir.parent.parent).as_posix(),
            "stderr_log": stderr_path.relative_to(worker_dir.parent.parent).as_posix(),
        }

    payload = json.loads(result_path.read_text(encoding="utf-8"))
    payload.update({
        "worker_exit_code": exit_code,
        "worker_wall_ms": wall_ms,
        "parent_launcher_peak_rss_mb": launcher_peak_rss / (1024.0 * 1024.0),
        "result_file": result_path.relative_to(worker_dir.parent.parent).as_posix(),
        "stdout_log": stdout_path.relative_to(worker_dir.parent.parent).as_posix(),
        "stderr_log": stderr_path.relative_to(worker_dir.parent.parent).as_posix(),
    })
    return payload


def _bootstrap_ci(values: list[float], *, statistic: str, seed: int, reps: int = 4000) -> dict[str, Any]:
    if not values:
        return {"n": 0, "statistic": statistic, "estimate": None, "ci95_low": None, "ci95_high": None}
    arr = np.asarray(values, dtype=float)
    fn = np.mean if statistic == "mean" else np.median
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(reps, len(arr)))
    estimates = fn(arr[idx], axis=1)
    lo, hi = np.quantile(estimates, [0.025, 0.975])
    return {
        "n": len(values),
        "statistic": statistic,
        "estimate": float(fn(arr)),
        "ci95_low": float(lo),
        "ci95_high": float(hi),
        "bootstrap_reps": reps,
    }


def _rank_biserial(diffs: list[float]) -> float | None:
    vals = np.asarray([x for x in diffs if x != 0], dtype=float)
    if len(vals) == 0:
        return None
    ranks = rankdata(np.abs(vals), method="average")
    pos = float(ranks[vals > 0].sum())
    neg = float(ranks[vals < 0].sum())
    return (pos - neg) / (pos + neg) if pos + neg else None


def _paired_stats(a: list[float], b: list[float], *, label: str, seed: int) -> dict[str, Any]:
    diffs = [x - y for x, y in zip(a, b)]
    try:
        test = wilcoxon(a, b, alternative="two-sided", zero_method="wilcox")
        stat, p = float(test.statistic), float(test.pvalue)
    except ValueError:
        stat, p = 0.0, 1.0
    return {
        "label": label,
        "n": len(diffs),
        "delta_median_bootstrap": _bootstrap_ci(diffs, statistic="median", seed=seed),
        "delta_mean_bootstrap": _bootstrap_ci(diffs, statistic="mean", seed=seed + 1),
        "wilcoxon_statistic": stat,
        "wilcoxon_p_two_sided": p,
        "rank_biserial_effect": _rank_biserial(diffs),
        "positive_delta_fraction": sum(x > 0 for x in diffs) / len(diffs) if diffs else None,
    }


def _checksums(root: Path) -> None:
    lines = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "checksums_sha256.txt"):
        lines.append(f"{sha256_file(path)}  {path.relative_to(root).as_posix()}")
    (root / "checksums_sha256.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/c5c_scale_stress_v091")
    parser.add_argument("--timeout-sec", type=float, default=600.0,
                        help="Per exact-solver worker wall-clock ceiling; timeout is recorded as a failed scale case.")
    args = parser.parse_args()

    out = ROOT / args.out
    if out.exists():
        raise SystemExit(f"Refusing to overwrite completed/partial scale directory: {out}")
    out.mkdir(parents=True)

    cases = generate_c5c_cases()
    if len(cases) != 40:
        raise AssertionError(f"C5C corpus size changed unexpectedly: {len(cases)}")
    hashes = [s.stable_hash() for s in cases]
    if len(set(hashes)) != len(hashes):
        raise AssertionError("C5C corpus contains duplicate scenario hashes")

    env = environment_manifest(ROOT)
    env.update({
        "stage": "c5c_scale_stress",
        "design_version": "c5c-v1.1-rss-self",
        "per_solver_timeout_sec": args.timeout_sec,
        "measurement": "fresh subprocess per exact method; solver runtime and self-process peak RSS measured inside worker; parent launcher RSS retained only as diagnostic",
    })
    write_json(out / "environment.json", env)

    manifest: list[dict[str, Any]] = []
    scenario_files: dict[str, Path] = {}
    for i, scenario in enumerate(cases, start=1):
        md = scenario.metadata
        path = out / "scenarios" / f"{i:03d}_{md['profile']}_s{md['seed']}.json"
        write_json(path, scenario.canonical_dict())
        scenario_files[scenario.stable_hash()] = path
        manifest.append({
            "index": i,
            "scenario_hash": scenario.stable_hash(),
            "seed": md["seed"],
            "profile": md["profile"],
            "brokers": md["brokers"],
            "publishers": md["publishers"],
            "subscribers": md["subscribers"],
            "edge_count": md["edge_count"],
            "source_to_sink_path_count": md["source_to_sink_path_count"],
            "topology_signature": md["topology_signature"],
            "topic_mode": md["topic_mode"],
            "rewrite": md["rewrite"],
            "weight_mode": md["weight_mode"],
            "collision_count": md["collision_count"],
            "collision_rate_actual": md["collision_rate_actual"],
            "required_flows": len(scenario.required_flows),
            "forbidden_flows": len(scenario.forbidden_flows),
            "background_flows": len(_background_flows(scenario)),
            "scenario_file": path.relative_to(out).as_posix(),
        })
    _write_csv(out / "scenarios_manifest.csv", manifest)

    method_rows: list[dict[str, Any]] = []
    scenario_rows: list[dict[str, Any]] = []
    started = time.perf_counter()

    print("=== OriginRepair-MQTT C5C scale-stress benchmark ===")
    print("Design   : 40 deterministic-random scale cases = 4 profiles x seeds 42-51")
    print("Scale    : 16/32 brokers; 250/500 publishers; sparse and dense DAGs; path caps 16/32")
    print("Methods  : Proposed exact/pruned vs B4 exact/unpruned (scale-only tier; full B0-B4 already covered by C5A/C5B)")
    print("Measure  : fresh worker process per exact method, internal solver runtime + isolated peak RSS")
    print(f"Watchdog : {args.timeout_sec:.0f}s per exact worker; a timeout is evidence and fails C5C rather than hanging silently")

    for i, scenario in enumerate(cases, start=1):
        md = scenario.metadata
        profile = str(md["profile"])
        seed = int(md["seed"])
        shash = scenario.stable_hash()
        baseline_ok = _baseline_admitted(scenario)
        if not baseline_ok:
            raise AssertionError(f"C5C baseline admission failed for {profile}/seed={seed}")

        order = ["Proposed", "B4"]
        np.random.default_rng(seed * 5003 + i + 909).shuffle(order)
        results: dict[str, dict[str, Any]] = {}
        worker_dir = out / "workers" / f"{i:03d}_{profile}_s{seed}"
        for method in order:
            row = _run_worker(
                scenario_files[shash], method, worker_dir,
                timeout_s=args.timeout_sec,
            )
            row.update({
                "index": i,
                "scenario_hash": shash,
                "seed": seed,
                "profile": profile,
                "brokers": md["brokers"],
                "publishers": md["publishers"],
                "subscribers": md["subscribers"],
                "edge_count": md["edge_count"],
                "source_to_sink_path_count": md["source_to_sink_path_count"],
                "topic_mode": md["topic_mode"],
                "rewrite": md["rewrite"],
                "weight_mode": md["weight_mode"],
                "collision_count": md["collision_count"],
                "execution_order": order.index(method) + 1,
            })
            results[method] = row
            method_rows.append(row)
            _write_csv(out / "method_results_partial.csv", method_rows)

        proposed = results["Proposed"]
        b4 = results["B4"]
        both_sat = proposed.get("status") == b4.get("status") == "sat"
        parity = bool(
            both_sat
            and proposed.get("weighted_cost") == b4.get("weighted_cost")
            and proposed.get("edit_count") == b4.get("edit_count")
        )
        sound = bool(proposed.get("independent_verification") and b4.get("independent_verification"))
        no_worker_failure = proposed.get("status") not in {"timeout", "worker_error"} and b4.get("status") not in {"timeout", "worker_error"}
        b4_candidates = int(b4.get("candidate_count") or 0)
        proposed_vars = int(proposed.get("z3_variables") or 0)
        reduction = 1.0 - proposed_vars / b4_candidates if b4_candidates else 0.0
        case_pass = bool(baseline_ok and no_worker_failure and parity and sound)

        scenario_rows.append({
            "index": i,
            "scenario_hash": shash,
            "seed": seed,
            "profile": profile,
            "brokers": md["brokers"],
            "publishers": md["publishers"],
            "subscribers": md["subscribers"],
            "edge_count": md["edge_count"],
            "source_to_sink_path_count": md["source_to_sink_path_count"],
            "topology_signature": md["topology_signature"],
            "collision_count": md["collision_count"],
            "baseline_admitted": baseline_ok,
            "proposed_status": proposed.get("status"),
            "b4_status": b4.get("status"),
            "proposed_cost": proposed.get("weighted_cost"),
            "b4_cost": b4.get("weighted_cost"),
            "proposed_edits": proposed.get("edit_count"),
            "b4_edits": b4.get("edit_count"),
            "proposed_variables": proposed_vars,
            "b4_candidates": b4_candidates,
            "candidate_reduction_fraction": reduction,
            "proposed_runtime_ms": proposed.get("solver_runtime_ms"),
            "b4_runtime_ms": b4.get("solver_runtime_ms"),
            "proposed_peak_rss_mb": proposed.get("peak_rss_mb"),
            "b4_peak_rss_mb": b4.get("peak_rss_mb"),
            "optimum_parity": parity,
            "independent_verification": sound,
            "case_pass": case_pass,
        })
        _write_csv(out / "scenario_results_partial.csv", scenario_rows)

        elapsed = time.perf_counter() - started
        eta = elapsed / i * (len(cases) - i)
        p_rt = proposed.get("solver_runtime_ms")
        b_rt = b4.get("solver_runtime_ms")
        p_text = "NA" if p_rt is None else f"{float(p_rt)/1000.0:.1f}s"
        b_text = "NA" if b_rt is None else f"{float(b_rt)/1000.0:.1f}s"
        print(
            f"[{i:02d}/{len(cases)}] {profile:46s} {'PASS' if case_pass else 'FAIL'} | "
            f"paths={int(md['source_to_sink_path_count']):2d} P={p_text}/{proposed_vars}vars "
            f"B4={b_text}/{b4_candidates}vars red={reduction:.1%} "
            f"RSS={float(proposed.get('peak_rss_mb') or 0):.0f}/{float(b4.get('peak_rss_mb') or 0):.0f}MiB | "
            f"elapsed={_fmt_seconds(elapsed)} ETA={_fmt_seconds(eta)}"
        )

    _write_csv(out / "method_results.csv", method_rows)
    _write_csv(out / "scenario_results.csv", scenario_rows)

    passed = [r for r in scenario_rows if r["case_pass"]]
    prop_rt = [float(r["proposed_runtime_ms"]) for r in scenario_rows if r["proposed_runtime_ms"] is not None]
    b4_rt = [float(r["b4_runtime_ms"]) for r in scenario_rows if r["b4_runtime_ms"] is not None]
    prop_mem = [float(r["proposed_peak_rss_mb"]) for r in scenario_rows if r["proposed_peak_rss_mb"] is not None]
    b4_mem = [float(r["b4_peak_rss_mb"]) for r in scenario_rows if r["b4_peak_rss_mb"] is not None]
    reductions = [float(r["candidate_reduction_fraction"]) for r in scenario_rows]

    statistics: dict[str, Any] = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "proposed_runtime_ms": _bootstrap_ci(prop_rt, statistic="median", seed=20260923),
        "b4_runtime_ms": _bootstrap_ci(b4_rt, statistic="median", seed=20260924),
        "proposed_peak_rss_mb": _bootstrap_ci(prop_mem, statistic="median", seed=20260925),
        "b4_peak_rss_mb": _bootstrap_ci(b4_mem, statistic="median", seed=20260926),
    }
    if len(prop_rt) == len(b4_rt) == len(scenario_rows):
        statistics["b4_minus_proposed_runtime_ms"] = _paired_stats(b4_rt, prop_rt, label="B4 - Proposed runtime (ms)", seed=20260927)
    if len(prop_mem) == len(b4_mem) == len(scenario_rows):
        statistics["b4_minus_proposed_peak_rss_mb"] = _paired_stats(b4_mem, prop_mem, label="B4 - Proposed peak RSS (MiB)", seed=20260928)
    write_json(out / "statistics.json", statistics)

    profile_rows: list[dict[str, Any]] = []
    for profile in SCALE_PROFILES:
        rows = [r for r in scenario_rows if r["profile"] == profile.id]
        profile_rows.append({
            "profile": profile.id,
            "n": len(rows),
            "brokers": profile.brokers,
            "publishers": profile.publishers,
            "unique_topologies": len({r["topology_signature"] for r in rows}),
            "path_count_min": min(int(r["source_to_sink_path_count"]) for r in rows),
            "path_count_max": max(int(r["source_to_sink_path_count"]) for r in rows),
            "median_candidate_reduction": float(np.median([float(r["candidate_reduction_fraction"]) for r in rows])),
            "median_proposed_runtime_ms": float(np.median([float(r["proposed_runtime_ms"]) for r in rows if r["proposed_runtime_ms"] is not None])),
            "median_b4_runtime_ms": float(np.median([float(r["b4_runtime_ms"]) for r in rows if r["b4_runtime_ms"] is not None])),
            "median_proposed_peak_rss_mb": float(np.median([float(r["proposed_peak_rss_mb"]) for r in rows if r["proposed_peak_rss_mb"] is not None])),
            "median_b4_peak_rss_mb": float(np.median([float(r["b4_peak_rss_mb"]) for r in rows if r["b4_peak_rss_mb"] is not None])),
            "max_proposed_runtime_ms": max(float(r["proposed_runtime_ms"]) for r in rows if r["proposed_runtime_ms"] is not None),
            "max_b4_runtime_ms": max(float(r["b4_runtime_ms"]) for r in rows if r["b4_runtime_ms"] is not None),
            "all_pass": all(bool(r["case_pass"]) for r in rows),
        })
    _write_csv(out / "profile_summary.csv", profile_rows)

    worker_failures = [r for r in method_rows if r.get("status") in {"timeout", "worker_error"}]
    summary = {
        "stage": "c5c_scale_stress",
        "design_version": "c5c-v1.1-rss-self",
        "scenarios": len(scenario_rows),
        "passed_scenarios": len(passed),
        "all_optimum_parity": all(bool(r["optimum_parity"]) for r in scenario_rows),
        "all_independently_verified": all(bool(r["independent_verification"]) for r in scenario_rows),
        "worker_failures_or_timeouts": len(worker_failures),
        "per_solver_timeout_sec": args.timeout_sec,
        "publishers_max": max(int(r["publishers"]) for r in scenario_rows),
        "brokers_max": max(int(r["brokers"]) for r in scenario_rows),
        "unique_topology_signatures": len({r["topology_signature"] for r in scenario_rows}),
        "path_count_min": min(int(r["source_to_sink_path_count"]) for r in scenario_rows),
        "path_count_max": max(int(r["source_to_sink_path_count"]) for r in scenario_rows),
        "median_candidate_reduction_fraction": float(np.median(reductions)),
        "median_proposed_runtime_ms": float(np.median(prop_rt)) if prop_rt else None,
        "median_b4_runtime_ms": float(np.median(b4_rt)) if b4_rt else None,
        "max_proposed_runtime_ms": max(prop_rt) if prop_rt else None,
        "max_b4_runtime_ms": max(b4_rt) if b4_rt else None,
        "median_proposed_peak_rss_mb": float(np.median(prop_mem)) if prop_mem else None,
        "median_b4_peak_rss_mb": float(np.median(b4_mem)) if b4_mem else None,
        "max_proposed_peak_rss_mb": max(prop_mem) if prop_mem else None,
        "max_b4_peak_rss_mb": max(b4_mem) if b4_mem else None,
        "max_b4_candidates": max(int(r["b4_candidates"]) for r in scenario_rows),
        "max_proposed_variables": max(int(r["proposed_variables"]) for r in scenario_rows),
        "profiles": [p.id for p in SCALE_PROFILES],
        "seeds": list(range(42, 52)),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    summary["c5c_passed"] = bool(
        summary["passed_scenarios"] == summary["scenarios"] == 40
        and summary["all_optimum_parity"]
        and summary["all_independently_verified"]
        and summary["worker_failures_or_timeouts"] == 0
        and summary["publishers_max"] >= 500
        and summary["brokers_max"] >= 32
        and all(bool(r["all_pass"]) and int(r["n"]) == 10 for r in profile_rows)
    )
    write_json(out / "summary.json", summary)

    _write_csv(out / "summary_tables.csv", [
        {"metric": "scenarios_passed", "value": f"{summary['passed_scenarios']}/{summary['scenarios']}"},
        {"metric": "max_publishers", "value": summary["publishers_max"]},
        {"metric": "max_brokers", "value": summary["brokers_max"]},
        {"metric": "unique_topology_signatures", "value": summary["unique_topology_signatures"]},
        {"metric": "path_count_range", "value": f"{summary['path_count_min']}..{summary['path_count_max']}"},
        {"metric": "median_candidate_reduction_fraction", "value": summary["median_candidate_reduction_fraction"]},
        {"metric": "median_proposed_runtime_ms", "value": summary["median_proposed_runtime_ms"]},
        {"metric": "median_b4_runtime_ms", "value": summary["median_b4_runtime_ms"]},
        {"metric": "max_proposed_runtime_ms", "value": summary["max_proposed_runtime_ms"]},
        {"metric": "max_b4_runtime_ms", "value": summary["max_b4_runtime_ms"]},
        {"metric": "median_proposed_peak_rss_mb", "value": summary["median_proposed_peak_rss_mb"]},
        {"metric": "median_b4_peak_rss_mb", "value": summary["median_b4_peak_rss_mb"]},
    ])
    _checksums(out)

    print("\n=== C5C summary ===")
    print(f"scenarios passed: {summary['passed_scenarios']}/{summary['scenarios']}")
    print(f"exact optimum parity: {'PASS' if summary['all_optimum_parity'] else 'FAIL'}")
    print(f"independent repair verification: {'PASS' if summary['all_independently_verified'] else 'FAIL'}")
    print(f"worker failures/timeouts: {summary['worker_failures_or_timeouts']}")
    print(f"scale reached: {summary['brokers_max']} brokers / {summary['publishers_max']} publishers")
    print(f"structural diversity: {summary['unique_topology_signatures']} unique DAGs; paths {summary['path_count_min']}..{summary['path_count_max']}")
    print(f"median candidate reduction vs B4: {summary['median_candidate_reduction_fraction']:.1%}")
    print(f"median runtime: proposed={summary['median_proposed_runtime_ms']:.3f} ms B4={summary['median_b4_runtime_ms']:.3f} ms")
    print(f"max runtime: proposed={summary['max_proposed_runtime_ms']:.3f} ms B4={summary['max_b4_runtime_ms']:.3f} ms")
    print(f"median isolated peak RSS: proposed={summary['median_proposed_peak_rss_mb']:.1f} MiB B4={summary['median_b4_peak_rss_mb']:.1f} MiB")
    print(f"C5C SCALE STRESS: {'PASS' if summary['c5c_passed'] else 'FAIL'}")
    print(f"evidence: {out}")
    return 0 if summary["c5c_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
