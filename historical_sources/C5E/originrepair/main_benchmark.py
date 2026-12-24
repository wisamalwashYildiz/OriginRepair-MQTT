from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

from .model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription
from .mqtt_semantics import bridge_map


SENSORS = ("temperature", "pressure", "vibration", "humidity", "flow", "rpm")


@dataclass(frozen=True, slots=True)
class BenchmarkProfile:
    id: str
    brokers: int
    publishers: int
    topology: str
    topic_mode: str


PROFILES: tuple[BenchmarkProfile, ...] = (
    BenchmarkProfile("p1_b2_pub10_exact", 2, 10, "chain", "exact"),
    BenchmarkProfile("p2_b4_pub25_plus", 4, 25, "chain", "plus"),
    BenchmarkProfile("p3_b8_pub50_rewrite", 8, 50, "chain", "rewrite"),
    BenchmarkProfile("p4_b16_pub100_hash", 16, 100, "chain", "hash"),
    BenchmarkProfile("p5_b16_pub50_dualdag", 16, 50, "dual_chain", "hash"),
)


def _allow(rule_id: str, broker: str, principal: str, operation: str, topic_filter: str) -> ACLRule:
    return ACLRule(rule_id, broker, principal, operation, topic_filter, "allow")  # type: ignore[arg-type]


def _site(site_id: str, broker: str, step_kind: str) -> dict:
    return {"id": site_id, "broker": broker, "kinds": ["acl_deny"], "step_kinds": [step_kind]}


def _profile(profile_id: str) -> BenchmarkProfile:
    for p in PROFILES:
        if p.id == profile_id:
            return p
    raise ValueError(f"unknown benchmark profile: {profile_id}")


def _topic(seed: int, idx: int, namespace: str, *, rewrite: bool) -> str:
    sensor = SENSORS[(seed + idx) % len(SENSORS)]
    zone = 1 + ((seed * 7 + idx * 3) % 19)
    core = f"{namespace}/z{zone}/c{idx:03d}/{sensor}"
    return f"edge{seed}/{core}" if rewrite else core


def _bridge_filter(topic_mode: str, seed: int, *, first: bool, after_rewrite: bool) -> str:
    if topic_mode == "exact":
        return "#"
    if topic_mode == "plus":
        # The generated topics have four levels after any rewrite prefix.
        return "plant/+/+/+"
    if topic_mode == "hash":
        return "plant/#"
    if topic_mode == "rewrite":
        if first:
            return "plant/#"  # local prefix is prepended by bridge semantics
        return f"core{seed}/plant/#" if after_rewrite else "plant/#"
    raise ValueError(topic_mode)


def _build_chain(profile: BenchmarkProfile, seed: int) -> tuple[list[Bridge], list[str]]:
    bridges: list[Bridge] = []
    for i in range(profile.brokers - 1):
        first = i == 0
        rewrite = profile.topic_mode == "rewrite" and first
        bridges.append(
            Bridge(
                id=f"br_{seed}_{i}_{i+1}",
                src=f"B{i}",
                dst=f"B{i+1}",
                visible_identity=f"bridge_{seed}_{i}_{i+1}",
                topic_filter=_bridge_filter(
                    profile.topic_mode,
                    seed,
                    first=first,
                    after_rewrite=(profile.topic_mode == "rewrite" and not first),
                ),
                local_prefix=f"edge{seed}/" if rewrite else "",
                remote_prefix=f"core{seed}/" if rewrite else "",
                cost=5,
            )
        )
    return bridges, [f"B{i}" for i in range(profile.brokers)]


def _build_dual_chain(profile: BenchmarkProfile, seed: int) -> tuple[list[Bridge], list[str]]:
    """Two internally disjoint B0->Bfinal chains using all brokers.

    For 16 brokers: B0 branches into B1..B7 and B8..B14, then both paths merge
    at B15. This creates exactly two simple delivery paths per flow without an
    exponential path family.
    """
    if profile.brokers < 4:
        raise ValueError("dual_chain needs at least four brokers")
    final = profile.brokers - 1
    internal = list(range(1, final))
    cut = (len(internal) + 1) // 2
    branches = [internal[:cut], internal[cut:]]
    bridges: list[Bridge] = []
    edge_no = 0
    for branch in branches:
        path = [0, *branch, final]
        for a, b in zip(path, path[1:]):
            bridges.append(
                Bridge(
                    id=f"br_{seed}_e{edge_no:02d}_{a}_{b}",
                    src=f"B{a}",
                    dst=f"B{b}",
                    visible_identity=f"bridge_{seed}_e{edge_no:02d}_{a}_{b}",
                    topic_filter="plant/#",
                    cost=5,
                )
            )
            edge_no += 1
    return bridges, [f"B{i}" for i in range(profile.brokers)]


