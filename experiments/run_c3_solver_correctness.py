from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from time import perf_counter

from originrepair.baselines import (
    solve_b0_no_repair,
    solve_b1_downstream_only,
    solve_b2_origin_oblivious,
    solve_b3_greedy_first_block,
    solve_b4_exact_unpruned,
)
from originrepair.evidence import write_json
from originrepair.generate import generate_c3_cases, make_c3_relaxed_counterpart
from originrepair.synthesize import exhaustive_optimum, solve_exact_repair

ROOT = Path(__file__).resolve().parents[1]


def _elapsed_ms(start: float) -> float:
    return (perf_counter() - start) * 1000.0


def _selected_ids(result) -> str:
    return ";".join(sorted(x.id for x in getattr(result, "selected", [])))


def _status_matches_exhaustive(status: str, exhaustive) -> bool:
    return (status == "sat" and exhaustive is not None) or (status == "unsat" and exhaustive is None)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/c3_solver_correctness")
    args = parser.parse_args()
    out = ROOT / args.out
    scenarios_dir = out / "scenarios"
    out.mkdir(parents=True, exist_ok=True)
    scenarios_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    cases = generate_c3_cases()
    print("=== OriginRepair-MQTT C3 exact-solver correctness benchmark ===")
    print("Design: 60 small exact cases = 6 families x seeds 42-51")
    print("Every case is checked against B4 and exhaustive enumeration of the full B4 candidate set.")
    print("B2 remains a conceptual origin-erased quotient-state ablation, not an external implementation.")

    for index, scenario in enumerate(cases, start=1):
        family = str(scenario.metadata["family"])
        seed = int(scenario.metadata["seed"])
        case_id = f"c3_{index:03d}_{family}_s{seed}"
        write_json(scenarios_dir / f"{case_id}.json", scenario.canonical_dict())

        baseline = solve_b0_no_repair(scenario)
        baseline_vulnerable = (
            len(baseline.required_violations) == 0
            and len(baseline.forbidden_violations) == len(scenario.forbidden_flows)
        )

        t = perf_counter()
        b1 = solve_b1_downstream_only(scenario)
        b1_ms = _elapsed_ms(t)

        t = perf_counter()
        b2 = solve_b2_origin_oblivious(scenario)
        b2_ms = _elapsed_ms(t)

        t = perf_counter()
        b3 = solve_b3_greedy_first_block(scenario)
        b3_ms = _elapsed_ms(t)

        t = perf_counter()
        proposed = solve_exact_repair(scenario, mode="pruned")
        proposed_ms = _elapsed_ms(t)

        t = perf_counter()
        b4 = solve_b4_exact_unpruned(scenario)
        b4_ms = _elapsed_ms(t)

        exhaustive = exhaustive_optimum(scenario, b4.candidates, max_candidates=20)
        exhaustive_status = "sat" if exhaustive is not None else "unsat"
        expected_status = str(scenario.metadata["expected_status"])

        status_parity = proposed.status == b4.status == exhaustive_status
        optimum_parity = bool(
            status_parity
            and (
                proposed.status == "unsat"
                or (
                    exhaustive is not None
                    and proposed.weighted_cost == b4.weighted_cost == exhaustive[0]
                    and proposed.edit_count == b4.edit_count == exhaustive[1]
                )
            )
        )
        proposed_verified = bool(
            proposed.status == "unsat"
            or (proposed.verification and proposed.verification.specification_holds)
        )
        b4_verified = bool(
            b4.status == "unsat" or (b4.verification and b4.verification.specification_holds)
        )
        b3_sound = bool(
            b3.status != "sat" or (b3.verification and b3.verification.specification_holds)
        )
        b3_not_better_than_exact = bool(
            proposed.status != "sat"
            or b3.status != "sat"
            or (
                b3.weighted_cost is not None
                and proposed.weighted_cost is not None
                and b3.weighted_cost >= proposed.weighted_cost
            )
        )

        expected_cost = scenario.metadata.get("expected_optimum_cost")
        expected_edits = scenario.metadata.get("expected_optimum_edits")
        expected_optimum_match = bool(
            expected_status == "unsat"
            or (
                proposed.status == "sat"
                and proposed.weighted_cost == int(expected_cost)
                and proposed.edit_count == int(expected_edits)
            )
        )

        relaxed_status = "n/a"
        relaxed_verified = True
        relaxed_cost = None
        if family == "constrained_unrepairable":
            relaxed = make_c3_relaxed_counterpart(scenario)
            relaxed_result = solve_exact_repair(relaxed, mode="pruned")
            relaxed_status = relaxed_result.status
            relaxed_cost = relaxed_result.weighted_cost
            relaxed_verified = bool(
                relaxed_result.is_sat
                and relaxed_result.verification
                and relaxed_result.verification.specification_holds
            )

        b3_expected_sat = family != "constrained_unrepairable"
        b3_expectation = (b3.status == "sat") if b3_expected_sat else True
        case_pass = bool(
            baseline_vulnerable
            and proposed.status == expected_status
            and status_parity
            and optimum_parity
            and proposed_verified
            and b4_verified
            and expected_optimum_match
            and b3_sound
            and b3_not_better_than_exact
            and b3_expectation
            and relaxed_verified
            and (relaxed_status == "sat" if family == "constrained_unrepairable" else True)
        )

        total_paths = sum(int(x) for x in proposed.path_counts.values())
        row = {
            "case_id": case_id,
            "scenario_hash": scenario.stable_hash(),
            "family": family,
            "seed": seed,
            "brokers": len(scenario.brokers),
            "required_flows": len(scenario.required_flows),
            "forbidden_flows": len(scenario.forbidden_flows),
            "baseline_vulnerable": baseline_vulnerable,
            "expected_status": expected_status,
            "proposed_status": proposed.status,
            "proposed_cost": proposed.weighted_cost,
            "proposed_edits": proposed.edit_count,
            "proposed_selected": _selected_ids(proposed),
            "proposed_verified": proposed_verified,
            "proposed_generated_candidates": proposed.generated_candidate_count,
            "proposed_pruned_candidates": proposed.pruned_candidate_count,
            "proposed_z3_variables": proposed.z3_variables,
            "proposed_z3_constraints": proposed.z3_constraints,
            "total_baseline_paths": total_paths,
            "b1_status": b1.status,
            "b2_status": b2.status,
            "b3_status": b3.status,
            "b3_cost": b3.weighted_cost,
            "b3_edits": b3.edit_count,
            "b3_sound": b3_sound,
            "b3_not_better_than_exact": b3_not_better_than_exact,
            "b4_status": b4.status,
            "b4_cost": b4.weighted_cost,
            "b4_edits": b4.edit_count,
            "b4_candidates": len(b4.candidates),
            "exhaustive_status": exhaustive_status,
            "exhaustive_cost": None if exhaustive is None else exhaustive[0],
            "exhaustive_edits": None if exhaustive is None else exhaustive[1],
            "status_parity": status_parity,
            "optimum_parity": optimum_parity,
            "expected_optimum_match": expected_optimum_match,
            "relaxed_status": relaxed_status,
            "relaxed_cost": relaxed_cost,
            "relaxed_verified": relaxed_verified,
            "b1_runtime_ms": round(b1_ms, 6),
            "b2_runtime_ms": round(b2_ms, 6),
            "b3_runtime_ms": round(b3_ms, 6),
            "proposed_runtime_ms": round(proposed_ms, 6),
            "b4_runtime_ms": round(b4_ms, 6),
            "case_pass": case_pass,
        }
        rows.append(row)
        outcome = "PASS" if case_pass else "FAIL"
        print(
            f"[{index:02d}/{len(cases)}] {case_id}: {outcome} | "
            f"expected={expected_status} proposed={proposed.status} "
            f"cost={proposed.weighted_cost} edits={proposed.edit_count} "
            f"B3={b3.status}/{b3.weighted_cost} B4={b4.status}/{b4.weighted_cost} "
            f"exhaustive={exhaustive_status}/{None if exhaustive is None else exhaustive[0]} "
            f"prune={proposed.pruned_candidate_count}/{proposed.generated_candidate_count}"
        )

    with (out / "scenario_results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    families = sorted({str(r["family"]) for r in rows})
    family_summary = {
        family: {
            "cases": sum(r["family"] == family for r in rows),
            "passed": sum(r["family"] == family and bool(r["case_pass"]) for r in rows),
        }
        for family in families
    }
    summary = {
        "stage": "c3_solver_correctness",
        "design_version": "c3-v1",
        "total_cases": len(rows),
        "passed_cases": sum(bool(r["case_pass"]) for r in rows),
        "family_summary": family_summary,
        "all_status_parity": all(bool(r["status_parity"]) for r in rows),
        "all_optimum_parity": all(bool(r["optimum_parity"]) for r in rows),
        "all_expected_optima_match": all(bool(r["expected_optimum_match"]) for r in rows),
        "all_proposed_independently_verified": all(bool(r["proposed_verified"]) for r in rows),
        "all_b4_independently_verified": all(
            (r["b4_status"] == "unsat") or bool(r["optimum_parity"]) for r in rows
        ),
        "all_greedy_sound_when_sat": all(bool(r["b3_sound"]) for r in rows),
        "all_greedy_not_better_than_exact": all(bool(r["b3_not_better_than_exact"]) for r in rows),
        "all_constrained_unsat_relax_to_sat": all(
            r["family"] != "constrained_unrepairable"
            or (r["relaxed_status"] == "sat" and bool(r["relaxed_verified"]))
            for r in rows
        ),
        "max_b4_candidates": max(int(r["b4_candidates"]) for r in rows),
        "max_total_baseline_paths": max(int(r["total_baseline_paths"]) for r in rows),
    }
    summary["c3_passed"] = bool(
        summary["passed_cases"] == summary["total_cases"]
        and summary["all_status_parity"]
        and summary["all_optimum_parity"]
        and summary["all_expected_optima_match"]
        and summary["all_proposed_independently_verified"]
        and summary["all_greedy_sound_when_sat"]
        and summary["all_greedy_not_better_than_exact"]
        and summary["all_constrained_unsat_relax_to_sat"]
    )
    write_json(out / "summary.json", summary)

    print("\n=== C3 summary ===")
    for family in families:
        fs = family_summary[family]
        print(f"{family}: {fs['passed']}/{fs['cases']} PASS")
    print(f"overall cases: {summary['passed_cases']}/{summary['total_cases']}")
    print(f"proposed/B4/exhaustive status parity: {'PASS' if summary['all_status_parity'] else 'FAIL'}")
    print(f"exact optimum parity: {'PASS' if summary['all_optimum_parity'] else 'FAIL'}")
    print(f"independent re-verification: {'PASS' if summary['all_proposed_independently_verified'] else 'FAIL'}")
    print(f"greedy soundness: {'PASS' if summary['all_greedy_sound_when_sat'] else 'FAIL'}")
    print(f"constrained-UNSAT relaxation oracle: {'PASS' if summary['all_constrained_unsat_relax_to_sat'] else 'FAIL'}")
    print(f"C3 SOLVER CORRECTNESS: {'PASS' if summary['c3_passed'] else 'FAIL'}")
    print(f"evidence: {out}")
    return 0 if summary["c3_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
