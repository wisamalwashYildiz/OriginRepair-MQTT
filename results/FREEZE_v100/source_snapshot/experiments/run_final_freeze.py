from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from originrepair.evidence import environment_manifest
from originrepair.finalize import (
    choose_existing,
    compare_c5c_semantics,
    load_json,
    sha256_file,
    snapshot_source,
    verify_checksum_manifest,
    write_checksums,
    write_csv,
    write_json,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise AssertionError(message)


def _copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _stage_paths() -> dict[str, Path | None]:
    return {
        "stage1": choose_existing(RESULTS, ["stage1_status.json"]),
        "m1": choose_existing(RESULTS, ["m1_repair_v04", "m1_repair_v03", "m1_repair"]),
        "c2": choose_existing(RESULTS, ["c2_hypothesis_v04", "c2_hypothesis"]),
        "c3": choose_existing(RESULTS, ["c3_solver_correctness"]),
        "c4a": choose_existing(RESULTS, ["c4a_mosquitto_handcases_v053", "c4a_mosquitto_handcases"], required=False),
        "c4b": choose_existing(RESULTS, ["c4b_mosquitto_generated_v060"]),
        "c5a": choose_existing(RESULTS, ["c5a_medium_main_v070"]),
        "c5b": choose_existing(RESULTS, ["c5b_heterogeneous_main_v080"]),
        "c5c": choose_existing(RESULTS, ["c5c_scale_stress_v091"]),
        "c5c_v090": choose_existing(RESULTS, ["c5c_scale_stress_v090"], required=False),
    }


def _load_summaries(paths: dict[str, Path | None]) -> dict[str, dict]:
    summaries: dict[str, dict] = {}
    summaries["stage1"] = load_json(paths["stage1"])  # type: ignore[arg-type]
    summaries["m1"] = load_json(paths["m1"] / "status.json")  # type: ignore[operator]
    summaries["c2"] = load_json(paths["c2"] / "summary.json")  # type: ignore[operator]
    summaries["c3"] = load_json(paths["c3"] / "summary.json")  # type: ignore[operator]
    if paths["c4a"] is not None:
        summaries["c4a"] = load_json(paths["c4a"] / "summary.json")  # type: ignore[operator]
    summaries["c4b"] = load_json(paths["c4b"] / "summary.json")  # type: ignore[operator]
    summaries["c5a"] = load_json(paths["c5a"] / "summary.json")  # type: ignore[operator]
    summaries["c5b"] = load_json(paths["c5b"] / "summary.json")  # type: ignore[operator]
    summaries["c5c"] = load_json(paths["c5c"] / "summary.json")  # type: ignore[operator]
    return summaries


def _validate(s: dict[str, dict]) -> list[dict]:
    _require(bool(s["stage1"].get("stage1_frozen")), "Stage 1 is not frozen")
    _require(bool(s["stage1"].get("tests_passed")), "Stage 1 tests did not pass")
    _require(bool(s["m1"].get("m1_full_pilot_passed")), "M1 did not pass")
    _require(bool(s["c2"].get("c2_passed")), "C2 did not pass")
    _require(bool(s["c3"].get("c3_passed")), "C3 did not pass")
    if "c4a" in s:
        _require(bool(s["c4a"].get("pass")), "C4A did not pass")
    _require(bool(s["c4b"].get("pass")), "C4B did not pass")
    _require(bool(s["c5a"].get("c5a_passed")), "C5A did not pass")
    _require(bool(s["c5b"].get("c5b_passed")), "C5B did not pass")
    _require(bool(s["c5c"].get("c5c_passed")), "C5C did not pass")

    g1 = bool(
        s["c4b"].get("agreement_rate", 0) >= 0.999
        and s["c4b"].get("mismatches", 1) == 0
        and s["c4b"].get("agreements") == s["c4b"].get("decisions") == 400
    )
    g2 = bool(
        s["c3"].get("all_proposed_independently_verified")
        and s["c5a"].get("all_proposed_sound")
        and s["c5b"].get("all_proposed_sound")
        and s["c5c"].get("all_independently_verified")
    )
    g3 = bool(s["c3"].get("all_constrained_unsat_relax_to_sat"))
    g4 = bool(
        s["c2"].get("origin_aware_advantage_cases", 0) >= s["c2"].get("minimum_advantage_cases_required", 30)
        and s["c5a"].get("collision_b1_unsat") == s["c5a"].get("collision_cases")
        and s["c5b"].get("positive_collision_b1_unsat") == s["c5b"].get("positive_collision_cases")
    )
    g5 = bool(
        s["c3"].get("all_optimum_parity")
        and s["c5a"].get("all_optimum_parity")
        and s["c5b"].get("all_optimum_parity")
        and s["c5c"].get("all_optimum_parity")
        and s["c5a"].get("median_candidate_reduction_fraction", 0) > 0
        and s["c5b"].get("median_candidate_reduction_fraction", 0) > 0
        and s["c5c"].get("median_candidate_reduction_fraction", 0) > 0
        and s["c5c"].get("median_proposed_runtime_ms", float("inf")) < s["c5c"].get("median_b4_runtime_ms", 0)
    )
    g6 = bool(
        s["c5c"].get("brokers_max", 0) >= 32
        and s["c5c"].get("publishers_max", 0) >= 500
        and s["c5c"].get("worker_failures_or_timeouts", 1) == 0
        and s["c5c"].get("passed_scenarios") == s["c5c"].get("scenarios") == 40
    )

    rows = [
        {"gate": "G1", "name": "Semantic fidelity", "status": "PASS" if g1 else "FAIL", "evidence": "C4B: 400/400 real Mosquitto decisions, zero mismatches"},
        {"gate": "G2", "name": "Repair soundness", "status": "PASS" if g2 else "FAIL", "evidence": "C3/C5A/C5B/C5C independent post-repair verification"},
        {"gate": "G3", "name": "UNSAT credibility", "status": "PASS" if g3 else "FAIL", "evidence": "C3 constrained-UNSAT instances relax to verified SAT counterparts"},
        {"gate": "G4", "name": "Origin value", "status": "PASS" if g4 else "FAIL", "evidence": "C2 advantage>=30; collision B1 failures in C5A/C5B"},
        {"gate": "G5", "name": "Exactness/pruning value", "status": "PASS" if g5 else "FAIL", "evidence": "B4 optimum parity plus reduced candidate space and C5C runtime"},
        {"gate": "G6", "name": "Practical scale", "status": "PASS" if g6 else "FAIL", "evidence": "C5C reaches 32 brokers/500 publishers with zero timeouts"},
        {"gate": "G7", "name": "Submission-time literature delta", "status": "PENDING", "evidence": "Must be checked immediately before submission; not an experimental gate"},
    ]
    _require(all(r["status"] == "PASS" for r in rows[:6]), "one or more experimental gates G1-G6 failed")
    return rows


def _checksum_audit(paths: dict[str, Path | None]) -> dict:
    audits: dict[str, dict] = {}
    for key, path in paths.items():
        if path is None or not path.is_dir() or key == "c5c_v090":
            continue
        audit = verify_checksum_manifest(path)
        if audit is None:
            audits[key] = {"manifest_present": False, "ok": None}
        else:
            _require(audit.ok, f"checksum verification failed for {key}: {audit.to_dict()}")
            audits[key] = {"manifest_present": True, **audit.to_dict()}
    return audits


def _numeric(v) -> float:
    return float(v)


def _make_tables(out: Path, paths: dict[str, Path | None], s: dict[str, dict], gate_rows: list[dict]) -> None:
    tables = out / "manuscript" / "tables"
    write_csv(tables / "table_gate_status.csv", gate_rows)

    real = s["c4b"]
    real_rows = [
        {"metric": "Scenarios", "value": real["scenarios"]},
        {"metric": "Fresh deployments", "value": real["fresh_deployments"]},
        {"metric": "Model-to-broker decisions", "value": real["decisions"]},
        {"metric": "Agreements", "value": real["agreements"]},
        {"metric": "Agreement rate (%)", "value": round(100 * real["agreement_rate"], 3)},
        {"metric": "Mismatches", "value": real["mismatches"]},
        {"metric": "Required deliveries observed", "value": f"{real['required_observed_delivered']}/{real['required_decisions']}"},
        {"metric": "Baseline forbidden deliveries observed", "value": f"{real['baseline_forbidden_observed_delivered']}/{real['baseline_forbidden_decisions']}"},
        {"metric": "Repaired forbidden deliveries blocked", "value": f"{real['repaired_forbidden_observed_blocked']}/{real['repaired_forbidden_decisions']}"},
        {"metric": "Mosquitto version", "value": real["mosquitto_version"]},
    ]
    write_csv(tables / "table_real_broker_validation.csv", real_rows)

    main_rows = [
        {
            "stage": "C5A controlled medium",
            "scenarios": s["c5a"]["scenarios"],
            "max_brokers": 16,
            "max_publishers": 100,
            "unique_topologies": "controlled/fixed within profile",
            "median_candidate_reduction_pct": round(100 * s["c5a"]["median_candidate_reduction_fraction"], 1),
            "median_proposed_runtime_ms": s["c5a"]["median_proposed_runtime_ms"],
            "median_b4_runtime_ms": s["c5a"]["median_b4_runtime_ms"],
            "optimum_parity": s["c5a"]["all_optimum_parity"],
        },
        {
            "stage": "C5B heterogeneous",
            "scenarios": s["c5b"]["scenarios"],
            "max_brokers": 16,
            "max_publishers": 100,
            "unique_topologies": s["c5b"]["unique_topology_signatures"],
            "median_candidate_reduction_pct": round(100 * s["c5b"]["median_candidate_reduction_fraction"], 1),
            "median_proposed_runtime_ms": s["c5b"]["median_proposed_runtime_ms"],
            "median_b4_runtime_ms": s["c5b"]["median_b4_runtime_ms"],
            "optimum_parity": s["c5b"]["all_optimum_parity"],
        },
        {
            "stage": "C5C scale",
            "scenarios": s["c5c"]["scenarios"],
            "max_brokers": s["c5c"]["brokers_max"],
            "max_publishers": s["c5c"]["publishers_max"],
            "unique_topologies": s["c5c"]["unique_topology_signatures"],
            "median_candidate_reduction_pct": round(100 * s["c5c"]["median_candidate_reduction_fraction"], 1),
            "median_proposed_runtime_ms": round(s["c5c"]["median_proposed_runtime_ms"], 3),
            "median_b4_runtime_ms": round(s["c5c"]["median_b4_runtime_ms"], 3),
            "optimum_parity": s["c5c"]["all_optimum_parity"],
        },
    ]
    write_csv(tables / "table_main_benchmarks.csv", main_rows)

    profile_src = paths["c5c"] / "profile_summary.csv"  # type: ignore[operator]
    shutil.copy2(profile_src, tables / "table_c5c_profiles.csv")

    claim_rows = [
        {"claim": "Supported formal model matches real Mosquitto behavior", "primary_evidence": "C4B 400/400 agreement", "secondary_evidence": "C4A 20/20 handcase agreement if retained"},
        {"claim": "Bridge-induced origin collapse can make downstream-only repair infeasible", "primary_evidence": "M1 + C2 40/40 collision cases", "secondary_evidence": "C5A/C5B collision B1 UNSAT"},
        {"claim": "Synthesized SAT repairs are sound", "primary_evidence": "Independent verifier on C3/C5A/C5B/C5C", "secondary_evidence": "Real repaired Mosquitto replay in C4A/C4B"},
        {"claim": "Exact repair is minimal within the frozen repair language", "primary_evidence": "C3 exhaustive oracle + B4 parity", "secondary_evidence": "B4 exact optimum parity C5A/C5B/C5C"},
        {"claim": "Origin-aware placement avoids downstream collateral denial", "primary_evidence": "C5A/C5B control collateral-denial comparisons", "secondary_evidence": "C2 separable controls"},
        {"claim": "Distinguishability pruning preserves optimum and reduces search", "primary_evidence": "C5A/C5B/C5C B4 parity + candidate reduction", "secondary_evidence": "C5C paired runtime/memory"},
        {"claim": "Prototype scales on the tested laptop", "primary_evidence": "C5C 32 brokers/500 publishers, no timeouts", "secondary_evidence": "C5C runtime/RSS profiles"},
    ]
    write_csv(tables / "table_claim_evidence_map.csv", claim_rows)


def _make_figures(out: Path, paths: dict[str, Path | None]) -> None:
    figures = out / "manuscript" / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    prof = pd.read_csv(paths["c5c"] / "profile_summary.csv")  # type: ignore[operator]
    labels = [f"S{i+1}" for i in range(len(prof))]
    x = np.arange(len(prof))
    width = 0.36

    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    ax.bar(x - width/2, prof["median_proposed_runtime_ms"] / 1000.0, width, label="OriginRepair-MQTT")
    ax.bar(x + width/2, prof["median_b4_runtime_ms"] / 1000.0, width, label="B4 exact/unpruned")
    ax.set_xticks(x, labels)
    ax.set_ylabel("Median exact-solver runtime (s)")
    ax.set_xlabel("C5C scale profile")
    ax.legend(frameon=False)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(figures / "figure_c5c_runtime.png", dpi=300, bbox_inches="tight")
    fig.savefig(figures / "figure_c5c_runtime.pdf", bbox_inches="tight")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    ax.bar(x - width/2, prof["median_proposed_peak_rss_mb"], width, label="OriginRepair-MQTT")
    ax.bar(x + width/2, prof["median_b4_peak_rss_mb"], width, label="B4 exact/unpruned")
    ax.set_xticks(x, labels)
    ax.set_ylabel("Median isolated peak RSS (MiB)")
    ax.set_xlabel("C5C scale profile")
    ax.legend(frameon=False)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(figures / "figure_c5c_memory.png", dpi=300, bbox_inches="tight")
    fig.savefig(figures / "figure_c5c_memory.pdf", bbox_inches="tight")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    ax.bar(x, 100.0 * prof["median_candidate_reduction"])
    ax.set_xticks(x, labels)
    ax.set_ylabel("Median candidate reduction vs B4 (%)")
    ax.set_xlabel("C5C scale profile")
    ax.set_ylim(0, max(55, float((100.0 * prof["median_candidate_reduction"]).max()) * 1.12))
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(figures / "figure_c5c_candidate_reduction.png", dpi=300, bbox_inches="tight")
    fig.savefig(figures / "figure_c5c_candidate_reduction.pdf", bbox_inches="tight")
    plt.close(fig)

    label_rows = []
    for label, row in zip(labels, prof.to_dict(orient="records")):
        label_rows.append({"label": label, "profile": row["profile"], "brokers": row["brokers"], "publishers": row["publishers"]})
    write_csv(figures / "figure_c5c_profile_labels.csv", label_rows)


def _final_report(out: Path, s: dict[str, dict], gates: list[dict], c5c_parity: dict) -> None:
    c5c_stats = load_json(out / "evidence" / "c5c" / "statistics.json")
    runtime_p = c5c_stats["b4_minus_proposed_runtime_ms"]["positive_delta_fraction"]
    mem_p = c5c_stats["b4_minus_proposed_peak_rss_mb"]["positive_delta_fraction"]
    status = "PASS" if all(g["status"] == "PASS" for g in gates[:6]) else "FAIL"
    lines = [
        "# OriginRepair-MQTT Experimental Evidence Freeze v1.0.0",
        "",
        f"Generated UTC: {datetime.now(timezone.utc).isoformat()}",
        "",
        f"Experimental gates G1-G6: **{status}**. G7 (submission-time literature delta) remains **PENDING** and must be checked immediately before journal submission.",
        "",
        "## Frozen headline evidence",
        "",
        f"- C4B real Mosquitto validation: {s['c4b']['agreements']}/{s['c4b']['decisions']} decisions agree ({100*s['c4b']['agreement_rate']:.3f}%), mismatches={s['c4b']['mismatches']}.",
        f"- C5A controlled medium benchmark: {s['c5a']['passed_scenarios']}/{s['c5a']['scenarios']} scenarios; median candidate reduction={100*s['c5a']['median_candidate_reduction_fraction']:.1f}%.",
        f"- C5B heterogeneous benchmark: {s['c5b']['passed_scenarios']}/{s['c5b']['scenarios']} scenarios; {s['c5b']['unique_topology_signatures']} unique DAGs; median candidate reduction={100*s['c5b']['median_candidate_reduction_fraction']:.1f}%.",
        f"- C5C scale benchmark: {s['c5c']['passed_scenarios']}/{s['c5c']['scenarios']} scenarios; scale={s['c5c']['brokers_max']} brokers/{s['c5c']['publishers_max']} publishers; no worker failures/timeouts.",
        f"- C5C median runtime: OriginRepair-MQTT={s['c5c']['median_proposed_runtime_ms']/1000:.3f}s, B4={s['c5c']['median_b4_runtime_ms']/1000:.3f}s; B4 slower in {100*runtime_p:.1f}% of paired cases.",
        f"- C5C median isolated peak RSS: OriginRepair-MQTT={s['c5c']['median_proposed_peak_rss_mb']:.1f} MiB, B4={s['c5c']['median_b4_peak_rss_mb']:.1f} MiB; B4 higher in {100*mem_p:.1f}% of paired cases.",
        "",
        "## C5C v0.9.0 -> v0.9.1 memory-hotfix audit",
        "",
        f"Semantic parity check available: {c5c_parity.get('v090_present') and c5c_parity.get('v091_present')}. Passed: {c5c_parity.get('passed')}. ",
        f"Scenario files compared: {c5c_parity.get('scenario_count')}; exact-method rows compared: {c5c_parity.get('method_rows_compared')}. The authoritative memory results are v0.9.1.",
        "",
        "## Claim discipline",
        "",
        "The frozen guarantees apply only to the explicitly implemented MQTT/ACL/bridge semantic subset and repair language. B2 is a conceptual origin-erased ablation, not an implementation of an external publication. C5A is a controlled structural benchmark; heterogeneous structural generalization is supported by C5B. C5C is the scale-only Proposed-vs-B4 tier. No claim of universal MQTT-broker security or cryptographic provenance is supported by these experiments.",
        "",
        "## Submission gate still open",
        "",
        "G7 requires a fresh peer-reviewed literature delta search immediately before submission. Experimental evidence should not be rerun merely for G7 unless the literature audit exposes a direct duplicate or a new comparison requirement.",
    ]
    (out / "FINAL_EVIDENCE_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _zip_tree(folder: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=f"{folder.name}/{path.relative_to(folder).as_posix()}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="results/FREEZE_v100")
    parser.add_argument("--zip", default="results/OriginRepair-MQTT-FREEZE_v100.zip")
    args = parser.parse_args()

    out = ROOT / args.out
    zip_path = ROOT / args.zip
    if out.exists() or zip_path.exists():
        raise FileExistsError(f"refusing to overwrite existing freeze artifact: {out if out.exists() else zip_path}")

    paths = _stage_paths()
    summaries = _load_summaries(paths)
    gates = _validate(summaries)
    checksum_audits = _checksum_audit(paths)

    c5c_parity = compare_c5c_semantics(
        paths["c5c_v090"] if paths["c5c_v090"] is not None else RESULTS / "__missing_v090__",
        paths["c5c"],  # type: ignore[arg-type]
    )
    if c5c_parity.get("v090_present"):
        _require(bool(c5c_parity.get("passed")), "C5C v090/v091 semantic parity failed")

    building = out.with_name(out.name + "__BUILDING")
    if building.exists():
        shutil.rmtree(building)
    building.mkdir(parents=True)
    try:
        evidence = building / "evidence"
        evidence.mkdir()
        _copy(paths["stage1"], evidence / "stage1_status.json")  # type: ignore[arg-type]
        for key in ("m1", "c2", "c3", "c4a", "c4b", "c5a", "c5b", "c5c"):
            p = paths[key]
            if p is not None:
                _copy(p, evidence / key)

        if paths["c5c_v090"] is not None:
            sup = building / "superseded" / "c5c_v090_memory_measurement"
            sup.mkdir(parents=True)
            for name in ("summary.json", "statistics.json", "environment.json", "checksums_sha256.txt"):
                src = paths["c5c_v090"] / name
                if src.is_file():
                    shutil.copy2(src, sup / name)

        audit = building / "audit"
        write_json(audit / "authoritative_sources.json", {k: (None if v is None else str(v.relative_to(ROOT))) for k, v in paths.items()})
        write_json(audit / "source_checksum_audits.json", checksum_audits)
        write_json(audit / "c5c_v090_v091_semantic_parity.json", c5c_parity)
        write_csv(audit / "gate_status.csv", gates)

        source_files = snapshot_source(ROOT, building / "source_snapshot")
        write_json(audit / "source_snapshot.json", {"files_or_trees": source_files})

        _make_tables(building, paths, summaries, gates)
        _make_figures(building, paths)

        env = environment_manifest(ROOT)
        env.update({
            "freeze_version": "v1.0.0",
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "authoritative_c5c_design_version": summaries["c5c"].get("design_version"),
            "mosquitto_version": summaries["c4b"].get("mosquitto_version"),
        })
        write_json(building / "environment.json", env)

        freeze_status = {
            "project": "OriginRepair-MQTT",
            "freeze_version": "v1.0.0",
            "status": "EXPERIMENTAL_EVIDENCE_FROZEN_G1_G6_PASS_G7_PENDING",
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "experimental_gates_passed": True,
            "submission_time_literature_delta_pending": True,
            "authoritative_c5c": "c5c_scale_stress_v091",
            "c5c_v090_v091_semantic_parity": c5c_parity.get("passed"),
            "gates": gates,
        }
        write_json(building / "freeze_status.json", freeze_status)
        _final_report(building, summaries, gates, c5c_parity)

        checksum_count = write_checksums(building, building / "checksums_sha256.txt")
        freeze_status["frozen_file_checksum_entries"] = checksum_count
        write_json(building / "freeze_status.json", freeze_status)
        # freeze_status changed, regenerate the checksum manifest once.
        checksum_count = write_checksums(building, building / "checksums_sha256.txt")

        building.rename(out)
        _zip_tree(out, zip_path)
        zip_digest = sha256_file(zip_path)
        (zip_path.with_suffix(zip_path.suffix + ".sha256")).write_text(
            f"{zip_digest}  {zip_path.name}\n", encoding="utf-8"
        )

        print("=== OriginRepair-MQTT FINAL EXPERIMENTAL EVIDENCE FREEZE ===")
        print("G1-G6 experimental gates: PASS")
        print("G7 submission-time literature delta: PENDING")
        print(f"C4B real-broker agreement: {summaries['c4b']['agreements']}/{summaries['c4b']['decisions']} ({100*summaries['c4b']['agreement_rate']:.3f}%)")
        print(f"C5B heterogeneous: {summaries['c5b']['passed_scenarios']}/{summaries['c5b']['scenarios']} PASS; unique DAGs={summaries['c5b']['unique_topology_signatures']}")
        print(f"C5C scale: {summaries['c5c']['passed_scenarios']}/{summaries['c5c']['scenarios']} PASS; {summaries['c5c']['brokers_max']} brokers/{summaries['c5c']['publishers_max']} publishers")
        print(f"C5C median runtime: Proposed={summaries['c5c']['median_proposed_runtime_ms']/1000:.3f}s B4={summaries['c5c']['median_b4_runtime_ms']/1000:.3f}s")
        print(f"C5C median isolated peak RSS: Proposed={summaries['c5c']['median_proposed_peak_rss_mb']:.1f}MiB B4={summaries['c5c']['median_b4_peak_rss_mb']:.1f}MiB")
        if c5c_parity.get("v090_present"):
            print(f"C5C v090/v091 semantic parity: {'PASS' if c5c_parity.get('passed') else 'FAIL'}")
        print(f"Freeze directory: {out}")
        print(f"Freeze ZIP:       {zip_path}")
        print(f"ZIP SHA-256:      {zip_digest}")
        print("FINAL EXPERIMENTAL FREEZE: PASS")
        return 0
    except Exception:
        if building.exists():
            # Keep a failed build only long enough for the traceback; authoritative output is never partially renamed.
            shutil.rmtree(building, ignore_errors=True)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
