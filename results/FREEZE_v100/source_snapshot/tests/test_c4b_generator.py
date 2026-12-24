from collections import Counter

from originrepair.baselines import solve_b1_downstream_only
from originrepair.mosquitto_adapter import (
    _subscription_for_flow,
    validate_replay_subset,
)
from originrepair.replay_cases import generate_c4b_cases
from originrepair.synthesize import materialize_repair, solve_exact_repair
from originrepair.verify import verify_scenario


def test_c4b_has_100_deterministic_unique_scenarios():
    a = generate_c4b_cases()
    b = generate_c4b_cases()
    assert len(a) == 100
    assert [x.stable_hash() for x in a] == [x.stable_hash() for x in b]
    assert len({x.stable_hash() for x in a}) == 100


def test_c4b_balanced_variant_and_broker_distribution():
    cases = generate_c4b_cases()
    variants = Counter(str(s.metadata["variant"]) for s in cases)
    brokers = Counter(int(s.metadata["broker_count"]) for s in cases)
    assert len(variants) == 10
    assert set(variants.values()) == {10}
    assert brokers == {2: 50, 3: 40, 4: 10}


def test_c4b_every_baseline_is_replayable_and_vulnerable():
    for s in generate_c4b_cases():
        validate_replay_subset(s)
        report = verify_scenario(s)
        assert not report.required_violations
        assert len(report.forbidden_violations) == 1
        assert _subscription_for_flow(s, s.required_flows[0])
        assert _subscription_for_flow(s, s.forbidden_flows[0])


def test_c4b_collision_cases_repair_upstream_and_reverify():
    for s in generate_c4b_cases():
        if not bool(s.metadata["collision_expected"]):
            continue
        result = solve_exact_repair(s, mode="pruned")
        assert result.status == "sat"
        assert result.weighted_cost == 1
        assert result.edit_count == 1
        assert result.selected[0].site_id == "B0.publisher_acl"
        repaired = materialize_repair(s, result.selected)
        validate_replay_subset(repaired)
        assert verify_scenario(repaired).specification_holds


def test_c4b_separable_controls_repair_downstream_and_reverify():
    for s in generate_c4b_cases():
        if bool(s.metadata["collision_expected"]):
            continue
        result = solve_b1_downstream_only(s)
        assert result.status == "sat"
        assert result.weighted_cost == 5
        assert result.edit_count == 1
        assert result.selected[0].site_id == s.metadata["downstream_site_id"]
        repaired = materialize_repair(s, result.selected)
        validate_replay_subset(repaired)
        assert verify_scenario(repaired).specification_holds


def test_c4b_rewrite_cases_project_to_core_namespace():
    rewrite_cases = [s for s in generate_c4b_cases() if bool(s.metadata["rewrite"])]
    assert len(rewrite_cases) == 20
    for s in rewrite_cases:
        required_filter = _subscription_for_flow(s, s.required_flows[0])
        forbidden_filter = _subscription_for_flow(s, s.forbidden_flows[0])
        assert required_filter.startswith("core/")
        assert forbidden_filter.startswith("core/")
