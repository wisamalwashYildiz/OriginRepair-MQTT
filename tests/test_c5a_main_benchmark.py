from originrepair.baselines import (
    solve_b1_downstream_only,
    solve_b2_origin_oblivious,
    solve_b3_greedy_first_block,
    solve_b4_exact_unpruned,
)
from originrepair.main_benchmark import generate_c5a_cases, make_main_benchmark_case
from originrepair.model import Flow
from originrepair.mqtt_semantics import enumerate_delivery_paths
from originrepair.synthesize import materialize_repair, solve_exact_repair
from originrepair.verify import explain_flow, verify_scenario


def test_c5a_corpus_is_100_unique_cases():
    cases = generate_c5a_cases()
    assert len(cases) == 100
    assert len({s.stable_hash() for s in cases}) == 100


def test_c5a_small_collision_exposes_origin_value_and_exact_parity():
    s = make_main_benchmark_case(42, "p1_b2_pub10_exact", "collision")
    base = verify_scenario(s)
    assert not base.required_violations
    assert len(base.forbidden_violations) == len(s.forbidden_flows)

    b1 = solve_b1_downstream_only(s)
    b2 = solve_b2_origin_oblivious(s)
    proposed = solve_exact_repair(s, mode="pruned")
    b4 = solve_b4_exact_unpruned(s)

    assert b1.status == "unsat"
    assert b2.status == "unsat_abstract_conflict"
    assert proposed.status == b4.status == "sat"
    assert proposed.weighted_cost == b4.weighted_cost == len(s.forbidden_flows)
    assert proposed.edit_count == b4.edit_count == len(s.forbidden_flows)
    assert proposed.verification and proposed.verification.specification_holds


def test_c5a_separable_downstream_repair_has_collateral_but_proposed_does_not():
    s = make_main_benchmark_case(42, "p1_b2_pub10_exact", "separable")
    bg = [Flow(**x) for x in s.metadata["background_flows"]]
    assert bg and all(explain_flow(s, f).delivered for f in bg)

    b1 = solve_b1_downstream_only(s)
    proposed = solve_exact_repair(s, mode="pruned")
    assert b1.status == proposed.status == "sat"
    assert b1.weighted_cost == 5 * len(s.forbidden_flows)
    assert proposed.weighted_cost == len(s.forbidden_flows)

    b1_s = materialize_repair(s, b1.selected)
    p_s = materialize_repair(s, proposed.selected)
    assert all(not explain_flow(b1_s, f).delivered for f in bg)
    assert all(explain_flow(p_s, f).delivered for f in bg)


def test_c5a_dual_chain_has_two_simple_paths_per_flow():
    s = make_main_benchmark_case(42, "p5_b16_pub50_dualdag", "collision")
    paths = enumerate_delivery_paths(s, s.forbidden_flows[0])
    assert len(paths) == 2
    assert all(path[-1].kind == "deliver" for path in paths)


def test_c5a_greedy_path_bank_is_sound_and_not_better_than_exact():
    s = make_main_benchmark_case(43, "p1_b2_pub10_exact", "collision")
    greedy = solve_b3_greedy_first_block(s)
    exact = solve_exact_repair(s, mode="pruned")
    assert greedy.status == exact.status == "sat"
    assert greedy.verification and greedy.verification.specification_holds
    assert greedy.weighted_cost >= exact.weighted_cost
