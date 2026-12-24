from pathlib import Path

from originrepair.model import load_scenario
from originrepair.synthesize import exhaustive_optimum, solve_exact_repair

ROOT = Path(__file__).resolve().parents[1]


def test_m1_downstream_only_is_unsat():
    s = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(s, allowed_site_ids={"B2.bridge_acl"})
    assert result.status == "unsat"
    # Safe preservation pruning removes the only downstream candidate.
    # The solver must still handle the resulting zero-variable optimization
    # problem as a legitimate UNSAT instance rather than raising in Z3.
    assert result.generated_candidate_count == 1
    assert result.pruned_candidate_count == 1
    assert result.z3_variables == 0
    assert result.weighted_cost is None


def test_m1_origin_aware_finds_one_edit_upstream_optimum():
    s = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(s)
    assert result.status == "sat"
    assert result.weighted_cost == 1
    assert result.edit_count == 1
    assert len(result.selected) == 1
    edit = result.selected[0]
    assert edit.site_id == "B1.publisher_acl"
    assert edit.broker == "B1"
    assert edit.principal == "pub_bad"
    assert edit.operation == "publish"
    assert edit.topic_filter == "plant/temperature"
    assert result.verification is not None
    assert result.verification.specification_holds


def test_m1_b4_and_exhaustive_oracle_match_proposed_optimum():
    s = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    proposed = solve_exact_repair(s, mode="pruned")
    b4 = solve_exact_repair(s, mode="unpruned")
    exhaustive = exhaustive_optimum(s, b4.candidates)

    assert proposed.status == b4.status == "sat"
    assert proposed.weighted_cost == b4.weighted_cost == 1
    assert proposed.edit_count == b4.edit_count == 1
    assert exhaustive is not None
    assert exhaustive[0] == 1
    assert exhaustive[1] == 1
    assert tuple(sorted(x.id for x in proposed.selected)) == exhaustive[2]
