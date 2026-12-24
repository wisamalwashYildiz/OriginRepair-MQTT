from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

import numpy as np
import psutil
from scipy.stats import rankdata, wilcoxon

from originrepair.baselines import (
    OriginObliviousResult,
    solve_b0_no_repair,
    solve_b1_downstream_only,
    solve_b2_origin_oblivious,
    solve_b3_greedy_first_block,
    solve_b4_exact_unpruned,
)
from originrepair.evidence import environment_manifest, sha256_file, write_json
from originrepair.main_benchmark import PROFILES, generate_c5a_cases
from originrepair.model import Flow, Scenario
from originrepair.synthesize import SynthesisResult, materialize_repair, solve_exact_repair
from originrepair.verify import explain_flow, verify_scenario

ROOT = Path(__file__).resolve().parents[1]


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({k for row in rows for k in row}) if rows else []
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _fmt_seconds(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds/60.0:.1f}m"
    return f"{seconds/3600.0:.1f}h"


def _timed_call(fn: Callable[[], Any], *, sample_s: float = 0.005) -> tuple[Any, float, float, float]:
    """Return result, wall-ms, observed peak RSS MiB, and RSS delta MiB."""
    process = psutil.Process(os.getpid())
    start_rss = process.memory_info().rss
    peak = [start_rss]
    stop = threading.Event()

    def sampler() -> None:
        while not stop.wait(sample_s):
            try:
                peak[0] = max(peak[0], process.memory_info().rss)
            except psutil.Error:
                pass

    thread = threading.Thread(target=sampler, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    try:
        result = fn()
    finally:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        try:
            peak[0] = max(peak[0], process.memory_info().rss)
        except psutil.Error:
            pass
        stop.set()
        thread.join(timeout=0.1)
    end_rss = process.memory_info().rss
    mib = 1024.0 * 1024.0
    return result, elapsed_ms, peak[0] / mib, (end_rss - start_rss) / mib


def _background_flows(scenario: Scenario) -> list[Flow]:
    return [Flow(**x) for x in scenario.metadata.get("background_flows", [])]


def _background_metrics(scenario: Scenario) -> tuple[int, int, float]:
    flows = _background_flows(scenario)
    if not flows:
        return 0, 0, 0.0
    delivered = sum(explain_flow(scenario, f).delivered for f in flows)
    denied = len(flows) - delivered
    return len(flows), denied, denied / len(flows)


def _normalize_method(method: str, result: Any, scenario: Scenario) -> dict[str, Any]:
    row: dict[str, Any] = {
        "method": method,
        "status": None,
        "weighted_cost": None,
        "edit_count": None,
        "generated_candidate_count": None,
        "pruned_candidate_count": None,
        "candidate_count": None,
        "z3_variables": None,
        "z3_constraints": None,
        "security_success": None,
        "required_preservation": None,
        "collateral_background_total": None,
        "collateral_denied": None,
        "collateral_denial_rate": None,
        "independent_verification": None,
    }

    repaired: Scenario | None = None
    verification = None

    if method == "B0":
        verification = result
        row["status"] = "vulnerable" if result.forbidden_violations else "safe"
        repaired = scenario
    elif method == "B2":
        assert isinstance(result, OriginObliviousResult)
        row["status"] = result.status
        row["b2_conflict_count"] = len(result.conflicts)
        if result.synthesis is not None:
            syn = result.synthesis
            row.update({
                "weighted_cost": syn.weighted_cost,
                "edit_count": syn.edit_count,
                "generated_candidate_count": syn.generated_candidate_count,
                "pruned_candidate_count": syn.pruned_candidate_count,
                "candidate_count": len(syn.candidates),
                "z3_variables": syn.z3_variables,
                "z3_constraints": syn.z3_constraints,
            })
            verification = syn.verification
            if syn.status == "sat":
                repaired = materialize_repair(scenario, syn.selected)
    else:
        row["status"] = result.status
        row["weighted_cost"] = result.weighted_cost
        row["edit_count"] = result.edit_count
        row["candidate_count"] = len(result.candidates)
        if isinstance(result, SynthesisResult):
            row["generated_candidate_count"] = result.generated_candidate_count
            row["pruned_candidate_count"] = result.pruned_candidate_count
            row["z3_variables"] = result.z3_variables
            row["z3_constraints"] = result.z3_constraints
        else:
            row["iterations"] = result.iterations
        verification = result.verification
        if result.status == "sat":
            repaired = materialize_repair(scenario, result.selected)

    if verification is not None:
        req_total = max(1, len(scenario.required_flows))
        forb_total = max(1, len(scenario.forbidden_flows))
        row["required_preservation"] = 1.0 - len(verification.required_violations) / req_total
        row["security_success"] = 1.0 - len(verification.forbidden_violations) / forb_total
        row["independent_verification"] = bool(verification.specification_holds)

    if repaired is not None:
        bg_total, bg_denied, bg_rate = _background_metrics(repaired)
        row["collateral_background_total"] = bg_total
        row["collateral_denied"] = bg_denied
        row["collateral_denial_rate"] = bg_rate

    return row


def _bootstrap_ci(values: list[float], *, statistic: str, seed: int = 20260920, reps: int = 4000) -> dict[str, float | int | str | None]:
    if not values:
        return {"n": 0, "statistic": statistic, "estimate": None, "ci95_low": None, "ci95_high": None}
    arr = np.asarray(values, dtype=float)
    stat_fn = np.mean if statistic == "mean" else np.median
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(reps, len(arr)))
    samples = arr[idx]
    estimates = stat_fn(samples, axis=1)
    lo, hi = np.quantile(estimates, [0.025, 0.975])
    return {
        "n": int(len(arr)),
        "statistic": statistic,
        "estimate": float(stat_fn(arr)),
        "ci95_low": float(lo),
        "ci95_high": float(hi),
        "bootstrap_reps": reps,
    }


