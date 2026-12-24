from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil

from originrepair.baselines import solve_b1_downstream_only
from originrepair.evidence import sha256_file, write_json
from originrepair.mosquitto_adapter import (
    MosquittoReplayError,
    locate_mosquitto,
    replay_scenario,
    validate_replay_subset,
)
from originrepair.replay_cases import generate_c4a_handcases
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/c4a_mosquitto_handcases")
    parser.add_argument("--mosquitto", default=None)
    parser.add_argument("--timeout", type=float, default=1.5)
    args = parser.parse_args()

    out = ROOT / args.out
    if out.exists():
        raise SystemExit(f"Refusing to overwrite completed/partial replay directory: {out}")
    out.mkdir(parents=True)

    tools = locate_mosquitto(args.mosquitto)
    cases = generate_c4a_handcases()
    rows: list[dict] = []
    deployment_rows: list[dict] = []
    mismatch_rows: list[dict] = []

    print("=== OriginRepair-MQTT C4A real Mosquitto hand-case validation ===")
    print(f"Mosquitto: {tools.broker}")
    print(f"Version  : {tools.version}")
    print("Design   : 5 semantic handcases x baseline/repaired = 10 fresh deployments; 20 flow decisions")
    print("Rule     : required flow must traverse first; otherwise blocked observations are discarded as infrastructure failure.")

    for i, scenario in enumerate(cases, start=1):
        validate_replay_subset(scenario)
        variant = str(scenario.metadata["variant"])
        base_report = verify_scenario(scenario)
        if base_report.required_violations or len(base_report.forbidden_violations) != len(scenario.forbidden_flows):
            raise AssertionError(f"handcase {variant} is not vulnerable as designed")

        if variant == "separable_downstream":
            repair = solve_b1_downstream_only(scenario)
            repair_label = "downstream_exact"
        else:
            repair = solve_exact_repair(scenario, mode="pruned")
            repair_label = "origin_aware_exact"
        if repair.status != "sat" or repair.verification is None or not repair.verification.specification_holds:
            raise AssertionError(f"repair failed for {variant}: {repair.status}")
        repaired = materialize_repair(scenario, repair.selected)
        validate_replay_subset(repaired)

        for phase, deployed in (("baseline", scenario), ("repaired", repaired)):
            deployment_id = f"c4a_{i:02d}_{variant}_{phase}"
            dep_dir = out / "deployments" / deployment_id
            try:
                decisions, bundle = replay_scenario(
                    deployed, tools, dep_dir,
                    deployment_id=deployment_id,
                    phase=phase,
                    timeout_s=args.timeout,
                )
            except MosquittoReplayError as exc:
                write_json(out / "failure.json", {
                    "deployment_id": deployment_id,
                    "variant": variant,
                    "phase": phase,
                    "error": str(exc),
                    "completed_utc": datetime.now(timezone.utc).isoformat(),
                })
                raise

            agreed = sum(d.agreement for d in decisions)
            for d in decisions:
                row = d.to_dict()
                row.update({
                    "variant": variant,
                    "case_id": scenario.metadata["case_id"],
                    "repair_method": repair_label if phase == "repaired" else "none",
                    "repair_cost": repair.weighted_cost if phase == "repaired" else 0,
                    "repair_edits": repair.edit_count if phase == "repaired" else 0,
                    "mosquitto_version": tools.version,
                })
                rows.append(row)
                if not d.agreement:
                    mismatch_rows.append(row)

            deployment_rows.append({
                "deployment_id": deployment_id,
                "variant": variant,
                "phase": phase,
                "scenario_hash": deployed.stable_hash(),
                "decisions": len(decisions),
                "agreements": agreed,
                "all_agree": agreed == len(decisions),
                "ports": json.dumps(bundle["ports"], sort_keys=True),
            })
            print(
                f"[{i:02d}/05] {variant:<22} {phase:<8}: "
                f"{agreed}/{len(decisions)} agreement | hash={deployed.stable_hash()[:12]}"
            )

    _write_csv(out / "replay_decisions.csv", rows)
    _write_csv(out / "deployments.csv", deployment_rows)
    _write_csv(out / "mismatch_audit.csv", mismatch_rows)

    total = len(rows)
    agreements = sum(bool(r["agreement"]) for r in rows)
    baseline_forbidden_observed = [r for r in rows if r["phase"] == "baseline" and r["flow_class"] == "forbidden"]
    repaired_forbidden_observed = [r for r in rows if r["phase"] == "repaired" and r["flow_class"] == "forbidden"]
    required_rows = [r for r in rows if r["flow_class"] == "required"]

    summary = {
        "stage": "c4a_real_mosquitto_handcases",
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "mosquitto_binary": str(tools.broker),
        "mosquitto_version": tools.version,
        "handcases": len(cases),
        "fresh_deployments": len(deployment_rows),
        "decisions": total,
        "agreements": agreements,
        "agreement_rate": agreements / total if total else 0.0,
        "required_observed_delivered": sum(bool(r["observed_delivered"]) for r in required_rows),
        "required_decisions": len(required_rows),
        "baseline_forbidden_observed_delivered": sum(bool(r["observed_delivered"]) for r in baseline_forbidden_observed),
        "baseline_forbidden_decisions": len(baseline_forbidden_observed),
        "repaired_forbidden_observed_blocked": sum(not bool(r["observed_delivered"]) for r in repaired_forbidden_observed),
        "repaired_forbidden_decisions": len(repaired_forbidden_observed),
        "mismatches": len(mismatch_rows),
        "pass": total == 20 and agreements == total and not mismatch_rows,
    }
    write_json(out / "summary.json", summary)

    checksums = []
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.name != "checksums_sha256.txt":
            checksums.append(f"{sha256_file(path)}  {path.relative_to(out).as_posix()}")
    (out / "checksums_sha256.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")

    print("\n=== C4A summary ===")
    print(f"model-to-broker agreement: {agreements}/{total} ({summary['agreement_rate']*100:.1f}%)")
    print(f"required deliveries observed: {summary['required_observed_delivered']}/{summary['required_decisions']}")
    print(f"baseline forbidden deliveries observed (expected vulnerability): {summary['baseline_forbidden_observed_delivered']}/{summary['baseline_forbidden_decisions']}")
    print(f"repaired forbidden deliveries blocked: {summary['repaired_forbidden_observed_blocked']}/{summary['repaired_forbidden_decisions']}")
    print(f"mismatches: {summary['mismatches']}")
    print("C4A REAL MOSQUITTO HANDCASES:", "PASS" if summary["pass"] else "FAIL")
    print(f"evidence: {out}")
    return 0 if summary["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
