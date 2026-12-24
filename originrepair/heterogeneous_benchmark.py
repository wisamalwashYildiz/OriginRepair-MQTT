from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

from .model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription


SENSORS = ("temperature", "pressure", "vibration", "humidity", "flow", "rpm")


@dataclass(frozen=True, slots=True)
class HeterogeneousProfile:
    id: str
    brokers: int
    publishers: int
    density: str
    topic_mode: str
    collision_rate: float
    weight_mode: str
    rewrite: bool = False


# C5B is deliberately not a larger copy of C5A.  Every seed changes the DAG
# edges, subscriber allocation, colliding origin pairs, and topic/filter mix.
# Profiles stratify size, density, collision prevalence, and repair-cost model.
HETEROGENEOUS_PROFILES: tuple[HeterogeneousProfile, ...] = (
    HeterogeneousProfile("h1_b4_p25_sparse_exact_c0_uniform", 4, 25, "sparse", "exact", 0.00, "uniform"),
    HeterogeneousProfile("h2_b4_p25_dense_plus_c25_weighted", 4, 25, "dense", "plus", 0.25, "weighted"),
    HeterogeneousProfile("h3_b8_p50_sparse_rewrite_c0_weighted", 8, 50, "sparse", "mixed", 0.00, "weighted", True),
    HeterogeneousProfile("h4_b8_p50_sparse_mixed_c10_uniform", 8, 50, "sparse", "mixed", 0.10, "uniform"),
    HeterogeneousProfile("h5_b8_p50_dense_hash_c50_weighted", 8, 50, "dense", "hash", 0.50, "weighted"),
    HeterogeneousProfile("h6_b16_p100_sparse_mixed_c0_uniform", 16, 100, "sparse", "mixed", 0.00, "uniform"),
    HeterogeneousProfile("h7_b16_p100_sparse_rewrite_c25_weighted", 16, 100, "sparse", "mixed", 0.25, "weighted", True),
    HeterogeneousProfile("h8_b16_p100_dense_hash_c50_uniform", 16, 100, "dense", "hash", 0.50, "uniform"),
)


def _allow(rule_id: str, broker: str, principal: str, operation: str, topic_filter: str) -> ACLRule:
    return ACLRule(rule_id, broker, principal, operation, topic_filter, "allow")  # type: ignore[arg-type]


def _site(site_id: str, broker: str, step_kind: str) -> dict:
    return {"id": site_id, "broker": broker, "kinds": ["acl_deny"], "step_kinds": [step_kind]}


def _profile(profile_id: str) -> HeterogeneousProfile:
    for p in HETEROGENEOUS_PROFILES:
        if p.id == profile_id:
            return p
    raise ValueError(f"unknown heterogeneous profile: {profile_id}")


def _path_count(brokers: int, edges: set[tuple[int, int]]) -> int:
    counts = [0] * brokers
    counts[0] = 1
    incoming: dict[int, list[int]] = {i: [] for i in range(brokers)}
    for u, v in edges:
        incoming[v].append(u)
    for v in range(1, brokers):
        counts[v] = sum(counts[u] for u in incoming[v])
    return counts[-1]


