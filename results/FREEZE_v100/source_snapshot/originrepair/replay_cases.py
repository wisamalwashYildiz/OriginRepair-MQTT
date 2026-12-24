from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from .model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription


def _allow(rule_id: str, broker: str, principal: str, operation: str, topic_filter: str) -> ACLRule:
    return ACLRule(rule_id, broker, principal, operation, topic_filter, "allow")  # type: ignore[arg-type]


def _site(site_id: str, broker: str, step_kind: str) -> dict:
    return {"id": site_id, "broker": broker, "kinds": ["acl_deny"], "step_kinds": [step_kind]}


def make_replay_case(case_id: str, variant: str) -> Scenario:
    """Build a small Mosquitto-representable hand case for C4A.

    The real-broker subset intentionally requires bridge/subscriber read ACLs to
    use the same topic filter that the client actually subscribes to. This avoids
    silently broadening or narrowing ACL semantics in the adapter.
    """
    good = f"good_{case_id}"
    bad = f"bad_{case_id}"
    sub = f"sub_{case_id}"

    if variant == "exact_2broker":
        brokers = [Broker("B0", "deny"), Broker("B1", "deny")]
        topic_good = topic_bad = f"plant/{case_id}/temperature"
        bridge_filter = "plant/#"
        bridge = Bridge(f"br_{case_id}_01", "B0", "B1", f"bridge_{case_id}_01", bridge_filter, cost=5)
        bridges = [bridge]
        acls = [
            _allow("a_good", "B0", good, "publish", "plant/#"),
            _allow("a_bad", "B0", bad, "publish", "plant/#"),
            _allow("a_br_read", "B0", bridge.visible_identity, "subscribe", bridge_filter),
            _allow("a_br_write", "B1", bridge.visible_identity, "publish", "plant/#"),
            _allow("a_sub", "B1", sub, "subscribe", "plant/#"),
        ]
        subscriptions = [Subscription(sub, "B1", "plant/#")]
        repair_sites = [_site("B0.publisher_acl", "B0", "publish"), _site("B1.bridge_acl", "B1", "bridge_publish")]
        final_broker = "B1"

    elif variant == "rewrite_2broker":
        brokers = [Broker("B0", "deny"), Broker("B1", "deny")]
        topic_good = topic_bad = f"edge/{case_id}/plant/temperature"
        bridge = Bridge(
            f"br_{case_id}_01", "B0", "B1", f"bridge_{case_id}_01",
            "plant/#", local_prefix=f"edge/{case_id}/", remote_prefix=f"core/{case_id}/", cost=5,
        )
        bridges = [bridge]
        acls = [
            _allow("a_good", "B0", good, "publish", f"edge/{case_id}/plant/#"),
            _allow("a_bad", "B0", bad, "publish", f"edge/{case_id}/plant/#"),
            _allow("a_br_read", "B0", bridge.visible_identity, "subscribe", f"edge/{case_id}/plant/#"),
            _allow("a_br_write", "B1", bridge.visible_identity, "publish", f"core/{case_id}/plant/#"),
            _allow("a_sub", "B1", sub, "subscribe", f"core/{case_id}/plant/#"),
        ]
        subscriptions = [Subscription(sub, "B1", f"core/{case_id}/plant/#")]
        repair_sites = [_site("B0.publisher_acl", "B0", "publish"), _site("B1.bridge_acl", "B1", "bridge_publish")]
        final_broker = "B1"

    elif variant == "wildcard_2broker":
        brokers = [Broker("B0", "deny"), Broker("B1", "deny")]
        topic_good = topic_bad = f"plant/{case_id}/temperature"
        bridge_filter = "plant/+/+"
        bridge = Bridge(f"br_{case_id}_01", "B0", "B1", f"bridge_{case_id}_01", bridge_filter, cost=5)
        bridges = [bridge]
        acls = [
            _allow("a_good", "B0", good, "publish", "plant/+/+"),
            _allow("a_bad", "B0", bad, "publish", "plant/+/+"),
            _allow("a_br_read", "B0", bridge.visible_identity, "subscribe", bridge_filter),
            _allow("a_br_write", "B1", bridge.visible_identity, "publish", "plant/+/+"),
            _allow("a_sub", "B1", sub, "subscribe", "plant/#"),
        ]
        subscriptions = [Subscription(sub, "B1", "plant/#")]
        repair_sites = [_site("B0.publisher_acl", "B0", "publish"), _site("B1.bridge_acl", "B1", "bridge_publish")]
        final_broker = "B1"

    elif variant == "multihop_3broker":
        brokers = [Broker("B0", "deny"), Broker("B1", "deny"), Broker("B2", "deny")]
        topic_good = topic_bad = f"plant/{case_id}/vibration"
        b01 = Bridge(f"br_{case_id}_01", "B0", "B1", f"bridge_{case_id}_01", "plant/#", cost=5)
        b12 = Bridge(f"br_{case_id}_12", "B1", "B2", f"bridge_{case_id}_12", "plant/#", cost=5)
        bridges = [b01, b12]
        acls = [
            _allow("a_good", "B0", good, "publish", "plant/#"),
            _allow("a_bad", "B0", bad, "publish", "plant/#"),
            _allow("a_br01_read", "B0", b01.visible_identity, "subscribe", "plant/#"),
            _allow("a_br01_write", "B1", b01.visible_identity, "publish", "plant/#"),
            _allow("a_br12_read", "B1", b12.visible_identity, "subscribe", "plant/#"),
            _allow("a_br12_write", "B2", b12.visible_identity, "publish", "plant/#"),
            _allow("a_sub", "B2", sub, "subscribe", "plant/#"),
        ]
        subscriptions = [Subscription(sub, "B2", "plant/#")]
        repair_sites = [_site("B0.publisher_acl", "B0", "publish"), _site("B2.bridge_acl", "B2", "bridge_publish")]
        final_broker = "B2"

    elif variant == "separable_downstream":
        brokers = [Broker("B0", "deny"), Broker("B1", "deny")]
        topic_good = f"trusted/{case_id}/temperature"
        topic_bad = f"untrusted/{case_id}/temperature"
        bridge = Bridge(f"br_{case_id}_01", "B0", "B1", f"bridge_{case_id}_01", "#", cost=5)
        bridges = [bridge]
        acls = [
            _allow("a_good", "B0", good, "publish", "trusted/#"),
            _allow("a_bad", "B0", bad, "publish", "untrusted/#"),
            _allow("a_br_read", "B0", bridge.visible_identity, "subscribe", "#"),
            _allow("a_br_write", "B1", bridge.visible_identity, "publish", "#"),
            _allow("a_sub", "B1", sub, "subscribe", "#"),
        ]
        subscriptions = [Subscription(sub, "B1", "#")]
        repair_sites = [_site("B0.publisher_acl", "B0", "publish"), _site("B1.bridge_acl", "B1", "bridge_publish")]
        final_broker = "B1"

    else:
        raise ValueError(f"unknown replay variant: {variant}")

    scenario = Scenario(
        brokers=brokers,
        clients=[
            Client(good, "B0", "publisher", "trusted"),
            Client(bad, "B0", "publisher", "untrusted"),
            Client(sub, final_broker, "subscriber", "protected"),
        ],
        bridges=bridges,
        acls=acls,
        subscriptions=subscriptions,
        required_flows=[Flow(good, sub, topic_good)],
        forbidden_flows=[Flow(bad, sub, topic_bad)],
        repair_sites=repair_sites,
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c4a-v1",
            "generator_version": "0.5",
            "family": "mosquitto_handcase",
            "variant": variant,
            "case_id": case_id,
            "downstream_site_id": repair_sites[-1]["id"],
        },
    )
    return scenario


