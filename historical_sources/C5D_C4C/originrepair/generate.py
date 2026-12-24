from __future__ import annotations

from dataclasses import replace
from typing import Iterable

import numpy as np

from .model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription


SENSORS = ("temperature", "pressure", "vibration", "humidity", "flow", "rpm")


def _allow(rule_id: str, broker: str, principal: str, operation: str, topic_filter: str) -> ACLRule:
    return ACLRule(rule_id, broker, principal, operation, topic_filter, "allow")  # type: ignore[arg-type]


def _mapped_topic(bridge: Bridge, topic: str) -> str:
    # Generator-side deterministic mirror used only while constructing ACLs.
    if bridge.local_prefix:
        if not topic.startswith(bridge.local_prefix):
            raise ValueError(f"topic {topic!r} does not start with {bridge.local_prefix!r}")
        topic = topic[len(bridge.local_prefix):]
    return f"{bridge.remote_prefix}{topic}"


def make_collision_case(seed: int, variant: str) -> Scenario:
    """Create one deterministic positive C2 origin-collision case.

    Variants deliberately exercise different already-frozen semantic features;
    they are not random copies of M1. Every case has one required and one
    forbidden origin that are locally distinct at the source and collapse to
    the same bridge identity/topic after the first bridge.
    """
    rng = np.random.default_rng(seed)
    sensor = SENSORS[seed % len(SENSORS)]
    zone = int(rng.integers(1, 8))

    if variant == "exact_2broker":
        n_brokers = 2
        start_topic = f"plant/zone{zone}/{sensor}"
        bridge_filter = "plant/#"
        publisher_filter = "plant/#"
        sub_filter = "plant/#"
        rewrite = False
    elif variant == "rewrite_2broker":
        n_brokers = 2
        start_topic = f"edge{seed}/plant/zone{zone}/{sensor}"
        bridge_filter = "plant/#"
        publisher_filter = f"edge{seed}/plant/#"
        sub_filter = f"core{seed}/plant/#"
        rewrite = True
    elif variant == "multihop":
        n_brokers = 3 + (seed % 3)  # 3..5 brokers
        start_topic = f"plant/zone{zone}/{sensor}"
        bridge_filter = "plant/#"
        publisher_filter = "plant/#"
        sub_filter = "plant/#"
        rewrite = False
    elif variant == "wildcard":
        n_brokers = 2 + (seed % 2)  # 2..3 brokers
        start_topic = f"plant/zone{zone}/{sensor}"
        bridge_filter = "plant/+/+"
        publisher_filter = "plant/+/+"
        sub_filter = "plant/#"
        rewrite = False
    else:
        raise ValueError(f"unknown C2 collision variant: {variant}")

    brokers = [Broker(f"B{i}", "deny") for i in range(n_brokers)]
    clients = [
        Client(f"good_{seed}", "B0", "publisher", "trusted"),
        Client(f"bad_{seed}", "B0", "publisher", "untrusted"),
        Client(f"sub_{seed}", f"B{n_brokers-1}", "subscriber", "protected"),
    ]

    bridges: list[Bridge] = []
    current_topic = start_topic
    topic_at_broker = [current_topic]
    for i in range(n_brokers - 1):
        if rewrite and i == 0:
            local_prefix = f"edge{seed}/"
            remote_prefix = f"core{seed}/"
        else:
            local_prefix = ""
            remote_prefix = ""
        bridge = Bridge(
            id=f"br_{seed}_{i}_{i+1}",
            src=f"B{i}",
            dst=f"B{i+1}",
            visible_identity=f"bridge_{seed}_{i}_{i+1}",
            topic_filter=bridge_filter,
            local_prefix=local_prefix,
            remote_prefix=remote_prefix,
            cost=5,
        )
        bridges.append(bridge)
        current_topic = _mapped_topic(bridge, current_topic)
        topic_at_broker.append(current_topic)

    acls: list[ACLRule] = [
        _allow("a_good", "B0", f"good_{seed}", "publish", publisher_filter),
        _allow("a_bad", "B0", f"bad_{seed}", "publish", publisher_filter),
    ]
    for i, bridge in enumerate(bridges):
        src_topic = topic_at_broker[i]
        dst_topic = topic_at_broker[i + 1]
        # Exact topics here intentionally avoid generator-side ambiguity while
        # bridge and publisher filters still exercise +/# matching variants.
        acls.append(_allow(f"a_br_read_{i}", bridge.src, bridge.visible_identity, "subscribe", src_topic))
        acls.append(_allow(f"a_br_write_{i}", bridge.dst, bridge.visible_identity, "publish", dst_topic))

    final_topic = topic_at_broker[-1]
    acls.append(_allow("a_sub", f"B{n_brokers-1}", f"sub_{seed}", "subscribe", sub_filter))

    final_bridge = bridges[-1]
    repair_sites = [
        {"id": "B0.publisher_acl", "broker": "B0", "kinds": ["acl_deny"], "step_kinds": ["publish"]},
        {
            "id": f"B{n_brokers-1}.bridge_acl",
            "broker": f"B{n_brokers-1}",
            "kinds": ["acl_deny"],
            "step_kinds": ["bridge_publish"],
        },
    ]

    return Scenario(
        brokers=brokers,
        clients=clients,
        bridges=bridges,
        acls=acls,
        subscriptions=[Subscription(f"sub_{seed}", f"B{n_brokers-1}", sub_filter)],
        required_flows=[Flow(f"good_{seed}", f"sub_{seed}", start_topic)],
        forbidden_flows=[Flow(f"bad_{seed}", f"sub_{seed}", start_topic)],
        repair_sites=repair_sites,
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c2-v1",
            "family": "origin_collision",
            "variant": variant,
            "seed": seed,
            "expected_final_topic": final_topic,
            "downstream_site_id": repair_sites[1]["id"],
            "generator_version": "0.3",
        },
    )


