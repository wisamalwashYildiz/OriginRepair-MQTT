from originrepair.baselines import solve_b3_greedy_first_block, solve_b4_exact_unpruned
from originrepair.generate import (
    generate_c3_cases,
    make_c3_case,
    make_c3_parallel_paths,
    make_c3_relaxed_counterpart,
)
from originrepair.mqtt_semantics import enumerate_delivery_paths
from originrepair.synthesize import exhaustive_optimum, solve_exact_repair
from originrepair.verify import verify_scenario


def test_c3_design_has_six_families_and_sixty_cases():
    cases = generate_c3_cases()
    assert len(cases) == 60
    families = {s.metadata["family"] for s in cases}
    assert families == {
        "multiflow_collision",
        "rewrite_multiflow",
        "wildcard_multiflow",
        "parallel_paths",
        "constrained_unrepairable",
        "cycle_stress",
    }
    assert all(sum(s.metadata["family"] == f for s in cases) == 10 for f in families)


def test_c3_generation_is_deterministic():
    a = [s.stable_hash() for s in generate_c3_cases()]
    b = [s.stable_hash() for s in generate_c3_cases()]
    assert a == b
    assert len(set(a)) == 60


def test_multiflow_collision_requires_one_upstream_edit_per_bad_origin():
    s = make_c3_case(42, "multiflow_collision")
    result = solve_exact_repair(s, mode="pruned")
    assert result.status == "sat"
    assert result.weighted_cost == s.metadata["bad_publishers"]
    assert result.edit_count == s.metadata["bad_publishers"]
    assert result.verification is not None and result.verification.specification_holds


def test_parallel_paths_requires_two_cuts():
    s = make_c3_parallel_paths(42)
    assert len(enumerate_delivery_paths(s, s.forbidden_flows[0])) == 2
    result = solve_exact_repair(s, mode="pruned")
    assert result.status == "sat"
    assert result.weighted_cost == 2
    assert result.edit_count == 2
    assert result.verification is not None and result.verification.specification_holds


def test_constrained_unsat_has_sat_relaxed_counterpart():
    s = make_c3_case(42, "constrained_unrepairable")
    restricted = solve_exact_repair(s, mode="pruned")
    assert restricted.status == "unsat"
    relaxed = solve_exact_repair(make_c3_relaxed_counterpart(s), mode="pruned")
    assert relaxed.status == "sat"
    assert relaxed.verification is not None and relaxed.verification.specification_holds


def test_cycle_stress_terminates_and_repairs():
    s = make_c3_case(42, "cycle_stress")
    paths = enumerate_delivery_paths(s, s.forbidden_flows[0])
    assert 1 <= len(paths) <= 4
    result = solve_exact_repair(s, mode="pruned")
    assert result.status == "sat"
    assert result.weighted_cost == 1
    assert result.verification is not None and result.verification.specification_holds


def test_b4_and_exhaustive_match_on_representative_c3_cases():
    for family in ("multiflow_collision", "parallel_paths", "constrained_unrepairable", "cycle_stress"):
        s = make_c3_case(43, family)
        exact = solve_exact_repair(s, mode="pruned")
        b4 = solve_b4_exact_unpruned(s)
        oracle = exhaustive_optimum(s, b4.candidates, max_candidates=20)
        assert exact.status == b4.status
        if exact.status == "sat":
            assert oracle is not None
            assert (exact.weighted_cost, exact.edit_count) == (b4.weighted_cost, b4.edit_count)
            assert (exact.weighted_cost, exact.edit_count) == oracle[:2]
        else:
            assert oracle is None


def test_greedy_is_sound_and_never_beats_exact_on_representative_sat_cases():
    for family in ("multiflow_collision", "rewrite_multiflow", "wildcard_multiflow", "parallel_paths", "cycle_stress"):
        s = make_c3_case(44, family)
        exact = solve_exact_repair(s, mode="pruned")
        greedy = solve_b3_greedy_first_block(s)
        assert exact.status == "sat"
        assert greedy.status == "sat"
        assert greedy.verification is not None and greedy.verification.specification_holds
        assert greedy.weighted_cost is not None and exact.weighted_cost is not None
        assert greedy.weighted_cost >= exact.weighted_cost


def test_all_c3_baselines_start_from_a_vulnerable_scenario():
    for s in generate_c3_cases():
        report = verify_scenario(s)
        assert not report.required_violations
        assert len(report.forbidden_violations) == len(s.forbidden_flows)