def generate_c4a_handcases() -> list[Scenario]:
    variants = (
        "exact_2broker",
        "rewrite_2broker",
        "wildcard_2broker",
        "multihop_3broker",
        "separable_downstream",
    )
    return [make_replay_case(f"hc{i+1:02d}", v) for i, v in enumerate(variants)]

# ---------------------------------------------------------------------------
# C4B generated real-broker replay corpus
# ---------------------------------------------------------------------------


def _make_generated_chain_case(case_id: str, variant: str, seed: int) -> Scenario:
    """Create one deterministic Mosquitto-replayable C4B scenario.

    C4B intentionally varies bridge depth (2--4 brokers), wildcard shape,
    prefix rewriting, and whether the downstream observation is origin-collided
    or topic-separable. Every scenario stays inside the exact built-in Mosquitto
    ACL subset validated by ``validate_replay_subset``.
    """
    sensor_names = ("temperature", "pressure", "vibration", "humidity", "flow")
    sensor = sensor_names[seed % len(sensor_names)]
    zone = f"z{seed % 7}"
    good = f"g_{case_id}"
    bad = f"b_{case_id}"
    sub = f"s_{case_id}"

    collision = not variant.startswith("separable_")
    rewrite = "rewrite" in variant
    wildcard_plus = "plus" in variant
    wildcard_hash = "hash" in variant or "wildcard" in variant
    exact_filter = "exact" in variant

    if variant.endswith("_2broker"):
        broker_count = 2
    elif variant.endswith("_3broker"):
        broker_count = 3
    elif variant.endswith("_4broker"):
        broker_count = 4
    else:
        raise ValueError(f"C4B variant missing broker-count suffix: {variant}")

    brokers = [Broker(f"B{i}", "deny") for i in range(broker_count)]

    if collision:
        if rewrite:
            topic_good = topic_bad = f"edge/{case_id}/plant/{zone}/{sensor}"
        else:
            topic_good = topic_bad = f"plant/{zone}/{sensor}"
    else:
        if rewrite:
            topic_good = f"edge/{case_id}/trusted/{zone}/{sensor}"
            topic_bad = f"edge/{case_id}/untrusted/{zone}/{sensor}"
        else:
            if "separable_wildcard" in variant:
                topic_good = f"tenant/trusted/{zone}/{sensor}"
                topic_bad = f"tenant/untrusted/{zone}/{sensor}"
            else:
                topic_good = f"trusted/{zone}/{sensor}"
                topic_bad = f"untrusted/{zone}/{sensor}"

    bridges: list[Bridge] = []
    acls: list[ACLRule] = []

    # Publisher ACLs are deliberately broad enough for the generated topic but
    # remain deterministic and exactly representable by Mosquitto.
    if collision:
        if rewrite:
            pub_filter = f"edge/{case_id}/plant/#"
        elif exact_filter:
            pub_filter = topic_good
        elif wildcard_plus:
            pub_filter = "plant/+/+"
        else:
            pub_filter = "plant/#"
        acls.extend([
            _allow("a_good", "B0", good, "publish", pub_filter),
            _allow("a_bad", "B0", bad, "publish", pub_filter),
        ])
    else:
        if rewrite:
            acls.extend([
                _allow("a_good", "B0", good, "publish", f"edge/{case_id}/trusted/#"),
                _allow("a_bad", "B0", bad, "publish", f"edge/{case_id}/untrusted/#"),
            ])
        else:
            if "separable_wildcard" in variant:
                acls.extend([
                    _allow("a_good", "B0", good, "publish", "tenant/trusted/#"),
                    _allow("a_bad", "B0", bad, "publish", "tenant/untrusted/#"),
                ])
            else:
                acls.extend([
                    _allow("a_good", "B0", good, "publish", "trusted/#"),
                    _allow("a_bad", "B0", bad, "publish", "untrusted/#"),
                ])

    for hop in range(broker_count - 1):
        src = f"B{hop}"
        dst = f"B{hop + 1}"
        visible = f"br_{case_id}_{hop}{hop+1}"

        if hop == 0 and rewrite:
            local_prefix = f"edge/{case_id}/"
            remote_prefix = f"core/{case_id}/"
            topic_filter = "#" if not collision else "plant/#"
        else:
            local_prefix = ""
            remote_prefix = ""
            if rewrite:
                # First hop has already mapped into core/<case_id>/...
                topic_filter = f"core/{case_id}/#"
            elif collision and exact_filter:
                topic_filter = topic_good
            elif collision and wildcard_plus:
                topic_filter = "plant/+/+"
            elif collision and wildcard_hash:
                topic_filter = "plant/#"
            elif "separable_wildcard" in variant:
                topic_filter = "tenant/+/#"
            else:
                topic_filter = "#"

        bridge = Bridge(
            f"bridge_{case_id}_{hop}{hop+1}",
            src,
            dst,
            visible,
            topic_filter,
            local_prefix=local_prefix,
            remote_prefix=remote_prefix,
            cost=5,
        )
        bridges.append(bridge)
        local_filter = f"{local_prefix}{topic_filter}"
        remote_filter = f"{remote_prefix}{topic_filter}"
        acls.extend([
            _allow(f"a_br_{hop}_read", src, visible, "subscribe", local_filter),
            _allow(f"a_br_{hop}_write", dst, visible, "publish", remote_filter),
        ])

    final_broker = f"B{broker_count - 1}"
    if rewrite:
        sub_filter = f"core/{case_id}/#"
    elif collision and exact_filter:
        sub_filter = topic_good
    elif collision:
        sub_filter = "plant/#"
    elif "separable_wildcard" in variant:
        sub_filter = "tenant/#"
    else:
        sub_filter = "#"
    acls.append(_allow("a_sub", final_broker, sub, "subscribe", sub_filter))
    subscriptions = [Subscription(sub, final_broker, sub_filter)]

    upstream_site = _site("B0.publisher_acl", "B0", "publish")
    downstream_site = _site(f"{final_broker}.bridge_acl", final_broker, "bridge_publish")
    repair_sites = [upstream_site, downstream_site]

    return Scenario(
        brokers=brokers,
        clients=[
            Client(good, "B0", "publisher", "trusted"),
            Client(bad, "B0", "publisher", "untrusted"),
            Client(sub, final_broker, "subscriber", "protected"),
        ],
        bridges=bridges,
        acls=acls,
        subscriptions=subscriptions,
        required_flows=[Flow(good, sub, topic_good)],
        forbidden_flows=[Flow(bad, sub, topic_bad)],
        repair_sites=repair_sites,
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c4b-v1",
            "generator_version": "0.6",
            "family": "mosquitto_generated",
            "variant": variant,
            "case_id": case_id,
            "seed": seed,
            "collision_expected": collision,
            "broker_count": broker_count,
            "rewrite": rewrite,
            "wildcard_plus": wildcard_plus,
            "wildcard_hash": wildcard_hash,
            "downstream_site_id": downstream_site["id"],
        },
    )


def generate_c4b_cases() -> list[Scenario]:
    """Return the frozen C4B corpus: 100 deterministic small/medium scenarios.

    Ten structural variants are crossed with seeds 42--51. This gives balanced
    coverage of origin-collision and topic-separable controls while varying
    bridge depth, wildcard matching, and prefix rewriting.
    """
    variants = (
        "collision_exact_2broker",
        "collision_exact_3broker",
        "collision_exact_4broker",
        "collision_plus_2broker",
        "collision_hash_3broker",
        "collision_rewrite_2broker",
        "separable_plain_2broker",
        "separable_plain_3broker",
        "separable_rewrite_2broker",
        "separable_wildcard_3broker",
    )
    cases: list[Scenario] = []
    idx = 1
    for seed in range(42, 52):
        for variant in variants:
            case_id = f"g{idx:03d}"
            cases.append(_make_generated_chain_case(case_id, variant, seed))
            idx += 1
    return cases