def make_separable_control(seed: int) -> Scenario:
    """Negative control: same bridge identity, but downstream topics remain distinct."""
    zone = seed % 7 + 1
    sensor = SENSORS[seed % len(SENSORS)]
    good_topic = f"trusted/zone{zone}/{sensor}"
    bad_topic = f"untrusted/zone{zone}/{sensor}"
    bridge = Bridge(
        id=f"ctrl_br_{seed}",
        src="B0",
        dst="B1",
        visible_identity=f"ctrl_bridge_{seed}",
        topic_filter="#",
        cost=5,
    )
    sub = f"ctrl_sub_{seed}"
    acls = [
        _allow("a_good", "B0", f"ctrl_good_{seed}", "publish", "trusted/#"),
        _allow("a_bad", "B0", f"ctrl_bad_{seed}", "publish", "untrusted/#"),
        _allow("a_br_read", "B0", bridge.visible_identity, "subscribe", "#"),
        _allow("a_br_write", "B1", bridge.visible_identity, "publish", "#"),
        _allow("a_sub", "B1", sub, "subscribe", "#"),
    ]
    return Scenario(
        brokers=[Broker("B0", "deny"), Broker("B1", "deny")],
        clients=[
            Client(f"ctrl_good_{seed}", "B0", "publisher", "trusted"),
            Client(f"ctrl_bad_{seed}", "B0", "publisher", "untrusted"),
            Client(sub, "B1", "subscriber", "protected"),
        ],
        bridges=[bridge],
        acls=acls,
        subscriptions=[Subscription(sub, "B1", "#")],
        required_flows=[Flow(f"ctrl_good_{seed}", sub, good_topic)],
        forbidden_flows=[Flow(f"ctrl_bad_{seed}", sub, bad_topic)],
        repair_sites=[
            {"id": "B0.publisher_acl", "broker": "B0", "kinds": ["acl_deny"], "step_kinds": ["publish"]},
            {"id": "B1.bridge_acl", "broker": "B1", "kinds": ["acl_deny"], "step_kinds": ["bridge_publish"]},
        ],
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c2-v1",
            "family": "separable_control",
            "variant": "topic_distinguishable",
            "seed": seed,
            "downstream_site_id": "B1.bridge_acl",
            "generator_version": "0.3",
        },
    )


def generate_c2_cases(
    collision_seeds: Iterable[int] = range(42, 52),
    control_seeds: Iterable[int] = range(142, 152),
) -> list[Scenario]:
    variants = ("exact_2broker", "rewrite_2broker", "multihop", "wildcard")
    cases: list[Scenario] = []
    for seed in collision_seeds:
        for variant in variants:
            cases.append(make_collision_case(int(seed), variant))
    for seed in control_seeds:
        cases.append(make_separable_control(int(seed)))
    return cases


