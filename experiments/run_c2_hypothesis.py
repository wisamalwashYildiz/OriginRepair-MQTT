from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from time import perf_counter

from originrepair.baselines import (
    solve_b1_downstream_only,
    solve_b2_origin_oblivious,
    solve_b4_exact_unpruned,
)
from originrepair.distinguish import analyze_pair
from originrepair.evidence import write_json
from originrepair.generate import generate_c2_cases
from originrepair.synthesize import exhaustive_optimum, solve_exact_repair
from originrepair.verify import verify_scenario

ROOT = Path(__file__).resolve().parents[1]


def _ms(start: float) -> float:
    return (perf_counter() - start) * 1000.0


def _selected_ids(result) -> str:
    return ";".join(sorted(x.id for x in result.selected))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/c2_hypothesis")
    args = parser.parse_args()
    out = ROOT / args.out
    scenarios_dir = out / "scenarios"
    out.mkdir(parents=True, exist_ok=True)
    scenarios_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    witness_lines: list[str] = []
    cases = generate_c2_cases()

    print("=== OriginRepair-MQTT C2 hypothesis pilot ===")
    print("Design: 40 origin-collision cases (4 semantic variants x seeds 42-51) + 10 separable controls")
    print("B2 is a conceptual origin-erased ablation, not an external literature implementation.")

    for index, scenario in enumerate(cases, start=1):
        family = str(scenario.metadata["family"])
        variant = str(scenario.metadata["variant"])
        seed = int(scenario.metadata["seed"])
        case_id = f"c2_{index:03d}_{family}_{variant}_s{seed}"
        write_json(scenarios_dir / f"{case_id}.json", scenario.canonical_dict())

        baseline = verify_scenario(scenario)
        witness = analyze_pair(scenario, scenario.required_flows[0], scenario.forbidden_flows[0])
        witness_lines.append(
            json.dumps(
                {"case_id": case_id, "scenario_hash": scenario.stable_hash(), **witness.to_dict()},
                sort_keys=True,
            )
        )

        t = perf_counter()
        b1 = solve_b1_downstream_only(scenario)
        b1_ms = _ms(t)

        t = perf_counter()
        b2 = solve_b2_origin_oblivious(scenario)
        b2_ms = _ms(t)

        t = perf_counter()
        proposed = solve_exact_repair(scenario, mode="pruned")
        proposed_ms = _ms(t)

        t = perf_counter()
        b4 = solve_b4_exact_unpruned(scenario)
        b4_ms = _ms(t)

        exhaustive = exhaustive_optimum(scenario, b4.candidates, max_candidates=20)
        b4_parity = (
            proposed.is_sat
            and b4.is_sat
            and proposed.weighted_cost == b4.weighted_cost
            and proposed.edit_count == b4.edit_count
        )
        exhaustive_parity = (
            exhaustive is not None
            and proposed.is_sat
            and proposed.weighted_cost == exhaustive[0]
            and proposed.edit_count == exhaustive[1]
        )
        proposed_verified = bool(proposed.verification and proposed.verification.specification_holds)
        baseline_vulnerable = (
            len(baseline.required_violations) == 0 and len(baseline.forbidden_violations) == 1
        )

        is_collision = family == "origin_collision"
        collision_case_pass = bool(
            is_collision
            and baseline_vulnerable
            and witness.has_origin_collapse
            and b1.status == "unsat"
            and b2.status == "unsat_abstract_conflict"
            and proposed.is_sat
            and proposed_verified
            and b4_parity
            and exhaustive_parity
        )
        control_case_pass = bool(
            (not is_collision)
            and baseline_vulnerable
            and not witness.has_origin_collapse
            and b1.is_sat
            and b2.is_sat
            and proposed.is_sat
            and proposed_verified
            and b4_parity
            and exhaustive_parity
        )

        row = {
            "case_id": case_id,
            "scenario_hash": scenario.stable_hash(),
            "family": family,
            "variant": variant,
            "seed": seed,
            "brokers": len(scenario.brokers),
            "baseline_vulnerable": baseline_vulnerable,
            "origin_collapse": witness.has_origin_collapse,
            "first_collapse_index": witness.first_collapse_index,
            "b1_status": b1.status,
            "b2_status": b2.status,
            "proposed_status": proposed.status,
            "proposed_cost": proposed.weighted_cost,
            "proposed_edits": proposed.edit_count,
            "proposed_selected": _selected_ids(proposed),
            "proposed_verified": proposed_verified,
            "proposed_generated_candidates": proposed.generated_candidate_count,
            "proposed_pruned_candidates": proposed.pruned_candidate_count,
            "proposed_z3_variables": proposed.z3_variables,
            "b4_status": b4.status,
            "b4_cost": b4.weighted_cost,
            "b4_edits": b4.edit_count,
            "b4_candidates": len(b4.candidates),
            "b4_optimum_parity": b4_parity,
            "exhaustive_optimum_parity": exhaustive_parity,
            "b1_runtime_ms": round(b1_ms, 6),
            "b2_runtime_ms": round(b2_ms, 6),
            "proposed_runtime_ms": round(proposed_ms, 6),
            "b4_runtime_ms": round(b4_ms, 6),
            "collision_case_pass": collision_case_pass,
            "control_case_pass": control_case_pass,
        }
        rows.append(row)

        outcome = "PASS" if (collision_case_pass or control_case_pass) else "FAIL"
        print(
            f"[{index:02d}/{len(cases)}] {case_id}: {outcome} | "
            f"collapse={witness.has_origin_collapse} B1={b1.status} B2={b2.status} "
            f"proposed={proposed.status}/cost={proposed.weighted_cost} "
            f"prune={proposed.pruned_candidate_count}/{proposed.generated_candidate_count}"
        )

    fieldnames = list(rows[0].keys())
    with (out / "scenario_results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    (out / "witnesses.jsonl").write_text("\n".join(witness_lines) + "\n", encoding="utf-8")

    collisions = [r for r in rows if r["family"] == "origin_collision"]
    controls = [r for r in rows if r["family"] == "separable_control"]
    advantage = [
        r for r in collisions
        if r["collision_case_pass"]
        and r["b1_status"] == "unsat"
        and r["b2_status"] == "unsat_abstract_conflict"
        and r["proposed_status"] == "sat"
    ]

    summary = {
        "stage": "c2_hypothesis_pilot",
        "design_version": "c2-v1",
        "total_cases": len(rows),
        "collision_cases": len(collisions),
        "separable_controls": len(controls),
        "collision_cases_passed": sum(bool(r["collision_case_pass"]) for r in collisions),
        "control_cases_passed": sum(bool(r["control_case_pass"]) for r in controls),
        "origin_aware_advantage_cases": len(advantage),
        "minimum_advantage_cases_required": 30,
        "all_b4_optimum_parity": all(bool(r["b4_optimum_parity"]) for r in rows),
        "all_exhaustive_optimum_parity": all(bool(r["exhaustive_optimum_parity"]) for r in rows),
        "all_proposed_independently_verified": all(bool(r["proposed_verified"]) for r in rows),
        "total_pruned_candidates_collision": sum(int(r["proposed_pruned_candidates"]) for r in collisions),
        "total_generated_candidates_collision": sum(int(r["proposed_generated_candidates"]) for r in collisions),
        "b2_definition": "terminal local-observation abstraction with original publisher erased; conceptual ablation",
    }
    summary["c2_passed"] = bool(
        len(collisions) >= 30
        and summary["collision_cases_passed"] == len(collisions)
        and len(controls) >= 10
        and summary["control_cases_passed"] == len(controls)
        and summary["origin_aware_advantage_cases"] >= 30
        and summary["all_b4_optimum_parity"]
        and summary["all_exhaustive_optimum_parity"]
        and summary["all_proposed_independently_verified"]
    )
    write_json(out / "summary.json", summary)

    print("\n=== C2 summary ===")
    print(f"collision cases passed: {summary['collision_cases_passed']}/{len(collisions)}")
    print(f"separable controls passed: {summary['control_cases_passed']}/{len(controls)}")
    print(f"origin-aware advantage cases: {summary['origin_aware_advantage_cases']} (required >=30)")
    print(f"B4 optimum parity: {'PASS' if summary['all_b4_optimum_parity'] else 'FAIL'}")
    print(f"exhaustive optimum parity: {'PASS' if summary['all_exhaustive_optimum_parity'] else 'FAIL'}")
    print(f"independent re-verification: {'PASS' if summary['all_proposed_independently_verified'] else 'FAIL'}")
    print(f"C2 HYPOTHESIS PILOT: {'PASS' if summary['c2_passed'] else 'FAIL'}")
    print(f"evidence: {out}")
    return 0 if summary["c2_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
