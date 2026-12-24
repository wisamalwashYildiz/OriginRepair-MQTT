from __future__ import annotations

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from .frontier import analyze_frontier, structural_unseparability_at_sites
from .model import Flow, Scenario, load_scenario
from .synthesize import CandidateEdit, SynthesisResult, generate_candidates, materialize_repair
from .verify import verify_scenario

CERTIFICATE_VERSION = "originrepair-evidence-certificate-v1.1"


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _body_hash(body: dict[str, Any]) -> str:
    return sha256(_canonical_bytes(body)).hexdigest()


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    sealed = dict(body)
    sealed["certificate_sha256"] = _body_hash(body)
    return sealed


def _frontier_summary(frontier) -> dict[str, Any]:
    return {
        "status": frontier.status,
        "repairability_slack": frontier.repairability_slack,
        "separable_repair_sites": list(frontier.separable_repair_sites),
        "indistinguishable_repair_sites": list(frontier.indistinguishable_repair_sites),
        "last_separable_index": frontier.last_separable_index,
        "first_indistinguishable_index": frontier.first_indistinguishable_index,
        "last_separable_site": None if frontier.last_separable_site is None else list(frontier.last_separable_site),
        "first_indistinguishable_site": (
            None if frontier.first_indistinguishable_site is None else list(frontier.first_indistinguishable_site)
        ),
    }


def build_sat_repair_certificate(
    scenario: Scenario,
    result: SynthesisResult,
    *,
    required_flow: Flow | None = None,
    forbidden_flow: Flow | None = None,
) -> dict[str, Any]:
    """Create a deterministic, independently re-checkable SAT repair certificate."""
    if not result.is_sat or result.verification is None:
        raise ValueError("SAT repair certificate requires a SAT synthesis result")
    if not result.verification.specification_holds:
        raise ValueError("cannot certify a repair that fails independent verification")

    frontier_summary = None
    if required_flow is not None and forbidden_flow is not None:
        frontier_summary = _frontier_summary(analyze_frontier(scenario, required_flow, forbidden_flow))

    body: dict[str, Any] = {
        "certificate_version": CERTIFICATE_VERSION,
        "certificate_type": "sat_repair",
        "scenario_hash": scenario.stable_hash(),
        "repair_mode": result.mode,
        "allowed_site_ids": result.allowed_site_ids,
        "selected_edits": [x.to_dict() for x in result.selected],
        "weighted_cost": result.weighted_cost,
        "edit_count": result.edit_count,
        "locality_score": result.locality_score,
        "repaired_scenario_hash": result.verification.scenario_hash,
        "independent_verification": {
            "specification_holds": result.verification.specification_holds,
            "required_violations": len(result.verification.required_violations),
            "forbidden_violations": len(result.verification.forbidden_violations),
        },
        "solver_evidence": {
            "status": result.status,
            "z3_variables": result.z3_variables,
            "z3_constraints": result.z3_constraints,
            "generated_candidate_count": result.generated_candidate_count,
            "pruned_candidate_count": result.pruned_candidate_count,
        },
        "origin_repairability_frontier": frontier_summary,
        "frontier_pair": (
            None
            if required_flow is None or forbidden_flow is None
            else {"required_flow": asdict(required_flow), "forbidden_flow": asdict(forbidden_flow)}
        ),
        "checker_scope": (
            "The checker independently validates scenario hash, legal selected edits, objective totals, "
            "materialized repair hash, and post-repair semantic specification. It does not re-run optimization."
        ),
    }
    return _seal(body)


def build_structural_unseparability_certificate(
    scenario: Scenario,
    result: SynthesisResult,
    required_flow: Flow,
    forbidden_flow: Flow,
    *,
    allowed_site_ids: list[str] | tuple[str, ...] | set[str],
) -> dict[str, Any]:
    """Create a structural UNSAT evidence certificate for origin-collapse cases.

    The certificate is intentionally narrower than a generic SMT proof. It
    captures the paper's sufficient condition: every permitted local repair
    site sees identical security-relevant observations for the paired required
    and forbidden flows. Under the frozen deterministic local-rule repair
    language, such sites cannot separate the pair.
    """
    if result.status != "unsat":
        raise ValueError("structural unseparability certificate requires an UNSAT synthesis result")

    allowed = tuple(sorted(str(x) for x in allowed_site_ids))
    frontier = analyze_frontier(scenario, required_flow, forbidden_flow)
    holds, violating = structural_unseparability_at_sites(frontier, allowed)
    if not holds:
        raise ValueError(f"structural unseparability condition does not hold; violating sites={violating}")

    body: dict[str, Any] = {
        "certificate_version": CERTIFICATE_VERSION,
        "certificate_type": "structural_unseparability",
        "scenario_hash": scenario.stable_hash(),
        "required_flow": asdict(required_flow),
        "forbidden_flow": asdict(forbidden_flow),
        "allowed_site_ids": list(allowed),
        "origin_repairability_frontier": _frontier_summary(frontier),
        "structural_condition": {
            "holds": True,
            "statement": (
                "Every permitted aligned local repair site is origin-indistinguishable for the paired "
                "required/forbidden flows; a deterministic rule over those observations cannot deny one "
                "while preserving the other."
            ),
        },
        "solver_evidence": {
            "status": result.status,
            "z3_variables": result.z3_variables,
            "z3_constraints": result.z3_constraints,
            "generated_candidate_count": result.generated_candidate_count,
            "pruned_candidate_count": result.pruned_candidate_count,
        },
        "checker_scope": (
            "The checker independently validates the structural unseparability condition and certificate "
            "integrity. It does not re-run Z3 and is not a generic SMT proof certificate."
        ),
    }
    return _seal(body)


