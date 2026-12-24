from originrepair.model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription
from originrepair.mqtt_semantics import enumerate_delivery_paths


def test_enumeration_keeps_alternate_paths_that_merge():
    s = Scenario(
        brokers=[Broker("A"), Broker("B"), Broker("C")],
        clients=[Client("p", "A", "publisher"), Client("s", "B", "subscriber")],
        bridges=[
            Bridge("ab", "A", "B", "br", "x/#"),
            Bridge("ac", "A", "C", "br", "x/#"),
            Bridge("cb", "C", "B", "br", "x/#"),
        ],
        acls=[
            ACLRule("p", "A", "p", "publish", "x/#", "allow"),
            ACLRule("a-r", "A", "br", "subscribe", "x/#", "allow"),
            ACLRule("b-w", "B", "br", "publish", "x/#", "allow"),
            ACLRule("c-w", "C", "br", "publish", "x/#", "allow"),
            ACLRule("c-r", "C", "br", "subscribe", "x/#", "allow"),
            ACLRule("s", "B", "s", "subscribe", "x/#", "allow"),
        ],
        subscriptions=[Subscription("s", "B", "x/#")],
        required_flows=[Flow("p", "s", "x/1")],
        forbidden_flows=[],
    )
    paths = enumerate_delivery_paths(s, s.required_flows[0])
    assert len(paths) == 2
    assert {tuple(step.bridge_id for step in path if step.kind == "bridge_publish") for path in paths} == {
        ("ab",),
        ("ac", "cb"),
    }
