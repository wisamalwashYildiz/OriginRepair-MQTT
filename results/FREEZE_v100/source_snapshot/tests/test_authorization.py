from originrepair.model import ACLRule, Broker, Scenario
from originrepair.mqtt_semantics import authorize


def _scenario(acls):
    return Scenario(
        brokers=[Broker("B", "deny")],
        clients=[],
        bridges=[],
        acls=acls,
        subscriptions=[],
        required_flows=[],
        forbidden_flows=[],
    )


def test_allow_rule():
    s = _scenario([ACLRule("allow", "B", "alice", "publish", "sensors/#", "allow")])
    d = authorize(s, "B", "alice", "publish", "sensors/x")
    assert d.allowed
    assert d.rule_id == "allow"


def test_deny_dominates_broader_allow():
    s = _scenario(
        [
            ACLRule("allow", "B", "alice", "publish", "sensors/#", "allow"),
            ACLRule("deny", "B", "alice", "publish", "sensors/private/#", "deny"),
        ]
    )
    d = authorize(s, "B", "alice", "publish", "sensors/private/x")
    assert not d.allowed
    assert d.rule_id == "deny"


def test_principal_and_operation_mismatch_fall_to_default_deny():
    s = _scenario([ACLRule("allow", "B", "alice", "publish", "#", "allow")])
    assert not authorize(s, "B", "bob", "publish", "x").allowed
    assert not authorize(s, "B", "alice", "subscribe", "x").allowed