def _rank_biserial(differences: list[float]) -> float | None:
    nonzero = np.asarray([x for x in differences if x != 0], dtype=float)
    if len(nonzero) == 0:
        return None
    ranks = rankdata(np.abs(nonzero), method="average")
    pos = float(ranks[nonzero > 0].sum())
    neg = float(ranks[nonzero < 0].sum())
    denom = pos + neg
    return None if denom == 0 else (pos - neg) / denom


def _paired_stats(a: list[float], b: list[float], *, label: str) -> dict[str, Any]:
    """Paired a-b statistics; positive deltas mean A is larger than B."""
    if len(a) != len(b):
        raise ValueError("paired vectors have different lengths")
    diffs = [x - y for x, y in zip(a, b)]
    try:
        w = wilcoxon(a, b, alternative="two-sided", zero_method="wilcox")
        p = float(w.pvalue)
        statistic = float(w.statistic)
    except ValueError:
        p = 1.0
        statistic = 0.0
    return {
        "label": label,
        "n": len(diffs),
        "delta_mean_bootstrap": _bootstrap_ci(diffs, statistic="mean"),
        "delta_median_bootstrap": _bootstrap_ci(diffs, statistic="median", seed=20260921),
        "wilcoxon_statistic": statistic,
        "wilcoxon_p_two_sided": p,
        "rank_biserial_effect": _rank_biserial(diffs),
        "positive_delta_fraction": sum(x > 0 for x in diffs) / len(diffs) if diffs else None,
        "zero_delta_fraction": sum(x == 0 for x in diffs) / len(diffs) if diffs else None,
    }


