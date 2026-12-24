from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
from typing import Any

from originrepair.certificates import (
    build_sat_repair_certificate,
    build_structural_unseparability_certificate,
    check_certificate,
    write_certificate,
)
from originrepair.frontier import analyze_frontier, structural_unseparability_at_sites
from originrepair.model import Flow, load_scenario, scenario_from_dict
from originrepair.repair_patch import build_mosquitto_acl_patch_bundle, verify_patch_bundle
from originrepair.synthesize import generate_candidates, materialize_repair, solve_exact_repair
from originrepair.verify import verify_scenario


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _hash_file(path: Path) -> str:
    h = sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_checksums(root: Path) -> Path:
    rows: list[str] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "checksums_sha256.txt"):
        rows.append(f"{_hash_file(path)}  {path.relative_to(root).as_posix()}")
    out = root / "checksums_sha256.txt"
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return out


def _load_json_scenario(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    return scenario_from_dict(raw)


def _row_for_frontier(stage: str, scenario_file: Path, scenario, required: Flow, forbidden: Flow) -> dict[str, Any]:
    frontier = analyze_frontier(scenario, required, forbidden)
    return {
        "stage": stage,
        "scenario_file": scenario_file.name,
        "scenario_hash": scenario.stable_hash(),
        "family": scenario.metadata.get("family", scenario.metadata.get("profile", "")),
        "seed": scenario.metadata.get("seed", ""),
        "required_origin": required.origin,
        "forbidden_origin": forbidden.origin,
        "subscriber": forbidden.subscriber,
        "logical_topic_class": forbidden.logical_topic_class,
        "frontier_status": frontier.status,
        "frontier_detected": frontier.frontier_detected,
        "repairability_slack": frontier.repairability_slack,
        "separable_repair_sites": ";".join(frontier.separable_repair_sites),
        "indistinguishable_repair_sites": ";".join(frontier.indistinguishable_repair_sites),
        "last_separable_index": frontier.last_separable_index,
        "first_indistinguishable_index": frontier.first_indistinguishable_index,
        "last_separable_site": "" if frontier.last_separable_site is None else "|".join(frontier.last_separable_site),
        "first_indistinguishable_site": (
            "" if frontier.first_indistinguishable_site is None else "|".join(frontier.first_indistinguishable_site)
        ),
    }


def _derive_frontier_dataset(freeze_dir: Path, out_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    # C2: exactly one required/forbidden pair in every case, including the ten
    # deliberately separable negative controls.
    c2_files = sorted((freeze_dir / "evidence" / "c2" / "scenarios").glob("*.json"))
    for path in c2_files:
        scenario = _load_json_scenario(path)
        rows.append(_row_for_frontier("c2", path, scenario, scenario.required_flows[0], scenario.forbidden_flows[0]))

    # C3: one required flow per scenario; pair it with every forbidden flow that
    # targets the same subscriber. This includes collapse families plus the
    # deliberately separable parallel-path controls.
    c3_files = sorted((freeze_dir / "evidence" / "c3" / "scenarios").glob("*.json"))
    for path in c3_files:
        scenario = _load_json_scenario(path)
        for forbidden in scenario.forbidden_flows:
            required_candidates = [r for r in scenario.required_flows if r.subscriber == forbidden.subscriber]
            if not required_candidates:
                continue
            rows.append(_row_for_frontier("c3", path, scenario, required_candidates[0], forbidden))

    # C5B: collision generation copies an existing required flow's source topic
    # and subscriber. Matching on (subscriber, source topic) therefore recovers
    # exactly the frozen collision pairs without relying on generation order.
    c5b_files = sorted((freeze_dir / "evidence" / "c5b" / "scenarios").glob("*.json"))
    expected_c5b_collisions = 0
    observed_c5b_pairs = 0
    for path in c5b_files:
        scenario = _load_json_scenario(path)
        expected_c5b_collisions += int(scenario.metadata.get("collision_count", 0))
        req_by_key: dict[tuple[str, str], list[Flow]] = {}
        for required in scenario.required_flows:
            req_by_key.setdefault((required.subscriber, required.logical_topic_class), []).append(required)
        for forbidden in scenario.forbidden_flows:
            matches = req_by_key.get((forbidden.subscriber, forbidden.logical_topic_class), [])
            for required in matches:
                rows.append(_row_for_frontier("c5b", path, scenario, required, forbidden))
                observed_c5b_pairs += 1

    if observed_c5b_pairs != expected_c5b_collisions:
        raise AssertionError(
            f"C5B collision-pair recovery mismatch: observed={observed_c5b_pairs} expected={expected_c5b_collisions}"
        )

    out_csv = out_dir / "origin_repairability_frontiers.csv"
    fieldnames = list(rows[0].keys())
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    def stage_count(stage: str, status: str | None = None) -> int:
        return sum(1 for r in rows if r["stage"] == stage and (status is None or r["frontier_status"] == status))

    summary = {
        "pairs_analyzed": len(rows),
        "frontier_detected": sum(1 for r in rows if r["frontier_status"] == "frontier_detected"),
        "no_collapse_on_aligned_path": sum(1 for r in rows if r["frontier_status"] == "no_collapse_on_aligned_path"),
        "already_indistinguishable": sum(1 for r in rows if r["frontier_status"] == "already_indistinguishable"),
        "repairability_slack_distribution": {},
        "c2": {
            "pairs": stage_count("c2"),
            "frontier_detected": stage_count("c2", "frontier_detected"),
            "no_collapse_on_aligned_path": stage_count("c2", "no_collapse_on_aligned_path"),
        },
        "c3": {
            "pairs": stage_count("c3"),
            "frontier_detected": stage_count("c3", "frontier_detected"),
            "no_collapse_on_aligned_path": stage_count("c3", "no_collapse_on_aligned_path"),
        },
        "c5b": {
            "pairs": stage_count("c5b"),
            "expected_collision_pairs": expected_c5b_collisions,
            "frontier_detected": stage_count("c5b", "frontier_detected"),
        },
    }
    dist: dict[str, int] = {}
    for row in rows:
        k = str(row["repairability_slack"])
        dist[k] = dist.get(k, 0) + 1
    summary["repairability_slack_distribution"] = dict(sorted(dist.items(), key=lambda x: int(x[0])))

    # Frozen control expectations from the established benchmark designs.
    if summary["c2"] != {"pairs": 50, "frontier_detected": 40, "no_collapse_on_aligned_path": 10}:
        raise AssertionError(f"unexpected C2 ORF summary: {summary['c2']}")
    if summary["c3"] != {"pairs": 120, "frontier_detected": 110, "no_collapse_on_aligned_path": 10}:
        raise AssertionError(f"unexpected C3 ORF summary: {summary['c3']}")
    if summary["c5b"]["pairs"] != 540 or summary["c5b"]["frontier_detected"] != 540:
        raise AssertionError(f"unexpected C5B ORF summary: {summary['c5b']}")

    _write_json(out_dir / "origin_repairability_frontier_summary.json", summary)
    return rows, summary


def _compile_c4b_patch_examples(freeze_dir: Path, out_dir: Path) -> list[dict[str, Any]]:
    repairs_path = freeze_dir / "evidence" / "c4b" / "repairs.csv"
    decisions_path = freeze_dir / "evidence" / "c4b" / "replay_decisions.csv"
    scenarios_dir = freeze_dir / "evidence" / "c4b" / "scenarios"

    with repairs_path.open(newline="", encoding="utf-8") as fh:
        repairs = list(csv.DictReader(fh))
    with decisions_path.open(newline="", encoding="utf-8") as fh:
        decisions = list(csv.DictReader(fh))

    # One frozen, already real-broker-validated case per semantic variant.
    by_variant: dict[str, dict[str, str]] = {}
    for row in repairs:
        by_variant.setdefault(row["variant"], row)

    rows: list[dict[str, Any]] = []
    patches_root = out_dir / "mosquitto_acl_patches"
    patches_root.mkdir(parents=True, exist_ok=True)

    for variant in sorted(by_variant):
        row = by_variant[variant]
        case_id = row["case_id"]
        scenario_files = list(scenarios_dir.glob(f"*_{case_id}.json"))
        if len(scenario_files) != 1:
            raise AssertionError(f"could not uniquely resolve C4B scenario for {case_id}")
        scenario = _load_json_scenario(scenario_files[0])

        selected_ids = json.loads(row["selected_ids"])
        candidates = {c.id: c for c in generate_candidates(scenario, mode="unpruned")}
        selected = [candidates[x] for x in selected_ids]
        repaired = materialize_repair(scenario, selected)
        verification = verify_scenario(repaired)
        if not verification.specification_holds:
            raise AssertionError(f"frozen C4B repair failed re-verification for {case_id}")
        if sum(x.cost for x in selected) != int(row["weighted_cost"]):
            raise AssertionError(f"repair cost mismatch for {case_id}")

        case_dir = patches_root / f"{variant}__{case_id}"
        bundle = build_mosquitto_acl_patch_bundle(scenario, selected, case_dir)
        bundle_check = verify_patch_bundle(case_dir)
        if not bundle_check["passed"]:
            raise AssertionError(f"patch checksum verification failed for {case_id}")

        replay_rows = [d for d in decisions if d["case_id"] == case_id]
        replay_agreements = sum(1 for d in replay_rows if d["agreement"].lower() == "true")
        replay_ready = sum(1 for d in replay_rows if d["infrastructure_ready"].lower() == "true")
        if len(replay_rows) != 4 or replay_agreements != 4 or replay_ready != 4:
            raise AssertionError(f"selected frozen C4B case is not 4/4 broker-validated: {case_id}")

        rows.append(
            {
                "variant": variant,
                "case_id": case_id,
                "scenario_hash": scenario.stable_hash(),
                "repair_method": row["method"],
                "weighted_cost": int(row["weighted_cost"]),
                "edit_count": int(row["edit_count"]),
                "selected_ids": ";".join(selected_ids),
                "patch_bundle": case_dir.relative_to(out_dir).as_posix(),
                "patch_bundle_verified": True,
                "frozen_real_broker_decisions": len(replay_rows),
                "frozen_real_broker_agreements": replay_agreements,
            }
        )

    out_csv = out_dir / "mosquitto_patch_validation.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    if len(rows) != 10 or sum(r["frozen_real_broker_agreements"] for r in rows) != 40:
        raise AssertionError("expected 10 semantic-variant patches backed by 40/40 frozen real-broker decisions")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/novelty_extensions_v110")
    parser.add_argument("--freeze", default="results/FREEZE_v100")
    args = parser.parse_args()

    out = Path(args.out)
    freeze = Path(args.freeze)
    if out.exists():
        raise SystemExit(f"Refusing to overwrite existing directory: {out}")
    if not freeze.is_dir():
        raise SystemExit(f"Authoritative freeze directory not found: {freeze}")
    out.mkdir(parents=True)

    print("=== OriginRepair-MQTT v1.1 post-freeze novelty extensions ===")
    print("Rule: FREEZE_v100 is read-only input; no frozen evidence is modified.")

    # 1) M1 ORF + repairability slack + machine-checkable evidence certificates.
    m1 = load_scenario(Path("scenarios") / "m1_origin_collision.yaml")
    required = m1.required_flows[0]
    forbidden = m1.forbidden_flows[0]
    frontier = analyze_frontier(m1, required, forbidden)
    proposed = solve_exact_repair(m1, mode="pruned")
    downstream = solve_exact_repair(m1, allowed_site_ids={"B2.bridge_acl"}, mode="pruned")
    structural, violating = structural_unseparability_at_sites(frontier, ["B2.bridge_acl"])

    if not proposed.is_sat or proposed.weighted_cost != 1 or proposed.edit_count != 1:
        raise AssertionError("M1 proposed repair regression")
    if downstream.status != "unsat" or not structural or violating:
        raise AssertionError("M1 structural downstream-UNSAT regression")

    m1_dir = out / "m1_extension"
    m1_dir.mkdir()
    _write_json(m1_dir / "origin_repairability_frontier.json", frontier.to_dict())

    sat_cert = build_sat_repair_certificate(
        m1,
        proposed,
        required_flow=required,
        forbidden_flow=forbidden,
    )
    sat_path = write_certificate(sat_cert, m1_dir / "sat_repair_certificate.json")
    sat_check = check_certificate(m1, sat_cert)
    _write_json(m1_dir / "sat_repair_certificate_check.json", sat_check)

    unsat_cert = build_structural_unseparability_certificate(
        m1,
        downstream,
        required,
        forbidden,
        allowed_site_ids=["B2.bridge_acl"],
    )
    unsat_path = write_certificate(unsat_cert, m1_dir / "downstream_structural_unseparability_certificate.json")
    unsat_check = check_certificate(m1, unsat_cert)
    _write_json(m1_dir / "downstream_structural_unseparability_certificate_check.json", unsat_check)

    if not sat_check["passed"] or not unsat_check["passed"]:
        raise AssertionError("machine-checkable evidence certificate validation failed")

    m1_patch = build_mosquitto_acl_patch_bundle(m1, proposed.selected, m1_dir / "mosquitto_acl_patch")
    if not verify_patch_bundle(m1_dir / "mosquitto_acl_patch")["passed"]:
        raise AssertionError("M1 Mosquitto ACL patch bundle failed checksum verification")

    # 2) Derive ORF/slack evidence from already frozen experiments only.
    _, frontier_summary = _derive_frontier_dataset(freeze, out)

    # 3) Compile deployable ACL diffs for one frozen C4B case per semantic
    # variant, using the exact selected repairs already validated by Mosquitto.
    patch_rows = _compile_c4b_patch_examples(freeze, out)

    summary = {
        "stage": "post_freeze_novelty_extensions_v110",
        "pass": True,
        "frozen_evidence_modified": False,
        "authoritative_freeze": str(freeze),
        "m1": {
            "frontier_status": frontier.status,
            "repairability_slack": frontier.repairability_slack,
            "separable_repair_sites": list(frontier.separable_repair_sites),
            "indistinguishable_repair_sites": list(frontier.indistinguishable_repair_sites),
            "proposed_status": proposed.status,
            "proposed_cost": proposed.weighted_cost,
            "downstream_status": downstream.status,
            "sat_certificate_check": sat_check["passed"],
            "structural_unsat_certificate_check": unsat_check["passed"],
            "mosquitto_patch_bundle": m1_patch["out_dir"],
        },
        "frontier_dataset": frontier_summary,
        "c4b_patch_examples": {
            "variants": len(patch_rows),
            "patch_bundles_verified": sum(1 for r in patch_rows if r["patch_bundle_verified"]),
            "frozen_real_broker_decisions": sum(int(r["frozen_real_broker_decisions"]) for r in patch_rows),
            "frozen_real_broker_agreements": sum(int(r["frozen_real_broker_agreements"]) for r in patch_rows),
        },
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
        },
        "claim_discipline": {
            "certificates_are_generic_smt_proofs": False,
            "unsat_certificate_scope": "structural origin-indistinguishability condition under frozen local-rule repair language",
            "acl_patch_scope": "Mosquitto replay subset already supported by OriginRepair-MQTT",
            "orf_analysis_kind": "derived analysis over frozen scenarios; not a new independent deployment corpus",
        },
    }
    _write_json(out / "summary.json", summary)
    _write_checksums(out)

    print(f"M1 ORF: {frontier.status}; repairability slack={frontier.repairability_slack}")
    print(f"M1 certificates: SAT={'PASS' if sat_check['passed'] else 'FAIL'}; structural-UNSAT={'PASS' if unsat_check['passed'] else 'FAIL'}")
    print(
        "Frozen ORF analysis: "
        f"{frontier_summary['pairs_analyzed']} paired flows; "
        f"frontier={frontier_summary['frontier_detected']}; "
        f"no-collapse={frontier_summary['no_collapse_on_aligned_path']}"
    )
    print(
        "C5B collision ORF: "
        f"{frontier_summary['c5b']['frontier_detected']}/{frontier_summary['c5b']['expected_collision_pairs']}"
    )
    print(
        "Concrete Mosquitto ACL patches: "
        f"{len(patch_rows)}/10 semantic variants; frozen broker support="
        f"{sum(int(r['frozen_real_broker_agreements']) for r in patch_rows)}/40 decisions"
    )
    print(f"Evidence: {out.resolve()}")
    print("NOVELTY EXTENSIONS v1.1: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