def _final_topic_for_chain(bridges: list[Bridge], start_topic: str, final_broker: str) -> str:
    """Project one topic along the lexical first path for ACL generation.

    Chain profiles have one path. Dual-chain profiles do not rewrite topics, so
    this also returns the correct final topic for both branches.
    """
    topic = start_topic
    broker = "B0"
    seen = set()
    while broker != final_broker:
        candidates = sorted((b for b in bridges if b.src == broker), key=lambda x: x.id)
        if not candidates:
            raise ValueError(f"no path from {broker} to {final_broker}")
        bridge = candidates[0]
        if bridge.id in seen:
            raise ValueError("unexpected cycle in benchmark generator")
        seen.add(bridge.id)
        topic = bridge_map(bridge, topic)
        broker = bridge.dst
    return topic


def make_main_benchmark_case(seed: int, profile_id: str, case_class: str) -> Scenario:
    """Create one deterministic C5A medium-scale benchmark case.

    ``collision`` makes each forbidden origin share a topic with a legitimate
    origin, so all bridge-local observations collapse after the source broker.
    ``separable`` uses trusted/untrusted topic namespaces; downstream repair is
    feasible but intentionally more expensive and can deny non-required benign
    background traffic that shares the untrusted topic namespace.
    """
    profile = _profile(profile_id)
    if case_class not in {"collision", "separable"}:
        raise ValueError("case_class must be collision or separable")

    rng = np.random.default_rng(seed + sum(map(ord, profile.id)))
    if profile.topology == "chain":
        bridges, broker_ids = _build_chain(profile, seed)
    elif profile.topology == "dual_chain":
        bridges, broker_ids = _build_dual_chain(profile, seed)
    else:
        raise ValueError(profile.topology)

    final_broker = broker_ids[-1]
    n_good = profile.publishers // 2
    n_bad = profile.publishers - n_good
    n_subs = max(1, min(8, profile.publishers // 20 + 1))
    subscribers = [f"sub_{profile.id}_{seed}_{j}" for j in range(n_subs)]

    brokers = [Broker(b, "deny") for b in broker_ids]
    clients: list[Client] = []
    acls: list[ACLRule] = []
    subscriptions: list[Subscription] = []
    required: list[Flow] = []
    forbidden: list[Flow] = []
    background: list[dict] = []

    # Subscribers accept the entire generated namespace. Authorization remains
    # explicit even though the subscription is broad.
    for j, sub in enumerate(subscribers):
        clients.append(Client(sub, final_broker, "subscriber", "protected"))
        subscriptions.append(Subscription(sub, final_broker, "#"))
        acls.append(_allow(f"a_sub_{j}", final_broker, sub, "subscribe", "#"))

    rewrite = profile.topic_mode == "rewrite"
    good_topics: list[str] = []
    bad_topics: list[str] = []

    for i in range(n_good):
        namespace = "plant" if case_class == "collision" else "trusted"
        # Bridge filters are defined on plant/* for all profiles. For separable
        # controls, keep the bridge-routed body under plant/ and distinguish by
        # the second hierarchy level.
        if case_class == "separable":
            base = _topic(seed, i, "plant/trusted", rewrite=rewrite)
        else:
            base = _topic(seed, i, "plant", rewrite=rewrite)
        good_topics.append(base)

    for i in range(n_bad):
        if case_class == "collision":
            base = good_topics[i % n_good]
        else:
            base = _topic(seed, i, "plant/untrusted", rewrite=rewrite)
        bad_topics.append(base)

    # Make exact/plus bridge modes match the generated hierarchy. exact uses #
    # intentionally because the scaling dimension here is ACL/candidate count,
    # while exact topic behavior was already frozen in C4A/C4B.
    if profile.topic_mode == "plus":
        # plant/trusted/... would have five levels in separable controls, so use
        # a hash bridge there to keep the semantic feature valid.
        if case_class == "separable":
            bridges = [
                Bridge(b.id, b.src, b.dst, b.visible_identity, "plant/#", b.local_prefix, b.remote_prefix, b.cost)
                for b in bridges
            ]

    # Publisher identities are always locally distinct at B0.
    good_ids: list[str] = []
    for i, topic in enumerate(good_topics):
        gid = f"g_{profile.id}_{seed}_{i:03d}"
        good_ids.append(gid)
        clients.append(Client(gid, "B0", "publisher", "trusted"))
        acls.append(_allow(f"a_g_{i:03d}", "B0", gid, "publish", topic))
        sub = subscribers[i % n_subs]
        required.append(Flow(gid, sub, topic))

    bad_ids: list[str] = []
    for i, topic in enumerate(bad_topics):
        bid = f"b_{profile.id}_{seed}_{i:03d}"
        bad_ids.append(bid)
        clients.append(Client(bid, "B0", "publisher", "untrusted"))
        acls.append(_allow(f"a_b_{i:03d}", "B0", bid, "publish", topic))
        sub = subscribers[i % n_subs]
        forbidden.append(Flow(bid, sub, topic))

    if case_class == "separable":
        # Non-required but legitimate traffic on each untrusted topic. A
        # downstream topic-only deny blocks this traffic; an origin-specific B0
        # deny does not. This provides a real collateral-denial metric without
        # weakening the hard required-flow preservation constraints.
        for i, topic in enumerate(bad_topics):
            gid = good_ids[i % len(good_ids)]
            acls.append(_allow(f"a_bg_{i:03d}", "B0", gid, "publish", topic))
            sub = subscribers[(i + 1) % n_subs]
            background.append({"origin": gid, "subscriber": sub, "logical_topic_class": topic})

    # Bridge ACLs are generated from all distinct topics after each transition.
    # For each bridge, authorize its actual local subscription filter and all
    # mapped published topics it may carry.
    start_topics = sorted(set(good_topics + bad_topics))
    topics_by_broker: dict[str, set[str]] = {"B0": set(start_topics)}
    # Fixed-point projection is safe because benchmark topologies are acyclic.
    pending = True
    while pending:
        pending = False
        for bridge in sorted(bridges, key=lambda x: x.id):
            src_topics = topics_by_broker.get(bridge.src, set())
            if not src_topics:
                continue
            dst = topics_by_broker.setdefault(bridge.dst, set())
            before = len(dst)
            for t in src_topics:
                try:
                    dst.add(bridge_map(bridge, t))
                except Exception:
                    continue
            pending = pending or len(dst) != before

    for j, bridge in enumerate(sorted(bridges, key=lambda x: x.id)):
        # The bridge connection subscribes with its configured local filter.
        local_filter = f"{bridge.local_prefix}{bridge.topic_filter}"
        acls.append(_allow(f"a_br_read_{j:03d}", bridge.src, bridge.visible_identity, "subscribe", local_filter))
        for k, topic in enumerate(sorted(topics_by_broker.get(bridge.dst, set()))):
            acls.append(_allow(f"a_br_write_{j:03d}_{k:04d}", bridge.dst, bridge.visible_identity, "publish", topic))

    repair_sites = [_site("B0.publisher_acl", "B0", "publish")]
    for broker in broker_ids[1:]:
        repair_sites.append(_site(f"{broker}.bridge_acl", broker, "bridge_publish"))
    downstream_site = f"{final_broker}.bridge_acl"

    # Background flows are metadata-only so the frozen canonical Scenario schema
    # and all earlier scenario hashes remain untouched.
    metadata = {
        "schema_version": "c5a-v1",
        "generator_version": "0.7",
        "stage": "c5a_medium_main",
        "seed": seed,
        "profile": profile.id,
        "case_class": case_class,
        "brokers": profile.brokers,
        "publishers": profile.publishers,
        "subscribers": n_subs,
        "topology": profile.topology,
        "topic_mode": profile.topic_mode,
        "collision_expected": case_class == "collision",
        "downstream_site_id": downstream_site,
        "background_flows": background,
        "admission_expected_b1": "unsat" if case_class == "collision" else "sat",
        "admission_expected_b2": "unsat_abstract_conflict" if case_class == "collision" else "sat",
    }

    # Randomize only list ordering in a deterministic way to ensure the semantic
    # kernel does not accidentally depend on construction order.
    rng.shuffle(acls)
    rng.shuffle(clients)

    return Scenario(
        brokers=brokers,
        clients=clients,
        bridges=bridges,
        acls=acls,
        subscriptions=subscriptions,
        required_flows=required,
        forbidden_flows=forbidden,
        repair_sites=repair_sites,
        repair_costs={"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10},
        metadata=metadata,
    )


def generate_c5a_cases(seeds: Iterable[int] = range(42, 52)) -> list[Scenario]:
    cases: list[Scenario] = []
    for seed in seeds:
        for profile in PROFILES:
            for case_class in ("collision", "separable"):
                cases.append(make_main_benchmark_case(int(seed), profile.id, case_class))
    return cases
