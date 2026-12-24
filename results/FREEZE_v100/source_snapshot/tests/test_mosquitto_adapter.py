from pathlib import Path

from originrepair.baselines import solve_b1_downstream_only
from originrepair.mosquitto_adapter import (
    _paho_reason_is_failure,
    _subscription_for_flow,
    _topology_topics_at_broker,
    render_acl_file,
    render_broker_config,
    validate_replay_subset,
)
from originrepair.model import ACLRule
from originrepair.replay_cases import generate_c4a_handcases, make_replay_case
from originrepair.synthesize import materialize_repair, solve_exact_repair
from originrepair.verify import verify_scenario


def test_c4a_has_five_deterministic_unique_handcases():
    a = generate_c4a_handcases()
    b = generate_c4a_handcases()
    assert len(a) == 5
    assert [x.stable_hash() for x in a] == [x.stable_hash() for x in b]
    assert len({x.stable_hash() for x in a}) == 5


def test_c4a_baselines_are_vulnerable_and_required_is_live():
    for s in generate_c4a_handcases():
        validate_replay_subset(s)
        report = verify_scenario(s)
        assert not report.required_violations
        assert len(report.forbidden_violations) == 1


def test_c4a_collision_repairs_are_exact_and_replayable():
    for s in generate_c4a_handcases()[:-1]:
        result = solve_exact_repair(s, mode="pruned")
        assert result.status == "sat"
        assert result.weighted_cost == 1
        assert result.edit_count == 1
        repaired = materialize_repair(s, result.selected)
        validate_replay_subset(repaired)
        assert verify_scenario(repaired).specification_holds


def test_c4a_separable_control_has_safe_downstream_repair():
    s = make_replay_case("unit_sep", "separable_downstream")
    result = solve_b1_downstream_only(s)
    assert result.status == "sat"
    assert result.weighted_cost == 5
    repaired = materialize_repair(s, result.selected)
    validate_replay_subset(repaired)
    assert verify_scenario(repaired).specification_holds
    assert result.selected[0].site_id == "B1.bridge_acl"


def test_render_acl_maps_publish_subscribe_and_deny():
    s = make_replay_case("unit_acl", "exact_2broker")
    repair = solve_exact_repair(s, mode="pruned")
    repaired = materialize_repair(s, repair.selected)
    text0 = render_acl_file(repaired, "B0")
    text1 = render_acl_file(repaired, "B1")
    assert "user good_unit_acl" in text0
    assert "topic write plant/#" in text0
    assert "topic read plant/#" in text0
    assert "topic deny plant/unit_acl/temperature" in text0
    assert "user sub_unit_acl" in text1
    assert "topic read plant/#" in text1


def test_render_rewrite_bridge_config_uses_mosquitto_prefix_syntax(tmp_path: Path):
    s = make_replay_case("unit_rw", "rewrite_2broker")
    ports = {"B0": 18830, "B1": 18831}
    text = render_broker_config(
        s, "B0", ports,
        tmp_path / "passwd.txt", tmp_path / "acl.txt", tmp_path / "broker.log",
    )
    assert "address 127.0.0.1:18831" in text
    assert "bridge_protocol_version mqttv311" in text
    assert "topic plant/# out 0 edge/unit_rw/ core/unit_rw/" in text
    assert "remote_username bridge_unit_rw_01" in text


def test_render_empty_prefix_uses_explicit_empty_markers(tmp_path: Path):
    s = make_replay_case("unit_exact", "exact_2broker")
    text = render_broker_config(
        s, "B0", {"B0": 18840, "B1": 18841},
        tmp_path / "passwd.txt", tmp_path / "acl.txt", tmp_path / "broker.log",
    )
    assert 'topic plant/# out 0 "" ""' in text


class _FakePahoReasonCode:
    def __init__(self, is_failure: bool):
        self.is_failure = is_failure

    def __int__(self):
        raise TypeError("ReasonCode cannot be converted with int()")


def test_paho_v2_reason_code_success_does_not_require_int_conversion():
    assert _paho_reason_is_failure(_FakePahoReasonCode(False)) is False


def test_paho_v2_reason_code_failure_does_not_require_int_conversion():
    assert _paho_reason_is_failure(_FakePahoReasonCode(True)) is True


def test_blocked_rewrite_flow_projects_remote_topic_for_subscription():
    s = make_replay_case("unit_rw_blocked", "rewrite_2broker")
    bad = s.forbidden_flows[0]
    s.acls.append(ACLRule(
        "deny_bad_for_replay_test",
        "B0",
        bad.origin,
        "publish",
        bad.topic,
        "deny",
    ))
    witness = verify_scenario(s).forbidden[0]
    assert witness.delivered is False
    assert witness.final_topic is None
    assert _topology_topics_at_broker(s, bad) == ("core/unit_rw_blocked/plant/temperature",)
    assert _subscription_for_flow(s, bad) == "core/unit_rw_blocked/plant/#"


def test_delivered_rewrite_flow_still_uses_witness_final_topic():
    s = make_replay_case("unit_rw_live", "rewrite_2broker")
    good = s.required_flows[0]
    witness = verify_scenario(s).required[0]
    assert witness.delivered is True
    assert witness.final_topic == "core/unit_rw_live/plant/temperature"
    assert _subscription_for_flow(s, good) == "core/unit_rw_live/plant/#"