def write_certificate(certificate: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(certificate, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_certificate(path: str | Path) -> dict[str, Any]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("certificate root must be a JSON object")
    return raw


def _check_seal(certificate: dict[str, Any]) -> bool:
    claimed = certificate.get("certificate_sha256")
    body = {k: v for k, v in certificate.items() if k != "certificate_sha256"}
    return isinstance(claimed, str) and claimed == _body_hash(body)


def _candidate_from_dict(raw: dict[str, Any]) -> CandidateEdit:
    return CandidateEdit(
        id=str(raw["id"]),
        site_id=str(raw["site_id"]),
        broker=str(raw["broker"]),
        principal=str(raw["principal"]),
        operation=str(raw["operation"]),
        topic_filter=str(raw["topic_filter"]),
        cost=int(raw["cost"]),
    )


def check_certificate(scenario: Scenario, certificate: dict[str, Any]) -> dict[str, Any]:
    checks: dict[str, bool] = {
        "certificate_hash_valid": _check_seal(certificate),
        "certificate_version_supported": certificate.get("certificate_version") == CERTIFICATE_VERSION,
        "scenario_hash_matches": certificate.get("scenario_hash") == scenario.stable_hash(),
    }

    ctype = certificate.get("certificate_type")
    details: dict[str, Any] = {"certificate_type": ctype}

    if ctype == "sat_repair":
        selected_raw = certificate.get("selected_edits", [])
        selected = [_candidate_from_dict(x) for x in selected_raw]
        allowed = certificate.get("allowed_site_ids")
        allowed_set = None if allowed is None else {str(x) for x in allowed}

        legal = {
            c.id: c
            for c in generate_candidates(
                scenario,
                allowed_site_ids=allowed_set,
                mode="unpruned",
            )
        }
        selected_are_legal = all(
            edit.id in legal and legal[edit.id].to_dict() == edit.to_dict()
            for edit in selected
        )
        checks["selected_edits_are_legal"] = selected_are_legal

        repaired = materialize_repair(scenario, selected)
        report = verify_scenario(repaired)
        checks["repaired_hash_matches"] = report.scenario_hash == certificate.get("repaired_scenario_hash")
        checks["specification_holds"] = report.specification_holds
        checks["required_violations_zero"] = len(report.required_violations) == 0
        checks["forbidden_violations_zero"] = len(report.forbidden_violations) == 0
        checks["weighted_cost_matches"] = sum(x.cost for x in selected) == certificate.get("weighted_cost")
        checks["edit_count_matches"] = len(selected) == certificate.get("edit_count")

        fsum = certificate.get("origin_repairability_frontier")
        pair = certificate.get("frontier_pair")
        if fsum is not None and pair is not None:
            recomputed = _frontier_summary(
                analyze_frontier(
                    scenario,
                    Flow(**pair["required_flow"]),
                    Flow(**pair["forbidden_flow"]),
                )
            )
            checks["frontier_summary_matches"] = recomputed == fsum

        details["recomputed_repaired_scenario_hash"] = report.scenario_hash
        details["optimization_rerun"] = False

    elif ctype == "structural_unseparability":
        r = Flow(**certificate["required_flow"])
        f = Flow(**certificate["forbidden_flow"])
        allowed = [str(x) for x in certificate.get("allowed_site_ids", [])]
        scenario_site_ids = {str(x.get("id", "")) for x in scenario.repair_sites}
        checks["allowed_sites_exist"] = bool(allowed) and set(allowed).issubset(scenario_site_ids)
        try:
            frontier = analyze_frontier(scenario, r, f)
            holds, violating = structural_unseparability_at_sites(frontier, allowed)
            checks["structural_condition_holds"] = holds
            checks["frontier_summary_matches"] = _frontier_summary(frontier) == certificate.get(
                "origin_repairability_frontier"
            )
            details["violating_sites"] = list(violating)
        except Exception as exc:  # fail closed in the checker
            checks["structural_condition_holds"] = False
            checks["frontier_summary_matches"] = False
            details["checker_error"] = str(exc)
        checks["solver_status_claim_is_unsat"] = certificate.get("solver_evidence", {}).get("status") == "unsat"
        details["optimization_rerun"] = False

    else:
        checks["certificate_type_supported"] = False

    passed = all(checks.values())
    return {"passed": passed, "checks": checks, "details": details}


def _main() -> int:
    parser = argparse.ArgumentParser(description="OriginRepair-MQTT evidence-certificate checker")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="independently check one certificate without re-running optimization")
    check.add_argument("--scenario", required=True)
    check.add_argument("--certificate", required=True)
    args = parser.parse_args()

    if args.command == "check":
        scenario = load_scenario(args.scenario)
        certificate = load_certificate(args.certificate)
        report = check_certificate(scenario, certificate)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["passed"] else 2
    return 2


if __name__ == "__main__":  # pragma: no cover - exercised manually/runner
    raise SystemExit(_main())
