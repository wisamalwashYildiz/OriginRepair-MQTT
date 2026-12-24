from __future__ import annotations

import argparse
from pathlib import Path

from originrepair.distinguish import analyze_pair
from originrepair.evidence import write_json
from originrepair.model import load_scenario
from originrepair.synthesize import exhaustive_optimum, solve_exact_repair
from originrepair.verify import verify_scenario

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/m1_repair")
    args = parser.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)

    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    baseline = verify_scenario(scenario)
    required = scenario.required_flows[0]
    forbidden = scenario.forbidden_flows[0]
    witness = analyze_pair(scenario, required, forbidden)

    downstream = solve_exact_repair(
        scenario,
        allowed_site_ids={"B2.bridge_acl"},
        mode="pruned",
    )
    proposed = solve_exact_repair(scenario, mode="pruned")
    b4 = solve_exact_repair(scenario, mode="unpruned")
    exhaustive = exhaustive_optimum(scenario, b4.candidates)

    write_json(out / "baseline.json", baseline.to_dict())
    write_json(out / "distinguishability.json", witness.to_dict())
    write_json(out / "downstream_only.json", downstream.to_dict())
    write_json(out / "proposed_exact.json", proposed.to_dict())
    write_json(out / "b4_exact_unpruned.json", b4.to_dict())
    write_json(
        out / "exhaustive_oracle.json",
        {
            "best": None
            if exhaustive is None
            else {
                "weighted_cost": exhaustive[0],
                "edit_count": exhaustive[1],
                "selected_ids": list(exhaustive[2]),
            }
        },
    )

    b2_site = next(x for x in witness.site_assessments if x.site_id == "B2.bridge_acl")
    b1_site = next(x for x in witness.site_assessments if x.site_id == "B1.publisher_acl")

    proposed_ids = tuple(sorted(x.id for x in proposed.selected))
    b4_ids = tuple(sorted(x.id for x in b4.selected))
    exhaustive_ok = (
        exhaustive is not None
        and proposed.weighted_cost == exhaustive[0]
        and proposed.edit_count == exhaustive[1]
        and proposed_ids == exhaustive[2]
    )
    b4_parity = (
        proposed.is_sat
        and b4.is_sat
        and proposed.weighted_cost == b4.weighted_cost
        and proposed.edit_count == b4.edit_count
        and proposed_ids == b4_ids
    )

    passed = all(
        [
            len(baseline.required_violations) == 0,
            len(baseline.forbidden_violations) == 1,
            witness.has_origin_collapse,
            b1_site.classification == "separable",
            b2_site.classification == "origin_indistinguishable",
            downstream.status == "unsat",
            proposed.is_sat,
            proposed.weighted_cost == 1,
            proposed.edit_count == 1,
            proposed.verification is not None,
            proposed.verification.specification_holds if proposed.verification else False,
            b4_parity,
            exhaustive_ok,
        ]
    )

    status = {
        "stage": "m1_origin_repair_pilot",
        "scenario_hash": scenario.stable_hash(),
        "baseline_required_delivered": len(baseline.required) - len(baseline.required_violations),
        "baseline_forbidden_delivered": len(baseline.forbidden_violations),
        "origin_collapse_detected": witness.has_origin_collapse,
        "upstream_site": b1_site.classification,
        "downstream_site": b2_site.classification,
        "downstream_only_status": downstream.status,
        "proposed_status": proposed.status,
        "proposed_weighted_cost": proposed.weighted_cost,
        "proposed_edit_count": proposed.edit_count,
        "proposed_selected": [x.to_dict() for x in proposed.selected],
        "independent_reverification_passed": bool(
            proposed.verification and proposed.verification.specification_holds
        ),
        "b4_optimum_parity": b4_parity,
        "exhaustive_optimum_parity": exhaustive_ok,
        "m1_full_pilot_passed": passed,
    }
    write_json(out / "status.json", status)

    print("=== OriginRepair-MQTT M1 full origin-repair pilot ===")
    print(f"scenario_hash: {scenario.stable_hash()}")
    print(
        f"baseline: required delivered={len(baseline.required)-len(baseline.required_violations)}/{len(baseline.required)}; "
        f"forbidden delivered={len(baseline.forbidden_violations)}/{len(baseline.forbidden)}"
    )
    print(
        f"distinguishability: collapse={witness.has_origin_collapse}; "
        f"B1.publisher_acl={b1_site.classification}; B2.bridge_acl={b2_site.classification}"
    )
    print(f"downstream-only exact repair: {downstream.status.upper()}")
    print(
        f"origin-aware exact repair: {proposed.status.upper()}; cost={proposed.weighted_cost}; edits={proposed.edit_count}"
    )
    for edit in proposed.selected:
        print(
            f"  selected: site={edit.site_id} broker={edit.broker} principal={edit.principal} "
            f"op={edit.operation} topic={edit.topic_filter} cost={edit.cost}"
        )
    if proposed.verification is not None:
        print(
            "independent re-verification: "
            f"required violations={len(proposed.verification.required_violations)}; "
            f"forbidden violations={len(proposed.verification.forbidden_violations)}"
        )
    print(f"B4 exact/no-pruning optimum parity: {'PASS' if b4_parity else 'FAIL'}")
    print(f"exhaustive tiny-instance optimum parity: {'PASS' if exhaustive_ok else 'FAIL'}")
    print(f"M1 FULL PILOT: {'PASS' if passed else 'FAIL'}")
    print(f"evidence: {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