def _c3_chain_collision(
    seed: int,
    *,
    family: str,
    rewrite: bool = False,
    wildcard: bool = False,
    constrained: bool = False,
) -> Scenario:
    """Small exact C3 instance with multiple forbidden origins.

    The required and forbidden origins share a downstream bridge observation.
    Unconstrained cases remain repairable at B0; constrained cases expose only
    the downstream site and are deliberately UNSAT under the configured repair
    language.  Seeds vary broker count, topic class, and the number of bad
    publishers without changing the admission invariant.
    """
    rng = np.random.default_rng(seed)
    n_brokers = 2 + (seed % 3)  # 2..4
    n_bad = 2 + (seed % 2)      # 2..3
    sensor = SENSORS[seed % len(SENSORS)]
    zone = int(rng.integers(1, 10))

    if rewrite:
        start_topic = f"edge{seed}/plant/zone{zone}/{sensor}"
        publisher_filter = f"edge{seed}/plant/#"
        bridge_filter = "plant/#"
        sub_filter = f"core{seed}/plant/#"
    else:
        start_topic = f"plant/zone{zone}/{sensor}"
        publisher_filter = "plant/+/+" if wildcard else "plant/#"
        bridge_filter = "plant/+/+" if wildcard else "plant/#"
        sub_filter = "plant/#"

    brokers = [Broker(f"B{i}", "deny") for i in range(n_brokers)]
    good = f"good_{family}_{seed}"
    bads = [f"bad{j}_{family}_{seed}" for j in range(n_bad)]
    sub = f"sub_{family}_{seed}"
    clients = [Client(good, "B0", "publisher", "trusted")]
    clients.extend(Client(x, "B0", "publisher", "untrusted") for x in bads)
    clients.append(Client(sub, f"B{n_brokers-1}", "subscriber", "protected"))

    bridges: list[Bridge] = []
    topic_at_broker = [start_topic]
    current_topic = start_topic
    for i in range(n_brokers - 1):
        local_prefix = f"edge{seed}/" if rewrite and i == 0 else ""
        remote_prefix = f"core{seed}/" if rewrite and i == 0 else ""
        effective_filter = (
            bridge_filter
            if not rewrite or i == 0
            else f"core{seed}/plant/#"
        )
        bridge = Bridge(
            id=f"c3_br_{family}_{seed}_{i}_{i+1}",
            src=f"B{i}",
            dst=f"B{i+1}",
            visible_identity=f"c3_bridge_{family}_{seed}_{i}_{i+1}",
            topic_filter=effective_filter,
            local_prefix=local_prefix,
            remote_prefix=remote_prefix,
            cost=5,
        )
        bridges.append(bridge)
        current_topic = _mapped_topic(bridge, current_topic)
        topic_at_broker.append(current_topic)

    acls: list[ACLRule] = [_allow("a_good", "B0", good, "publish", publisher_filter)]
    for j, bad in enumerate(bads):
        acls.append(_allow(f"a_bad_{j}", "B0", bad, "publish", publisher_filter))
    for i, bridge in enumerate(bridges):
        acls.append(
            _allow(
                f"a_br_read_{i}", bridge.src, bridge.visible_identity, "subscribe", topic_at_broker[i]
            )
        )
        acls.append(
            _allow(
                f"a_br_write_{i}", bridge.dst, bridge.visible_identity, "publish", topic_at_broker[i + 1]
            )
        )
    acls.append(_allow("a_sub", f"B{n_brokers-1}", sub, "subscribe", sub_filter))

    source_site = {
        "id": "B0.publisher_acl",
        "broker": "B0",
        "kinds": ["acl_deny"],
        "step_kinds": ["publish"],
        "cost": 1,
    }
    downstream_site = {
        "id": f"B{n_brokers-1}.bridge_acl",
        "broker": f"B{n_brokers-1}",
        "kinds": ["acl_deny"],
        "step_kinds": ["bridge_publish"],
        "cost": 5,
    }
    sites = [downstream_site] if constrained else [source_site, downstream_site]

    return Scenario(
        brokers=brokers,
        clients=clients,
        bridges=bridges,
        acls=acls,
        subscriptions=[Subscription(sub, f"B{n_brokers-1}", sub_filter)],
        required_flows=[Flow(good, sub, start_topic)],
        forbidden_flows=[Flow(bad, sub, start_topic) for bad in bads],
        repair_sites=sites,
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c3-v1",
            "family": family,
            "seed": seed,
            "generator_version": "0.4",
            "downstream_site_id": downstream_site["id"],
            "source_site_id": source_site["id"],
            "expected_status": "unsat" if constrained else "sat",
            "expected_optimum_cost": None if constrained else n_bad,
            "expected_optimum_edits": None if constrained else n_bad,
            "bad_publishers": n_bad,
            "relaxed_source_site": source_site,
        },
    )


