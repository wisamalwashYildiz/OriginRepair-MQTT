from collections import Counter, defaultdict
from dataclasses import replace

from originrepair.heterogeneous_benchmark import generate_c5b_cases
from originrepair.main_benchmark import make_main_benchmark_case
from originrepair.mqtt_semantics import enumerate_delivery_paths
from originrepair.synthesize import solve_exact_repair
from originrepair.verify import explain_flow, verify_scenario
from originrepair.model import Flow


def test_c5b_corpus_is_80_deterministic_unique_cases():
    a = generate_c5b_cases()
    b = generate_c5b_cases()
    assert len(a) == 80
    assert [s.stable_hash() for s in a] == [s.stable_hash() for s in b]
    assert len({s.stable_hash() for s in a}) == 80


def test_c5b_has_real_structural_seed_variation():
    cases = generate_c5b_cases()
    topologies = defaultdict(set)
    for s in cases:
        topologies[str(s.metadata["profile"])].add(str(s.metadata["topology_signature"]))
    assert len({s.metadata["topology_signature"] for s in cases}) >= 60
    assert sum(len(v) > 1 for v in topologies.values()) >= 6


def test_c5b_collision_and_control_balance_is_frozen():
    cases = generate_c5b_cases()
    classes = Counter(bool(s.metadata["collision_count"]) for s in cases)
    assert classes[True] == 50
    assert classes[False] == 30
    assert {str(s.metadata["weight_mode"]) for s in cases} == {"uniform", "weighted"}
    assert {int(s.metadata["brokers"]) for s in cases} == {4, 8, 16}


def test_c5b_all_baselines_are_admitted_and_backgrounds_reachable():
    for s in generate_c5b_cases():
        report = verify_scenario(s)
        assert not report.required_violations
        assert len(report.forbidden_violations) == len(s.forbidden_flows)
        for raw in s.metadata.get("background_flows", []):
            assert explain_flow(s, Flow(**raw)).delivered


def test_c5b_declared_path_count_matches_semantic_enumerator_and_is_bounded():
    for s in generate_c5b_cases():
        paths = enumerate_delivery_paths(s, s.forbidden_flows[0])
        assert len(paths) == int(s.metadata["source_to_sink_path_count"])
        assert 2 <= len(paths) <= 32


def test_c5b_repair_site_order_freezes_upstream_locality_priority():
    for s in generate_c5b_cases():
        assert s.repair_sites[0]["id"] == "B0.publisher_acl"
        assert s.repair_sites[-1]["id"] == s.metadata["downstream_site_id"]


def test_uniform_cost_exact_tie_prefers_predeclared_upstream_site():
    # Objective 3 is independently regression-tested on a small instance so
    # uniform-cost C5B strata cannot depend on arbitrary Optimize model choice.
    s = make_main_benchmark_case(42, "p1_b2_pub10_exact", "separable")
    s = replace(s, repair_costs={"local_acl": 1, "bridge_acl": 1, "namespace_rewrite": 1})
    result = solve_exact_repair(s, mode="pruned")
    assert result.status == "sat"
    assert result.verification and result.verification.specification_holds
    assert result.weighted_cost == len(s.forbidden_flows)
    assert result.edit_count == len(s.forbidden_flows)
    assert result.locality_score == 0
    assert {edit.site_id for edit in result.selected} == {"B0.publisher_acl"}
