from copy import deepcopy
from pathlib import Path

from originrepair.certificates import (
    build_sat_repair_certificate,
    build_structural_unseparability_certificate,
    check_certificate,
)
from originrepair.model import load_scenario
from originrepair.synthesize import solve_exact_repair

ROOT = Path(__file__).resolve().parents[1]


def test_sat_repair_certificate_independently_checks():
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(scenario, mode="pruned")
    cert = build_sat_repair_certificate(
        scenario,
        result,
        required_flow=scenario.required_flows[0],
        forbidden_flow=scenario.forbidden_flows[0],
    )
    checked = check_certificate(scenario, cert)
    assert checked["passed"] is True
    assert checked["details"]["optimization_rerun"] is False


def test_structural_unseparability_certificate_checks_without_rerunning_z3():
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(scenario, allowed_site_ids={"B2.bridge_acl"}, mode="pruned")
    cert = build_structural_unseparability_certificate(
        scenario,
        result,
        scenario.required_flows[0],
        scenario.forbidden_flows[0],
        allowed_site_ids=["B2.bridge_acl"],
    )
    checked = check_certificate(scenario, cert)
    assert checked["passed"] is True
    assert checked["checks"]["structural_condition_holds"] is True
    assert checked["details"]["optimization_rerun"] is False


def test_certificate_tampering_is_detected():
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(scenario, mode="pruned")
    cert = build_sat_repair_certificate(scenario, result)
    tampered = deepcopy(cert)
    tampered["weighted_cost"] = 999
    checked = check_certificate(scenario, tampered)
    assert checked["passed"] is False
    assert checked["checks"]["certificate_hash_valid"] is False