def make_c3_parallel_paths(seed: int) -> Scenario:
    """Repairable case where one forbidden flow has two independent paths.

    Only sink-side bridge-publish edits are legal. Because the two incoming
    bridges have different visible identities, both forbidden paths must be cut.
    Required traffic uses a different topic and therefore survives both denies.
    """
    sensor = SENSORS[seed % len(SENSORS)]
    good_topic = f"trusted/zone{seed % 9 + 1}/{sensor}"
    bad_topic = f"untrusted/zone{seed % 9 + 1}/{sensor}"
    good = f"parallel_good_{seed}"
    bad = f"parallel_bad_{seed}"
    sub = f"parallel_sub_{seed}"
    brokers = [Broker(x, "deny") for x in ("B0", "B1", "B2", "B3")]
    bridges = [
        Bridge(f"p_{seed}_01", "B0", "B1", f"pbridge_{seed}_01", "#", cost=1),
        Bridge(f"p_{seed}_13", "B1", "B3", f"pbridge_{seed}_13", "#", cost=1),
        Bridge(f"p_{seed}_02", "B0", "B2", f"pbridge_{seed}_02", "#", cost=1),
        Bridge(f"p_{seed}_23", "B2", "B3", f"pbridge_{seed}_23", "#", cost=1),
    ]
    acls = [
        _allow("a_good", "B0", good, "publish", "trusted/#"),
        _allow("a_bad", "B0", bad, "publish", "untrusted/#"),
    ]
    for i, bridge in enumerate(bridges):
        acls.append(_allow(f"a_pr_{i}", bridge.src, bridge.visible_identity, "subscribe", "#"))
        acls.append(_allow(f"a_pw_{i}", bridge.dst, bridge.visible_identity, "publish", "#"))
    acls.append(_allow("a_sub", "B3", sub, "subscribe", "#"))
    sink_site = {
        "id": "B3.branch_bridge_acl",
        "broker": "B3",
        "kinds": ["acl_deny"],
        "step_kinds": ["bridge_publish"],
        "cost": 1,
    }
    return Scenario(
        brokers=brokers,
        clients=[
            Client(good, "B0", "publisher", "trusted"),
            Client(bad, "B0", "publisher", "untrusted"),
            Client(sub, "B3", "subscriber", "protected"),
        ],
        bridges=bridges,
        acls=acls,
        subscriptions=[Subscription(sub, "B3", "#")],
        required_flows=[Flow(good, sub, good_topic)],
        forbidden_flows=[Flow(bad, sub, bad_topic)],
        repair_sites=[sink_site],
        repair_costs={"local_acl": 1, "bridge_acl": 1, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c3-v1",
            "family": "parallel_paths",
            "seed": seed,
            "generator_version": "0.4",
            "downstream_site_id": sink_site["id"],
            "expected_status": "sat",
            "expected_optimum_cost": 2,
            "expected_optimum_edits": 2,
        },
    )


