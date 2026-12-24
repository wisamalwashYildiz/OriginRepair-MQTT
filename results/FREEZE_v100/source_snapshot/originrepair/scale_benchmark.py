from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

from .heterogeneous_benchmark import (
    SENSORS,
    HeterogeneousProfile,
    _allow,
    _filter_for_topic,
    _final_topic,
    _make_random_dag,
    _site,
    _source_topic,
)
from .model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription


@dataclass(frozen=True, slots=True)
class ScaleProfile:
    id: str
    brokers: int
    publishers: int
    density: str
    topic_mode: str
    collision_rate: float
    weight_mode: str
    rewrite: bool = False


# C5C is a scale-only tier, not another full baseline-comparison study. C5A/C5B
# already run B0-B4 + Proposed. Here we isolate the two exact solvers so 10
# deterministic seeds can reach 250/500 publishers and the 32-broker tier on a
# single laptop without duplicating the expensive origin-oblivious B2 solve.
SCALE_PROFILES: tuple[ScaleProfile, ...] = (
    ScaleProfile("s1_b16_p250_sparse_mixed_c0_uniform", 16, 250, "sparse", "mixed", 0.00, "uniform"),
    ScaleProfile("s2_b16_p250_dense_hash_c25_weighted", 16, 250, "dense", "hash", 0.25, "weighted"),
    ScaleProfile("s3_b16_p500_sparse_rewrite_c10_weighted", 16, 500, "sparse", "mixed", 0.10, "weighted", True),
    ScaleProfile("s4_b32_p500_sparse_hash_c50_weighted", 32, 500, "sparse", "hash", 0.50, "weighted"),
)


def _profile(profile_id: str) -> ScaleProfile:
    for profile in SCALE_PROFILES:
        if profile.id == profile_id:
            return profile
    raise ValueError(f"unknown scale profile: {profile_id}")


def make_scale_case(seed: int, profile_id: str) -> Scenario:
    profile = _profile(profile_id)
    # Reuse the already-frozen C5B DAG constructor with a profile-shaped value.
    # This preserves the same explicit path caps (sparse <=16, dense <=32) while
    # extending only the size axes to 250/500 publishers and 32 brokers.
    dag_profile = HeterogeneousProfile(
        profile.id,
        profile.brokers,
        profile.publishers,
        profile.density,
        profile.topic_mode,
        profile.collision_rate,
        profile.weight_mode,
        profile.rewrite,
    )
    rng = np.random.default_rng(seed * 20011 + sum(map(ord, profile.id)))
    edge_pairs, path_count = _make_random_dag(dag_profile, rng)

    broker_ids = [f"B{i}" for i in range(profile.brokers)]
    final_broker = broker_ids[-1]
    brokers = [Broker(b, "deny") for b in broker_ids]

    bridges: list[Bridge] = []
    for edge_index, (u, v) in enumerate(edge_pairs):
        rewrite_here = profile.rewrite and u == 0
        bridges.append(
            Bridge(
                id=f"br_s{seed}_{edge_index:03d}_{u}_{v}",
                src=f"B{u}",
                dst=f"B{v}",
                visible_identity=f"bridge_s{seed}_{edge_index:03d}_{u}_{v}",
                topic_filter="#",
                local_prefix=f"edge{seed}/" if rewrite_here else "",
                remote_prefix=f"core{seed}/" if rewrite_here else "",
                cost=5,
            )
        )

    n_bad = profile.publishers // 2
    n_good = profile.publishers - n_bad
    # Keep subscriber count bounded so the experiment stresses publisher/policy
    # scale and graph composition rather than merely multiplying socket-like
    # endpoints. The value still varies by seed.
    base_subscribers = max(16, min(32, profile.publishers // 12))
    jitter = int(rng.integers(-2, 3))
    n_subs = max(12, min(36, base_subscribers + jitter))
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
    good_records: list[tuple[str, str, str]] = []
    for i in range(n_good):
        sub_index = int(rng.integers(0, n_subs))
        sub = subscribers[sub_index]
        topic = _source_topic(seed, sub_index, i, "trusted", profile.rewrite)
        gid = f"g_{profile.id}_{seed}_{i:04d}"
        good_ids.append(gid)
        good_records.append((gid, sub, topic))
        clients.append(Client(gid, "B0", "publisher", "trusted"))
        acls.append(_allow(f"a_g_{i:04d}", "B0", gid, "publish", topic))
        required.append(Flow(gid, sub, topic))
        subscriptions_by_client[sub].add(
            _filter_for_topic(_final_topic(topic, seed, profile.rewrite), profile.topic_mode, i)
        )

    collision_count = int(round(profile.collision_rate * n_bad))
    if profile.collision_rate > 0 and collision_count == 0:
        collision_count = 1
    collision_count = min(collision_count, n_bad)
    collision_indices = (
        set(int(x) for x in rng.choice(n_bad, size=collision_count, replace=False))
        if collision_count
        else set()
    )

    for i in range(n_bad):
        bid = f"b_{profile.id}_{seed}_{i:04d}"
        clients.append(Client(bid, "B0", "publisher", "untrusted"))
        if i in collision_indices:
            _, sub, topic = good_records[int(rng.integers(0, len(good_records)))]
        else:
            sub_index = int(rng.integers(0, n_subs))
            sub = subscribers[sub_index]
            topic = _source_topic(seed, sub_index, i, "untrusted", profile.rewrite)
        acls.append(_allow(f"a_b_{i:04d}", "B0", bid, "publish", topic))
        forbidden.append(Flow(bid, sub, topic))
        subscriptions_by_client[sub].add(
            _filter_for_topic(_final_topic(topic, seed, profile.rewrite), profile.topic_mode, 10000 + i)
        )

        if i not in collision_indices:
            gid = good_ids[int(rng.integers(0, len(good_ids)))]
            acls.append(_allow(f"a_bg_{i:04d}", "B0", gid, "publish", topic))
            background.append({"origin": gid, "subscriber": sub, "logical_topic_class": topic})

    subscriptions: list[Subscription] = []
    sub_rule_index = 0
    for sub in subscribers:
        for flt in sorted(subscriptions_by_client[sub]):
            subscriptions.append(Subscription(sub, final_broker, flt))
            acls.append(_allow(f"a_sub_{sub_rule_index:05d}", final_broker, sub, "subscribe", flt))
            sub_rule_index += 1

    for j, bridge in enumerate(bridges):
        acls.append(_allow(f"a_br_read_{j:04d}", bridge.src, bridge.visible_identity, "subscribe", "#"))
        acls.append(_allow(f"a_br_write_{j:04d}", bridge.dst, bridge.visible_identity, "publish", "#"))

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
        "schema_version": "c5c-v1",
        "generator_version": "0.9",
        "stage": "c5c_scale_stress",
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
        "scale_only": True,
        "exact_methods": ["Proposed", "B4"],
        "path_cap": 32 if profile.density == "dense" else 16,
    }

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


def generate_c5c_cases(seeds: Iterable[int] = range(42, 52)) -> list[Scenario]:
    return [make_scale_case(int(seed), p.id) for seed in seeds for p in SCALE_PROFILES]
