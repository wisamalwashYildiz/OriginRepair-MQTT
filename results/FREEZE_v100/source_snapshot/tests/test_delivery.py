from pathlib import Path

from originrepair.model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription, load_scenario
from originrepair.mqtt_semantics import delivery_path, propagate
from originrepair.verify import verify_scenario

ROOT = Path(__file__).resolve().parents[1]


def test_m1_origin_collision_is_visible_in_verifier():
    s = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    report = verify_scenario(s)
    assert len(report.required_violations) == 0
    assert len(report.forbidden_violations) == 1

    good = report.required[0]
    bad = report.forbidden[0]
    assert good.delivered and bad.delivered

    # At B2 both publications are authorized under the same bridge identity and topic.
    good_bridge = [x for x in good.path if x.kind == "bridge_publish"][-1]
    bad_bridge = [x for x in bad.path if x.kind == "bridge_publish"][-1]
    assert (good_bridge.broker, good_bridge.visible_principal, good_bridge.topic) == (
        bad_bridge.broker,
        bad_bridge.visible_principal,
        bad_bridge.topic,
    )


def test_cycle_terminates_by_state_deduplication():
    s = Scenario(
        brokers=[Broker("A"), Broker("B")],
        clients=[Client("p", "A", "publisher"), Client("s", "B", "subscriber")],
        bridges=[
            Bridge("ab", "A", "B", "bridge", "x/#"),
            Bridge("ba", "B", "A", "bridge", "x/#"),
        ],
        acls=[
            ACLRule("p-write", "A", "p", "publish", "x/#", "allow"),
            ACLRule("ab-read", "A", "bridge", "subscribe", "x/#", "allow"),
            ACLRule("ab-write", "B", "bridge", "publish", "x/#", "allow"),
            ACLRule("ba-read", "B", "bridge", "subscribe", "x/#", "allow"),
            ACLRule("ba-write", "A", "bridge", "publish", "x/#", "allow"),
            ACLRule("s-read", "B", "s", "subscribe", "x/#", "allow"),
        ],
        subscriptions=[Subscription("s", "B", "x/#")],
        required_flows=[Flow("p", "s", "x/1")],
        forbidden_flows=[],
    )
    states, _ = propagate(s, "p", "x/1")
    assert len(states) == 3  # A as publisher, B as bridge, A as bridge; then fixpoint.
    assert delivery_path(s, s.required_flows[0]) is not None