def _make_random_dag(profile: HeterogeneousProfile, rng: np.random.Generator) -> tuple[list[tuple[int, int]], int]:
    """Create a deterministic-per-seed acyclic topology with bounded path count.

    A chain backbone guarantees reachability through every broker. Random forward
    chords then add structural heterogeneity.  The path cap protects the exact
    path-cut encoding from accidental exponential blow-up; the cap is an
    explicit benchmark admission rule rather than silent truncation.
    """
    n = profile.brokers
    edges: set[tuple[int, int]] = {(i, i + 1) for i in range(n - 1)}
    candidates = [(u, v) for u in range(n - 1) for v in range(u + 2, n)]
    rng.shuffle(candidates)

    if profile.density == "sparse":
        target_extra = max(1, n // 3)
        max_paths = 12 if n <= 8 else 16
    elif profile.density == "dense":
        target_extra = max(2, n)
        max_paths = 24 if n <= 8 else 32
    else:
        raise ValueError(profile.density)

    added = 0
    for edge in candidates:
        trial = set(edges)
        trial.add(edge)
        paths = _path_count(n, trial)
        if paths > max_paths:
            continue
        edges = trial
        added += 1
        if added >= target_extra:
            break

    # The backbone has one path; every benchmark DAG must have at least two.
    if _path_count(n, edges) < 2:
        edges.add((0, n - 1))
    return sorted(edges), _path_count(n, edges)


def _source_topic(seed: int, subscriber_index: int, idx: int, namespace: str, rewrite: bool) -> str:
    sensor = SENSORS[(seed * 3 + idx * 5 + subscriber_index) % len(SENSORS)]
    zone = 1 + ((seed * 11 + idx * 7 + subscriber_index) % 23)
    body = f"plant/s{subscriber_index:02d}/{namespace}/z{zone:02d}/c{idx:03d}/{sensor}"
    return f"edge{seed}/{body}" if rewrite else body


def _final_topic(source_topic: str, seed: int, rewrite: bool) -> str:
    if not rewrite:
        return source_topic
    prefix = f"edge{seed}/"
    if not source_topic.startswith(prefix):
        raise ValueError("rewrite source topic missing expected edge prefix")
    return f"core{seed}/{source_topic[len(prefix):]}"


def _filter_for_topic(topic: str, mode: str, selector: int) -> str:
    levels = topic.split("/")
    if mode == "exact":
        return topic
    if mode == "plus":
        if len(levels) < 2:
            return topic
        levels[-1] = "+"
        return "/".join(levels)
    if mode == "hash":
        # Keep the rewrite/core prefix (if present), plant, and subscriber
        # namespace; the remainder is intentionally wildcarded.
        keep = 3 if levels and levels[0].startswith("core") else 2
        keep = min(keep + 1, len(levels))
        return "/".join(levels[:keep] + ["#"])
    if mode == "mixed":
        return _filter_for_topic(topic, ("exact", "plus", "hash")[selector % 3], selector)
    raise ValueError(mode)


def make_heterogeneous_case(seed: int, profile_id: str) -> Scenario:
    profile = _profile(profile_id)
    rng = np.random.default_rng(seed * 10007 + sum(map(ord, profile.id)))
    edge_pairs, path_count = _make_random_dag(profile, rng)

    broker_ids = [f"B{i}" for i in range(profile.brokers)]
    final_broker = broker_ids[-1]
    brokers = [Broker(b, "deny") for b in broker_ids]

    # All B0 outgoing bridges apply the same rewrite, so every alternate path
    # converges on the same downstream topic namespace. Other edges are identity
    # mappings. This keeps path diversity orthogonal to topic mapping.
    bridges: list[Bridge] = []
    for edge_index, (u, v) in enumerate(edge_pairs):
        rewrite_here = profile.rewrite and u == 0
        bridges.append(
            Bridge(
                id=f"br_{seed}_{edge_index:02d}_{u}_{v}",
                src=f"B{u}",
                dst=f"B{v}",
                visible_identity=f"bridge_{seed}_{edge_index:02d}_{u}_{v}",
                topic_filter="#",
                local_prefix=f"edge{seed}/" if rewrite_here else "",
                remote_prefix=f"core{seed}/" if rewrite_here else "",
                cost=5,
            )
        )

    n_bad = profile.publishers // 2
    n_good = profile.publishers - n_bad
    base_subscribers = max(4, min(20, profile.publishers // 8))
    jitter = int(rng.integers(-1, 2))
    n_subs = max(3, min(24, base_subscribers + jitter))
    subscribers = [f"sub_{profile.id}_{seed}_{j:02d}" for j in range(n_subs)]

    clients: list[Client] = []
    acls: list[ACLRule] = []
    subscriptions_by_client: dict[str, set[str]] = {s: set() for s in subscribers}
    required: list[Flow] = []
    forbidden: list[Flow] = []
    background: list[dict] = []

    for sub in subscribers:
        clients.append(Client(sub, final_broker, "subscriber", "protected"))

    good_ids: list[str] = []
    good_records: list[tuple[str, str, str]] = []  # (origin, subscriber, source topic)
    for i in range(n_good):
        sub_index = int(rng.integers(0, n_subs))
        sub = subscribers[sub_index]
        topic = _source_topic(seed, sub_index, i, "trusted", profile.rewrite)
        gid = f"g_{profile.id}_{seed}_{i:03d}"
        good_ids.append(gid)
        good_records.append((gid, sub, topic))
        clients.append(Client(gid, "B0", "publisher", "trusted"))
        acls.append(_allow(f"a_g_{i:03d}", "B0", gid, "publish", topic))
        required.append(Flow(gid, sub, topic))
        subscriptions_by_client[sub].add(_filter_for_topic(_final_topic(topic, seed, profile.rewrite), profile.topic_mode, i))

    collision_count = int(round(profile.collision_rate * n_bad))
    if profile.collision_rate > 0 and collision_count == 0:
        collision_count = 1
    collision_count = min(collision_count, n_bad)
    collision_indices = set(int(x) for x in rng.choice(n_bad, size=collision_count, replace=False)) if collision_count else set()

    for i in range(n_bad):
        bid = f"b_{profile.id}_{seed}_{i:03d}"
        clients.append(Client(bid, "B0", "publisher", "untrusted"))
        if i in collision_indices:
            good_idx = int(rng.integers(0, len(good_records)))
            _, sub, topic = good_records[good_idx]
        else:
            sub_index = int(rng.integers(0, n_subs))
            sub = subscribers[sub_index]
            topic = _source_topic(seed, sub_index, i, "untrusted", profile.rewrite)
        acls.append(_allow(f"a_b_{i:03d}", "B0", bid, "publish", topic))
        forbidden.append(Flow(bid, sub, topic))
        subscriptions_by_client[sub].add(_filter_for_topic(_final_topic(topic, seed, profile.rewrite), profile.topic_mode, 1000 + i))

        if i not in collision_indices:
            # Benign, non-required traffic intentionally shares the forbidden
            # topic. A downstream topic deny removes it; an origin-specific B0
            # deny preserves it. This gives collateral-denial evidence without
            # weakening the hard required-flow constraints.
            gid = good_ids[int(rng.integers(0, len(good_ids)))]
            acls.append(_allow(f"a_bg_{i:03d}", "B0", gid, "publish", topic))
            background.append({"origin": gid, "subscriber": sub, "logical_topic_class": topic})

    subscriptions: list[Subscription] = []
    sub_rule_index = 0
    for sub in subscribers:
        filters = sorted(subscriptions_by_client[sub])
        # Every subscriber receives at least one assigned required/forbidden flow
        # only if the RNG selected it. Unused subscriber clients are harmless,
        # but do not add broad authorization for them.
        for flt in filters:
            subscriptions.append(Subscription(sub, final_broker, flt))
            acls.append(_allow(f"a_sub_{sub_rule_index:04d}", final_broker, sub, "subscribe", flt))
            sub_rule_index += 1

    # Bridge ACLs are intentionally compact wildcard rules. This benchmark is
    # about graph/origin heterogeneity rather than inflating ACL count with one
    # bridge rule per topic; wildcard semantics were already broker-validated in
    # C4A/C4B.
    for j, bridge in enumerate(bridges):
        acls.append(_allow(f"a_br_read_{j:03d}", bridge.src, bridge.visible_identity, "subscribe", "#"))
        acls.append(_allow(f"a_br_write_{j:03d}", bridge.dst, bridge.visible_identity, "publish", "#"))

    repair_sites = [_site("B0.publisher_acl", "B0", "publish")]
    for broker in broker_ids[1:]:
        repair_sites.append(_site(f"{broker}.bridge_acl", broker, "bridge_publish"))

    if profile.weight_mode == "uniform":
        repair_costs = {"local_acl": 1, "bridge_acl": 1, "namespace_rewrite": 1}
    elif profile.weight_mode == "weighted":
        repair_costs = {"local_acl": 1, "bridge_acl": 5, "namespace_rewrite": 10}
    else:
        raise ValueError(profile.weight_mode)

    topology_signature = ";".join(f"{u}>{v}" for u, v in edge_pairs)
    actual_collision_rate = collision_count / n_bad if n_bad else 0.0
    metadata = {
        "schema_version": "c5b-v1",
        "generator_version": "0.8",
        "stage": "c5b_heterogeneous_main",
        "seed": seed,
        "profile": profile.id,
        "brokers": profile.brokers,
        "publishers": profile.publishers,
        "subscribers": n_subs,
        "topology": f"random_{profile.density}_dag",
        "topology_signature": topology_signature,
        "edge_count": len(edge_pairs),
        "source_to_sink_path_count": path_count,
        "topic_mode": profile.topic_mode,
        "rewrite": profile.rewrite,
        "weight_mode": profile.weight_mode,
        "collision_rate_target": profile.collision_rate,
        "collision_count": collision_count,
        "collision_rate_actual": actual_collision_rate,
        "collision_expected": collision_count > 0,
        "downstream_site_id": f"{final_broker}.bridge_acl",
        "background_flows": background,
        "admission_expected_b1": "unsat" if collision_count else "sat",
        "admission_expected_b2": "unsat_abstract_conflict" if collision_count else "sat",
    }

    # Deterministic shuffling catches accidental construction-order dependence.
    rng.shuffle(acls)
    rng.shuffle(clients)
    rng.shuffle(subscriptions)

    return Scenario(
        brokers=brokers,
        clients=clients,
        bridges=bridges,
        acls=acls,
        subscriptions=subscriptions,
        required_flows=required,
        forbidden_flows=forbidden,
        repair_sites=repair_sites,
        repair_costs=repair_costs,
        metadata=metadata,
    )


def generate_c5b_cases(seeds: Iterable[int] = range(42, 52)) -> list[Scenario]:
    cases: list[Scenario] = []
    for seed in seeds:
        for profile in HETEROGENEOUS_PROFILES:
            cases.append(make_heterogeneous_case(int(seed), profile.id))
    return cases