def make_c3_cycle_stress(seed: int) -> Scenario:
    """Small cyclic bridge graph whose simple delivery paths remain finite."""
    sensor = SENSORS[seed % len(SENSORS)]
    topic = f"plant/cycle{seed % 5 + 1}/{sensor}"
    good = f"cycle_good_{seed}"
    bad = f"cycle_bad_{seed}"
    sub = f"cycle_sub_{seed}"
    brokers = [Broker("B0", "deny"), Broker("B1", "deny"), Broker("B2", "deny")]
    bridges = [
        Bridge(f"cy_{seed}_01", "B0", "B1", f"cybridge_{seed}_01", "plant/#", cost=5),
        Bridge(f"cy_{seed}_10", "B1", "B0", f"cybridge_{seed}_10", "plant/#", cost=5),
        Bridge(f"cy_{seed}_12", "B1", "B2", f"cybridge_{seed}_12", "plant/#", cost=5),
    ]
    acls = [
        _allow("a_good", "B0", good, "publish", "plant/#"),
        _allow("a_bad", "B0", bad, "publish", "plant/#"),
    ]
    for i, bridge in enumerate(bridges):
        acls.append(_allow(f"a_cr_{i}", bridge.src, bridge.visible_identity, "subscribe", topic))
        acls.append(_allow(f"a_cw_{i}", bridge.dst, bridge.visible_identity, "publish", topic))
    acls.append(_allow("a_sub", "B2", sub, "subscribe", "plant/#"))
    source_site = {
        "id": "B0.publisher_acl",
        "broker": "B0",
        "kinds": ["acl_deny"],
        "step_kinds": ["publish"],
        "cost": 1,
    }
    sink_site = {
        "id": "B2.bridge_acl",
        "broker": "B2",
        "kinds": ["acl_deny"],
        "step_kinds": ["bridge_publish"],
        "cost": 5,
    }
    return Scenario(
        brokers=brokers,
        clients=[
            Client(good, "B0", "publisher", "trusted"),
            Client(bad, "B0", "publisher", "untrusted"),
            Client(sub, "B2", "subscriber", "protected"),
        ],
        bridges=bridges,
        acls=acls,
        subscriptions=[Subscription(sub, "B2", "plant/#")],
        required_flows=[Flow(good, sub, topic)],
        forbidden_flows=[Flow(bad, sub, topic)],
        repair_sites=[source_site, sink_site],
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata={
            "schema_version": "c3-v1",
            "family": "cycle_stress",
            "seed": seed,
            "generator_version": "0.4",
            "downstream_site_id": sink_site["id"],
            "expected_status": "sat",
            "expected_optimum_cost": 1,
            "expected_optimum_edits": 1,
        },
    )


def make_c3_case(seed: int, family: str) -> Scenario:
    if family == "multiflow_collision":
        return _c3_chain_collision(seed, family=family)
    if family == "rewrite_multiflow":
        return _c3_chain_collision(seed, family=family, rewrite=True)
    if family == "wildcard_multiflow":
        return _c3_chain_collision(seed, family=family, wildcard=True)
    if family == "constrained_unrepairable":
        return _c3_chain_collision(seed, family=family, constrained=True)
    if family == "parallel_paths":
        return make_c3_parallel_paths(seed)
    if family == "cycle_stress":
        return make_c3_cycle_stress(seed)
    raise ValueError(f"unknown C3 family: {family}")


def make_c3_relaxed_counterpart(scenario: Scenario) -> Scenario:
    """Add the intentionally excluded source repair site for an UNSAT control."""
    if scenario.metadata.get("family") != "constrained_unrepairable":
        raise ValueError("relaxed counterpart is defined only for constrained_unrepairable")
    source_site = scenario.metadata.get("relaxed_source_site")
    if not isinstance(source_site, dict):
        raise ValueError("scenario metadata lacks relaxed_source_site")
    metadata = dict(scenario.metadata)
    metadata["family"] = "constrained_unrepairable_relaxed_oracle"
    metadata["expected_status"] = "sat"
    metadata["expected_optimum_cost"] = int(metadata.get("bad_publishers", 1))
    metadata["expected_optimum_edits"] = int(metadata.get("bad_publishers", 1))
    return replace(scenario, repair_sites=[source_site, *scenario.repair_sites], metadata=metadata)


def generate_c3_cases(seeds: Iterable[int] = range(42, 52)) -> list[Scenario]:
    """Generate 60 small exact instances for solver-correctness checkpoint C3."""
    families = (
        "multiflow_collision",
        "rewrite_multiflow",
        "wildcard_multiflow",
        "parallel_paths",
        "constrained_unrepairable",
        "cycle_stress",
    )
    cases: list[Scenario] = []
    for seed in seeds:
        for family in families:
            cases.append(make_c3_case(int(seed), family))
    return cases
