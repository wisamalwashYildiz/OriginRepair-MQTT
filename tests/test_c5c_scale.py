from collections import Counter, defaultdict

from originrepair.model import Flow, scenario_from_dict
from originrepair.mqtt_semantics import enumerate_delivery_paths
from originrepair.scale_benchmark import SCALE_PROFILES, generate_c5c_cases, make_scale_case
from originrepair.verify import explain_flow, verify_scenario


def test_c5c_corpus_is_40_deterministic_unique_scale_cases():
    a = generate_c5c_cases()
    b = generate_c5c_cases()
    assert len(a) == 40
    assert [s.stable_hash() for s in a] == [s.stable_hash() for s in b]
    assert len({s.stable_hash() for s in a}) == 40


def test_c5c_freezes_ten_seeds_per_profile_and_reaches_500_publishers_32_brokers():
    cases = generate_c5c_cases()
    counts = Counter(str(s.metadata["profile"]) for s in cases)
    assert set(counts.values()) == {10}
    assert {int(s.metadata["seed"]) for s in cases} == set(range(42, 52))
    assert max(int(s.metadata["publishers"]) for s in cases) == 500
    assert max(int(s.metadata["brokers"]) for s in cases) == 32
    assert {int(s.metadata["publishers"]) for s in cases} == {250, 500}


def test_c5c_has_seed_level_topology_variation_and_bounded_path_multiplicity():
    cases = generate_c5c_cases()
    topologies = defaultdict(set)
    for s in cases:
        topologies[str(s.metadata["profile"])].add(str(s.metadata["topology_signature"]))
    assert all(len(v) >= 8 for v in topologies.values())
    assert len({s.metadata["topology_signature"] for s in cases}) >= 36
    assert min(int(s.metadata["source_to_sink_path_count"]) for s in cases) >= 2
    assert max(int(s.metadata["source_to_sink_path_count"]) for s in cases) <= 32


def test_c5c_representative_baselines_are_admitted_and_declared_paths_are_exact():
    for profile in SCALE_PROFILES:
        s = make_scale_case(42, profile.id)
        report = verify_scenario(s)
        assert not report.required_violations
        assert len(report.forbidden_violations) == len(s.forbidden_flows)
        assert len(enumerate_delivery_paths(s, s.forbidden_flows[0])) == int(s.metadata["source_to_sink_path_count"])
        for raw in s.metadata.get("background_flows", [])[:5]:
            assert explain_flow(s, Flow(**raw)).delivered


def test_c5c_scale_scenarios_roundtrip_and_keep_upstream_site_first():
    s = make_scale_case(51, "s4_b32_p500_sparse_hash_c50_weighted")
    clone = scenario_from_dict(s.canonical_dict())
    assert clone.stable_hash() == s.stable_hash()
    assert s.repair_sites[0]["id"] == "B0.publisher_acl"
    assert s.repair_sites[-1]["id"] == s.metadata["downstream_site_id"]
    assert s.metadata["scale_only"] is True


def test_peak_rss_monitor_samples_actual_current_python_process():
    import time
    from originrepair.resource_monitor import PeakRSSMonitor

    monitor = PeakRSSMonitor(interval_s=0.002).start()
    payload = bytearray(8 * 1024 * 1024)
    for i in range(0, len(payload), 4096):
        payload[i] = 1
    time.sleep(0.02)
    snap = monitor.stop()

    assert snap.initial_rss_bytes > 0
    assert snap.peak_rss_bytes >= snap.initial_rss_bytes
    assert snap.sample_count >= 2
    assert snap.peak_rss_mb > 1.0
