from originrepair.baselines import solve_b1_downstream_only, solve_b2_origin_oblivious
from originrepair.distinguish import analyze_pair
from originrepair.generate import generate_c2_cases, make_collision_case, make_separable_control
from originrepair.synthesize import solve_exact_repair
from originrepair.verify import verify_scenario


def test_c2_design_has_40_collisions_and_10_controls():
    cases = generate_c2_cases()
    assert len(cases) == 50
    assert sum(s.metadata["family"] == "origin_collision" for s in cases) == 40
    assert sum(s.metadata["family"] == "separable_control" for s in cases) == 10


def test_c2_generation_is_deterministic():
    a = [s.stable_hash() for s in generate_c2_cases()]
    b = [s.stable_hash() for s in generate_c2_cases()]
    assert a == b


def test_collision_case_exposes_origin_value_and_safe_pruning():
    s = make_collision_case(42, "rewrite_2broker")
    report = verify_scenario(s)
    witness = analyze_pair(s, s.required_flows[0], s.forbidden_flows[0])
    b1 = solve_b1_downstream_only(s)
    b2 = solve_b2_origin_oblivious(s)
    proposed = solve_exact_repair(s, mode="pruned")
    assert not report.specification_holds
    assert witness.has_origin_collapse
    assert b1.status == "unsat"
    assert b2.status == "unsat_abstract_conflict"
    assert proposed.status == "sat"
    assert proposed.weighted_cost == 1
    assert proposed.pruned_candidate_count >= 1
    assert proposed.verification is not None and proposed.verification.specification_holds


def test_separable_control_keeps_downstream_repair_feasible():
    s = make_separable_control(142)
    witness = analyze_pair(s, s.required_flows[0], s.forbidden_flows[0])
    b1 = solve_b1_downstream_only(s)
    b2 = solve_b2_origin_oblivious(s)
    assert not witness.has_origin_collapse
    assert b1.status == "sat"
    assert b2.status == "sat"


def test_m1_pruned_mode_removes_preservation_infeasible_downstream_edit():
    from pathlib import Path
    from originrepair.model import load_scenario

    root = Path(__file__).resolve().parents[1]
    s = load_scenario(root / "scenarios" / "m1_origin_collision.yaml")
    proposed = solve_exact_repair(s, mode="pruned")
    assert proposed.generated_candidate_count == 2
    assert proposed.pruned_candidate_count == 1
    assert proposed.z3_variables == 1
    assert proposed.selected[0].site_id == "B1.publisher_acl"