def _checksums(root: Path) -> None:
    rows: list[str] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "checksums_sha256.txt"):
        rows.append(f"{sha256_file(path)}  {path.relative_to(root).as_posix()}")
    (root / "checksums_sha256.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/c5a_medium_main_v070")
    args = parser.parse_args()

    out = ROOT / args.out
    if out.exists():
        raise SystemExit(f"Refusing to overwrite completed/partial benchmark directory: {out}")
    out.mkdir(parents=True)

    cases = generate_c5a_cases()
    if len(cases) != 100:
        raise AssertionError(f"C5A corpus size changed unexpectedly: {len(cases)}")
    hashes = [s.stable_hash() for s in cases]
    if len(set(hashes)) != len(hashes):
        raise AssertionError("C5A corpus contains duplicate scenario hashes")

    env = environment_manifest(ROOT)
    env.update({"stage": "c5a_medium_main", "design_version": "c5a-v1"})
    write_json(out / "environment.json", env)

    manifest: list[dict[str, Any]] = []
    for i, scenario in enumerate(cases, start=1):
        path = out / "scenarios" / f"{i:03d}_{scenario.metadata['profile']}_{scenario.metadata['case_class']}_s{scenario.metadata['seed']}.json"
        write_json(path, scenario.canonical_dict())
        manifest.append({
            "index": i,
            "scenario_hash": scenario.stable_hash(),
            "seed": scenario.metadata["seed"],
            "profile": scenario.metadata["profile"],
            "case_class": scenario.metadata["case_class"],
            "brokers": scenario.metadata["brokers"],
            "publishers": scenario.metadata["publishers"],
            "subscribers": scenario.metadata["subscribers"],
            "topology": scenario.metadata["topology"],
            "topic_mode": scenario.metadata["topic_mode"],
            "required_flows": len(scenario.required_flows),
            "forbidden_flows": len(scenario.forbidden_flows),
            "background_flows": len(_background_flows(scenario)),
            "scenario_file": path.relative_to(out).as_posix(),
        })
    _write_csv(out / "scenarios_manifest.csv", manifest)

    method_rows: list[dict[str, Any]] = []
    scenario_rows: list[dict[str, Any]] = []
    started = time.perf_counter()

    print("=== OriginRepair-MQTT C5A medium main benchmark ===")
    print("Design   : 100 deterministic scenarios = 5 workload profiles x collision/separable x seeds 42-51")
    print("Methods  : B0, B1, B2, B3, B4, OriginRepair-MQTT exact/pruned")
    print("Metrics  : feasibility, soundness, weighted cost, collateral denial, candidate reduction, runtime, observed RSS")
    print("Rule     : every SAT repair is independently re-verified by the canonical semantic oracle")

    for i, scenario in enumerate(cases, start=1):
        case_class = str(scenario.metadata["case_class"])
        profile = str(scenario.metadata["profile"])
        seed = int(scenario.metadata["seed"])

        baseline = verify_scenario(scenario)
        bg = _background_flows(scenario)
        baseline_bg_delivered = sum(explain_flow(scenario, f).delivered for f in bg)
        baseline_admitted = (
            len(baseline.required_violations) == 0
            and len(baseline.forbidden_violations) == len(scenario.forbidden_flows)
            and baseline_bg_delivered == len(bg)
        )
        if not baseline_admitted:
            raise AssertionError(f"C5A admission failed for {profile}/{case_class}/seed={seed}")

        calls: dict[str, Callable[[], Any]] = {
            "B0": lambda s=scenario: solve_b0_no_repair(s),
            "B1": lambda s=scenario: solve_b1_downstream_only(s),
            "B2": lambda s=scenario: solve_b2_origin_oblivious(s),
            "B3": lambda s=scenario: solve_b3_greedy_first_block(s),
            "Proposed": lambda s=scenario: solve_exact_repair(s, mode="pruned"),
            "B4": lambda s=scenario: solve_b4_exact_unpruned(s),
        }
        order = list(calls)
        np.random.default_rng(seed * 1000 + i).shuffle(order)
        results: dict[str, Any] = {}
        records: dict[str, dict[str, Any]] = {}
        for method in order:
            result, runtime_ms, peak_rss_mb, rss_delta_mb = _timed_call(calls[method])
            results[method] = result
            rec = _normalize_method(method, result, scenario)
            rec.update({
                "index": i,
                "scenario_hash": scenario.stable_hash(),
                "seed": seed,
                "profile": profile,
                "case_class": case_class,
                "brokers": scenario.metadata["brokers"],
                "publishers": scenario.metadata["publishers"],
                "subscribers": scenario.metadata["subscribers"],
                "topology": scenario.metadata["topology"],
                "topic_mode": scenario.metadata["topic_mode"],
                "runtime_ms": round(runtime_ms, 6),
                "observed_peak_rss_mb": round(peak_rss_mb, 6),
                "rss_delta_mb": round(rss_delta_mb, 6),
                "execution_order": order.index(method) + 1,
            })
            records[method] = rec
            method_rows.append(rec)

        proposed: SynthesisResult = results["Proposed"]
        b4: SynthesisResult = results["B4"]
        b1: SynthesisResult = results["B1"]
        b2: OriginObliviousResult = results["B2"]
        b3 = results["B3"]

        optimum_parity = bool(
            proposed.status == b4.status == "sat"
            and proposed.weighted_cost == b4.weighted_cost
            and proposed.edit_count == b4.edit_count
        )
        expected_b1 = str(scenario.metadata["admission_expected_b1"])
        expected_b2 = str(scenario.metadata["admission_expected_b2"])
        b1_expected = b1.status == expected_b1
        b2_expected = b2.status == expected_b2
        proposed_sound = bool(proposed.verification and proposed.verification.specification_holds)
        b4_sound = bool(b4.verification and b4.verification.specification_holds)
        b3_sound = bool(b3.status == "sat" and b3.verification and b3.verification.specification_holds)
        greedy_not_better = bool(
            b3.status != "sat"
            or proposed.weighted_cost is None
            or b3.weighted_cost is None
            or b3.weighted_cost >= proposed.weighted_cost
        )
        sep_collateral_signal = True
        if case_class == "separable":
            sep_collateral_signal = bool(
                records["B1"]["collateral_denial_rate"] is not None
                and records["B1"]["collateral_denial_rate"] > records["Proposed"]["collateral_denial_rate"]
            )

        case_pass = bool(
            baseline_admitted
            and proposed_sound
            and b4_sound
            and b3_sound
            and optimum_parity
            and b1_expected
            and b2_expected
            and greedy_not_better
            and sep_collateral_signal
        )
        scenario_rows.append({
            "index": i,
            "scenario_hash": scenario.stable_hash(),
            "seed": seed,
            "profile": profile,
            "case_class": case_class,
            "baseline_admitted": baseline_admitted,
            "b1_expected": b1_expected,
            "b2_expected": b2_expected,
            "proposed_status": proposed.status,
            "proposed_cost": proposed.weighted_cost,
            "proposed_edits": proposed.edit_count,
            "proposed_generated_candidates": proposed.generated_candidate_count,
            "proposed_pruned_candidates": proposed.pruned_candidate_count,
            "proposed_variables": proposed.z3_variables,
            "b4_cost": b4.weighted_cost,
            "b4_edits": b4.edit_count,
            "b4_candidates": len(b4.candidates),
            "optimum_parity": optimum_parity,
            "proposed_sound": proposed_sound,
            "b4_sound": b4_sound,
            "b3_sound": b3_sound,
            "b3_not_better_than_exact": greedy_not_better,
            "separable_collateral_signal": sep_collateral_signal,
            "case_pass": case_pass,
        })

        elapsed = time.perf_counter() - started
        eta = (elapsed / i) * (len(cases) - i)
        reduction = 1.0 - (proposed.z3_variables / len(b4.candidates)) if b4.candidates else 0.0
        print(
            f"[{i:03d}/100] {profile:<22} {case_class:<9} "
            f"{'PASS' if case_pass else 'FAIL'} | P={proposed.status}/cost={proposed.weighted_cost} "
            f"B1={b1.status} B2={b2.status} B3={b3.status}/{b3.weighted_cost} "
            f"vars={proposed.z3_variables}/{len(b4.candidates)} red={reduction:.1%} | "
            f"elapsed={_fmt_seconds(elapsed)} ETA={_fmt_seconds(eta)}"
        )

        _write_csv(out / "method_results_partial.csv", method_rows)
        _write_csv(out / "scenario_results_partial.csv", scenario_rows)

    _write_csv(out / "method_results.csv", method_rows)
    _write_csv(out / "scenario_results.csv", scenario_rows)

    by_key = {(r["scenario_hash"], r["method"]): r for r in method_rows}
    scenario_hashes = [r["scenario_hash"] for r in scenario_rows]
    prop_runtime = [float(by_key[(h, "Proposed")]["runtime_ms"]) for h in scenario_hashes]
    b4_runtime = [float(by_key[(h, "B4")]["runtime_ms"]) for h in scenario_hashes]
    prop_vars = [float(by_key[(h, "Proposed")]["z3_variables"] or 0) for h in scenario_hashes]
    b4_vars = [float(by_key[(h, "B4")]["candidate_count"] or 0) for h in scenario_hashes]

    separable_hashes = [r["scenario_hash"] for r in scenario_rows if r["case_class"] == "separable"]
    b1_cost = [float(by_key[(h, "B1")]["weighted_cost"]) for h in separable_hashes]
    prop_cost_sep = [float(by_key[(h, "Proposed")]["weighted_cost"]) for h in separable_hashes]
    b1_collateral = [float(by_key[(h, "B1")]["collateral_denial_rate"]) for h in separable_hashes]
    prop_collateral = [float(by_key[(h, "Proposed")]["collateral_denial_rate"]) for h in separable_hashes]

    statistics = {
        "proposed_vs_b4_runtime_ms_b4_minus_proposed": _paired_stats(b4_runtime, prop_runtime, label="B4 - Proposed runtime (ms)"),
        "b4_vs_proposed_candidate_count_b4_minus_proposed": _paired_stats(b4_vars, prop_vars, label="B4 candidates - Proposed Z3 variables"),
        "separable_b1_vs_proposed_weighted_cost": _paired_stats(b1_cost, prop_cost_sep, label="B1 - Proposed weighted cost"),
        "separable_b1_vs_proposed_collateral_rate": _paired_stats(b1_collateral, prop_collateral, label="B1 - Proposed collateral denial rate"),
        "proposed_runtime_ms": _bootstrap_ci(prop_runtime, statistic="median"),
        "b4_runtime_ms": _bootstrap_ci(b4_runtime, statistic="median", seed=20260922),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(out / "statistics.json", statistics)

    collision_rows = [r for r in scenario_rows if r["case_class"] == "collision"]
    separable_rows = [r for r in scenario_rows if r["case_class"] == "separable"]
    summary = {
        "stage": "c5a_medium_main",
        "design_version": "c5a-v1",
        "scenarios": len(scenario_rows),
        "passed_scenarios": sum(bool(r["case_pass"]) for r in scenario_rows),
        "collision_cases": len(collision_rows),
        "separable_cases": len(separable_rows),
        "all_optimum_parity": all(bool(r["optimum_parity"]) for r in scenario_rows),
        "all_proposed_sound": all(bool(r["proposed_sound"]) for r in scenario_rows),
        "all_b4_sound": all(bool(r["b4_sound"]) for r in scenario_rows),
        "all_b3_sound": all(bool(r["b3_sound"]) for r in scenario_rows),
        "all_expected_b1": all(bool(r["b1_expected"]) for r in scenario_rows),
        "all_expected_b2": all(bool(r["b2_expected"]) for r in scenario_rows),
        "collision_b1_unsat": sum(by_key[(r["scenario_hash"], "B1")]["status"] == "unsat" for r in collision_rows),
        "collision_b2_conflict": sum(by_key[(r["scenario_hash"], "B2")]["status"] == "unsat_abstract_conflict" for r in collision_rows),
        "separable_b1_sat": sum(by_key[(r["scenario_hash"], "B1")]["status"] == "sat" for r in separable_rows),
        "separable_b2_sat": sum(by_key[(r["scenario_hash"], "B2")]["status"] == "sat" for r in separable_rows),
        "max_b4_candidates": int(max(b4_vars)),
        "max_proposed_z3_variables": int(max(prop_vars)),
        "median_candidate_reduction_fraction": float(np.median([1.0 - p / b if b else 0.0 for p, b in zip(prop_vars, b4_vars)])),
        "median_proposed_runtime_ms": float(np.median(prop_runtime)),
        "median_b4_runtime_ms": float(np.median(b4_runtime)),
        "median_separable_b1_cost": float(np.median(b1_cost)),
        "median_separable_proposed_cost": float(np.median(prop_cost_sep)),
        "median_separable_b1_collateral_rate": float(np.median(b1_collateral)),
        "median_separable_proposed_collateral_rate": float(np.median(prop_collateral)),
        "profiles": [p.id for p in PROFILES],
        "seeds": list(range(42, 52)),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    summary["c5a_passed"] = bool(
        summary["passed_scenarios"] == summary["scenarios"]
        and summary["all_optimum_parity"]
        and summary["all_proposed_sound"]
        and summary["all_b4_sound"]
        and summary["all_b3_sound"]
        and summary["all_expected_b1"]
        and summary["all_expected_b2"]
        and summary["collision_b1_unsat"] == summary["collision_cases"]
        and summary["collision_b2_conflict"] == summary["collision_cases"]
        and summary["separable_b1_sat"] == summary["separable_cases"]
        and summary["separable_b2_sat"] == summary["separable_cases"]
    )
    write_json(out / "summary.json", summary)

    summary_rows = [
        {"metric": "scenarios_passed", "value": f"{summary['passed_scenarios']}/{summary['scenarios']}"},
        {"metric": "collision_B1_UNSAT", "value": f"{summary['collision_b1_unsat']}/{summary['collision_cases']}"},
        {"metric": "collision_B2_origin_erased_conflict", "value": f"{summary['collision_b2_conflict']}/{summary['collision_cases']}"},
        {"metric": "exact_optimum_parity", "value": str(summary["all_optimum_parity"])},
        {"metric": "median_candidate_reduction_fraction", "value": summary["median_candidate_reduction_fraction"]},
        {"metric": "median_proposed_runtime_ms", "value": summary["median_proposed_runtime_ms"]},
        {"metric": "median_B4_runtime_ms", "value": summary["median_b4_runtime_ms"]},
        {"metric": "median_separable_B1_cost", "value": summary["median_separable_b1_cost"]},
        {"metric": "median_separable_proposed_cost", "value": summary["median_separable_proposed_cost"]},
        {"metric": "median_separable_B1_collateral_rate", "value": summary["median_separable_b1_collateral_rate"]},
        {"metric": "median_separable_proposed_collateral_rate", "value": summary["median_separable_proposed_collateral_rate"]},
    ]
    _write_csv(out / "summary_tables.csv", summary_rows)

    _checksums(out)

    print("\n=== C5A summary ===")
    print(f"scenarios passed: {summary['passed_scenarios']}/{summary['scenarios']}")
    print(f"collision B1 downstream-only UNSAT: {summary['collision_b1_unsat']}/{summary['collision_cases']}")
    print(f"collision B2 origin-erased conflict: {summary['collision_b2_conflict']}/{summary['collision_cases']}")
    print(f"separable B1/B2 SAT: {summary['separable_b1_sat']}/{summary['separable_cases']} ; {summary['separable_b2_sat']}/{summary['separable_cases']}")
    print(f"proposed/B4 exact optimum parity: {'PASS' if summary['all_optimum_parity'] else 'FAIL'}")
    print(f"independent repair verification: {'PASS' if summary['all_proposed_sound'] and summary['all_b4_sound'] else 'FAIL'}")
    print(f"median candidate reduction vs B4: {summary['median_candidate_reduction_fraction']:.1%}")
    print(f"median runtime: proposed={summary['median_proposed_runtime_ms']:.3f} ms B4={summary['median_b4_runtime_ms']:.3f} ms")
    print(f"separable median weighted cost: B1={summary['median_separable_b1_cost']:.1f} proposed={summary['median_separable_proposed_cost']:.1f}")
    print(f"separable median collateral denial: B1={summary['median_separable_b1_collateral_rate']:.1%} proposed={summary['median_separable_proposed_collateral_rate']:.1%}")
    print(f"C5A MEDIUM MAIN BENCHMARK: {'PASS' if summary['c5a_passed'] else 'FAIL'}")
    print(f"evidence: {out}")
    return 0 if summary["c5a_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
