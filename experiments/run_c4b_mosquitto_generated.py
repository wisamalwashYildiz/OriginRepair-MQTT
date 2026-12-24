from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from originrepair.baselines import solve_b1_downstream_only
from originrepair.evidence import environment_manifest, sha256_file, write_json
from originrepair.mosquitto_adapter import (
    MosquittoReplayError,
    locate_mosquitto,
    replay_scenario,
    validate_replay_subset,
)
from originrepair.replay_cases import generate_c4b_cases
from originrepair.synthesize import materialize_repair, solve_exact_repair
from originrepair.verify import verify_scenario

ROOT = Path(__file__).resolve().parents[1]


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({k for row in rows for k in row}) if rows else []
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _fmt_seconds(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes = seconds / 60.0
    if minutes < 60:
        return f"{minutes:.1f}m"
    return f"{minutes/60.0:.1f}h"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/c4b_mosquitto_generated_v060")
    parser.add_argument("--mosquitto", default=None)
    parser.add_argument("--timeout", type=float, default=1.25)
    args = parser.parse_args()

    out = ROOT / args.out
    if out.exists():
        raise SystemExit(f"Refusing to overwrite completed/partial replay directory: {out}")
    out.mkdir(parents=True)

    tools = locate_mosquitto(args.mosquitto)
    cases = generate_c4b_cases()
    if len(cases) != 100:
        raise AssertionError(f"C4B corpus size changed unexpectedly: {len(cases)}")

    hashes = [s.stable_hash() for s in cases]
    if len(set(hashes)) != len(hashes):
        raise AssertionError("C4B corpus contains duplicate scenario hashes")

    manifest_rows: list[dict] = []
    for i, scenario in enumerate(cases, start=1):
        scenario_path = out / "scenarios" / f"{i:03d}_{scenario.metadata['case_id']}.json"
        write_json(scenario_path, scenario.canonical_dict())
        manifest_rows.append({
            "index": i,
            "case_id": scenario.metadata["case_id"],
            "seed": scenario.metadata["seed"],
            "variant": scenario.metadata["variant"],
            "scenario_hash": scenario.stable_hash(),
            "broker_count": scenario.metadata["broker_count"],
            "collision_expected": scenario.metadata["collision_expected"],
            "rewrite": scenario.metadata["rewrite"],
            "wildcard_plus": scenario.metadata["wildcard_plus"],
            "wildcard_hash": scenario.metadata["wildcard_hash"],
            "scenario_file": scenario_path.relative_to(out).as_posix(),
        })
    _write_csv(out / "scenarios_manifest.csv", manifest_rows)

    env = environment_manifest(ROOT)
    env.update({
        "mosquitto_binary": str(tools.broker),
        "mosquitto_version": tools.version,
        "stage": "c4b_real_mosquitto_generated",
    })
    write_json(out / "environment.json", env)

    rows: list[dict] = []
    deployment_rows: list[dict] = []
    repair_rows: list[dict] = []
    mismatch_rows: list[dict] = []
    family_stats: dict[str, dict[str, int]] = defaultdict(lambda: {
        "cases": 0, "decisions": 0, "agreements": 0, "mismatches": 0
    })

    print("=== OriginRepair-MQTT C4B generated real Mosquitto validation ===")
    print(f"Mosquitto: {tools.broker}")
    print(f"Version  : {tools.version}")
    print("Design   : 100 deterministic scenarios x baseline/repaired = 200 fresh deployments; 400 flow decisions")
    print("Coverage : 10 variants; 2-4 brokers; exact/+/# filters; prefix rewrite; collision + separable controls")
    print("Gate     : >=99.9% model-to-broker agreement, every mismatch audited; this 400-decision design therefore requires 0 mismatches")
    print("Rule     : required flow traverses first on every deployment; otherwise blocked observations are discarded as infrastructure failure.")

    started = time.perf_counter()
    for i, scenario in enumerate(cases, start=1):
        validate_replay_subset(scenario)
        variant = str(scenario.metadata["variant"])
        collision = bool(scenario.metadata["collision_expected"])

        base_report = verify_scenario(scenario)
        if base_report.required_violations or len(base_report.forbidden_violations) != len(scenario.forbidden_flows):
            raise AssertionError(f"generated replay case {scenario.metadata['case_id']} is not vulnerable as designed")

        if collision:
            repair = solve_exact_repair(scenario, mode="pruned")
            repair_label = "origin_aware_exact"
        else:
            repair = solve_b1_downstream_only(scenario)
            repair_label = "downstream_exact"

        if repair.status != "sat" or repair.verification is None or not repair.verification.specification_holds:
            raise AssertionError(
                f"repair failed for {scenario.metadata['case_id']} ({variant}): {repair.status}"
            )
        repaired = materialize_repair(scenario, repair.selected)
        validate_replay_subset(repaired)

        repair_rows.append({
            "case_id": scenario.metadata["case_id"],
            "seed": scenario.metadata["seed"],
            "variant": variant,
            "collision_expected": collision,
            "method": repair_label,
            "status": repair.status,
            "weighted_cost": repair.weighted_cost,
            "edit_count": repair.edit_count,
            "selected_site_ids": json.dumps([x.site_id for x in repair.selected]),
            "selected_ids": json.dumps([x.id for x in repair.selected]),
            "generated_candidate_count": repair.generated_candidate_count,
            "pruned_candidate_count": repair.pruned_candidate_count,
        })

        case_agreements = 0
        case_decisions = 0
        for phase, deployed in (("baseline", scenario), ("repaired", repaired)):
            deployment_id = f"c4b_{i:03d}_{scenario.metadata['case_id']}_{phase}"
            dep_dir = out / "deployments" / deployment_id
            try:
                decisions, bundle = replay_scenario(
                    deployed,
                    tools,
                    dep_dir,
                    deployment_id=deployment_id,
                    phase=phase,
                    timeout_s=args.timeout,
                )
            except MosquittoReplayError as exc:
                write_json(out / "failure.json", {
                    "index": i,
                    "case_id": scenario.metadata["case_id"],
                    "variant": variant,
                    "phase": phase,
                    "deployment_id": deployment_id,
                    "error": str(exc),
                    "completed_utc": datetime.now(timezone.utc).isoformat(),
                })
                _write_csv(out / "replay_decisions_partial.csv", rows)
                _write_csv(out / "deployments_partial.csv", deployment_rows)
                _write_csv(out / "repairs_partial.csv", repair_rows)
                raise

            agreed = sum(d.agreement for d in decisions)
            case_agreements += agreed
            case_decisions += len(decisions)
            for d in decisions:
                row = d.to_dict()
                row.update({
                    "index": i,
                    "variant": variant,
                    "case_id": scenario.metadata["case_id"],
                    "seed": scenario.metadata["seed"],
                    "broker_count": scenario.metadata["broker_count"],
                    "collision_expected": collision,
                    "repair_method": repair_label if phase == "repaired" else "none",
                    "repair_cost": repair.weighted_cost if phase == "repaired" else 0,
                    "repair_edits": repair.edit_count if phase == "repaired" else 0,
                    "mosquitto_version": tools.version,
                })
                rows.append(row)
                family_stats[variant]["decisions"] += 1
                if d.agreement:
                    family_stats[variant]["agreements"] += 1
                else:
                    mismatch_rows.append(row)
                    family_stats[variant]["mismatches"] += 1

            deployment_rows.append({
                "index": i,
                "case_id": scenario.metadata["case_id"],
                "deployment_id": deployment_id,
                "variant": variant,
                "phase": phase,
                "scenario_hash": deployed.stable_hash(),
                "decisions": len(decisions),
                "agreements": agreed,
                "all_agree": agreed == len(decisions),
                "ports": json.dumps(bundle["ports"], sort_keys=True),
            })

        family_stats[variant]["cases"] += 1
        elapsed = time.perf_counter() - started
        eta = (elapsed / i) * (len(cases) - i) if i else 0.0
        print(
            f"[{i:03d}/100] {variant:<30} "
            f"{case_agreements}/{case_decisions} agreement | "
            f"cost={repair.weighted_cost} edits={repair.edit_count} | "
            f"elapsed={_fmt_seconds(elapsed)} ETA={_fmt_seconds(eta)}"
        )

        # Durable checkpoint tables after each completed case. These are not the
        # final frozen artifacts but make a long real-broker run auditable if an
        # infrastructure failure occurs later.
        _write_csv(out / "replay_decisions_partial.csv", rows)
        _write_csv(out / "deployments_partial.csv", deployment_rows)
        _write_csv(out / "repairs_partial.csv", repair_rows)

    _write_csv(out / "replay_decisions.csv", rows)
    _write_csv(out / "deployments.csv", deployment_rows)
    _write_csv(out / "repairs.csv", repair_rows)
    _write_csv(out / "mismatch_audit.csv", mismatch_rows)

    total = len(rows)
    agreements = sum(bool(r["agreement"]) for r in rows)
    required_rows = [r for r in rows if r["flow_class"] == "required"]
    baseline_forbidden = [
        r for r in rows if r["phase"] == "baseline" and r["flow_class"] == "forbidden"
    ]
    repaired_forbidden = [
        r for r in rows if r["phase"] == "repaired" and r["flow_class"] == "forbidden"
    ]

    family_summary = {k: dict(v) for k, v in sorted(family_stats.items())}
    agreement_rate = agreements / total if total else 0.0
    pass_gate = (
        len(cases) == 100
        and len(deployment_rows) == 200
        and total == 400
        and agreement_rate >= 0.999
        and not mismatch_rows
        and all(bool(r["observed_delivered"]) for r in required_rows)
        and all(bool(r["observed_delivered"]) for r in baseline_forbidden)
        and all(not bool(r["observed_delivered"]) for r in repaired_forbidden)
    )

    summary = {
        "stage": "c4b_real_mosquitto_generated",
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "mosquitto_binary": str(tools.broker),
        "mosquitto_version": tools.version,
        "scenarios": len(cases),
        "fresh_deployments": len(deployment_rows),
        "decisions": total,
        "agreements": agreements,
        "agreement_rate": agreement_rate,
        "required_observed_delivered": sum(bool(r["observed_delivered"]) for r in required_rows),
        "required_decisions": len(required_rows),
        "baseline_forbidden_observed_delivered": sum(bool(r["observed_delivered"]) for r in baseline_forbidden),
        "baseline_forbidden_decisions": len(baseline_forbidden),
        "repaired_forbidden_observed_blocked": sum(not bool(r["observed_delivered"]) for r in repaired_forbidden),
        "repaired_forbidden_decisions": len(repaired_forbidden),
        "mismatches": len(mismatch_rows),
        "family_summary": family_summary,
        "variant_counts": dict(sorted(Counter(str(s.metadata["variant"]) for s in cases).items())),
        "broker_count_distribution": dict(sorted(Counter(int(s.metadata["broker_count"]) for s in cases).items())),
        "elapsed_seconds": time.perf_counter() - started,
        "pass": pass_gate,
    }
    write_json(out / "summary.json", summary)

    # Remove temporary checkpoint tables only after canonical final tables exist.
    for partial in (
        out / "replay_decisions_partial.csv",
        out / "deployments_partial.csv",
        out / "repairs_partial.csv",
    ):
        if partial.exists():
            partial.unlink()

    checksums = []
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.name != "checksums_sha256.txt":
            checksums.append(f"{sha256_file(path)}  {path.relative_to(out).as_posix()}")
    (out / "checksums_sha256.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")

    print("\n=== C4B summary ===")
    print(f"scenarios: {len(cases)}/100")
    print(f"fresh deployments: {len(deployment_rows)}/200")
    print(f"model-to-broker agreement: {agreements}/{total} ({agreement_rate*100:.3f}%)")
    print(f"required deliveries observed: {summary['required_observed_delivered']}/{summary['required_decisions']}")
    print(f"baseline forbidden deliveries observed: {summary['baseline_forbidden_observed_delivered']}/{summary['baseline_forbidden_decisions']}")
    print(f"repaired forbidden deliveries blocked: {summary['repaired_forbidden_observed_blocked']}/{summary['repaired_forbidden_decisions']}")
    print(f"mismatches: {summary['mismatches']}")
    print("C4B GENERATED REAL MOSQUITTO REPLAY:", "PASS" if pass_gate else "FAIL")
    print(f"evidence: {out}")
    return 0 if pass_gate else 2


if __name__ == "__main__":
    raise SystemExit(main())
