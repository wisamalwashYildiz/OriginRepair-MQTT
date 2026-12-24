from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Iterable

from .model import ACLRule, Bridge, Flow, PathStep, Scenario


class SemanticError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class AuthDecision:
    allowed: bool
    rule_id: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class MessageState:
    origin: str
    broker: str
    visible_principal: str
    topic: str
    path: tuple[PathStep, ...]

    def key(self) -> tuple[str, str, str, str]:
        return (self.origin, self.broker, self.visible_principal, self.topic)


def validate_topic_name(topic: str) -> None:
    if not isinstance(topic, str) or topic == "":
        raise SemanticError("MQTT topic name must be a non-empty string")
    if "\x00" in topic:
        raise SemanticError("MQTT topic name must not contain U+0000")
    if "+" in topic or "#" in topic:
        raise SemanticError("MQTT topic names must not contain wildcard characters")


def validate_topic_filter(topic_filter: str) -> None:
    if not isinstance(topic_filter, str) or topic_filter == "":
        raise SemanticError("MQTT topic filter must be a non-empty string")
    if "\x00" in topic_filter:
        raise SemanticError("MQTT topic filter must not contain U+0000")

    levels = topic_filter.split("/")
    for i, level in enumerate(levels):
        if "#" in level:
            if level != "#" or i != len(levels) - 1:
                raise SemanticError("'#' must occupy an entire final topic-filter level")
        if "+" in level and level != "+":
            raise SemanticError("'+' must occupy an entire topic-filter level")


def topic_matches(topic_filter: str, topic: str) -> bool:
    """MQTT wildcard matching for the frozen V1 subset.

    Includes the MQTT rule that a root wildcard filter ('#' or '+/...') does
    not match a topic beginning with '$' unless the filter itself begins '$'.
    Empty hierarchy levels are preserved by str.split('/').
    """
    validate_topic_filter(topic_filter)
    validate_topic_name(topic)

    if topic.startswith("$") and not topic_filter.startswith("$"):
        return False

    fl = topic_filter.split("/")
    tl = topic.split("/")

    ti = 0
    for fi, flevel in enumerate(fl):
        if flevel == "#":
            return True
        if ti >= len(tl):
            return False
        if flevel != "+" and flevel != tl[ti]:
            return False
        ti += 1

    return ti == len(tl)


def _principal_matches(rule_principal: str, principal: str) -> bool:
    # V1 generated Mosquitto-compatible subset: exact username or '*' global.
    return rule_principal == "*" or rule_principal == principal


def _operation_matches(rule_operation: str, operation: str) -> bool:
    return rule_operation == "both" or rule_operation == operation


def authorize(
    scenario: Scenario,
    broker_id: str,
    principal: str,
    operation: str,
    topic: str,
) -> AuthDecision:
    """Return a normalized Mosquitto-like ACL decision.

    Within the frozen subset, matching DENY rules dominate matching ALLOW rules.
    This mirrors Mosquitto's documented ACL behavior that deny topics are handled
    before grant topics. If nothing matches, Broker.default_decision is used.
    """
    if operation not in {"publish", "subscribe"}:
        raise SemanticError(f"Unsupported operation: {operation}")
    validate_topic_name(topic)

    broker = scenario.broker_map().get(broker_id)
    if broker is None:
        raise SemanticError(f"Unknown broker: {broker_id}")

    matching: list[ACLRule] = []
    for rule in scenario.acls:
        if rule.broker != broker_id:
            continue
        if not _principal_matches(rule.principal, principal):
            continue
        if not _operation_matches(rule.operation, operation):
            continue
        if topic_matches(rule.topic_filter, topic):
            matching.append(rule)

    denies = sorted((r for r in matching if r.decision == "deny"), key=lambda r: r.id)
    if denies:
        return AuthDecision(False, denies[0].id, "matching deny rule")

    allows = sorted((r for r in matching if r.decision == "allow"), key=lambda r: r.id)
    if allows:
        return AuthDecision(True, allows[0].id, "matching allow rule")

    return AuthDecision(
        broker.default_decision == "allow",
        None,
        f"broker default={broker.default_decision}",
    )


def _full_local_filter(bridge: Bridge) -> str:
    return f"{bridge.local_prefix}{bridge.topic_filter}"


def bridge_eligible(bridge: Bridge, topic: str) -> bool:
    return topic_matches(_full_local_filter(bridge), topic)


def bridge_map(bridge: Bridge, topic: str) -> str:
    """Apply Mosquitto-style outgoing local-prefix -> remote-prefix mapping."""
    if not bridge_eligible(bridge, topic):
        raise SemanticError(
            f"Topic {topic!r} does not match bridge {bridge.id!r} filter {_full_local_filter(bridge)!r}"
        )

    # A terminal multi-level wildcard may match the parent without
    # its trailing separator. Mosquitto removes only a literal prefix.
    if topic.startswith(bridge.local_prefix):
        base = topic[len(bridge.local_prefix) :]
    else:
        base = topic

    mapped = f"{bridge.remote_prefix}{base}"
    validate_topic_name(mapped)
    return mapped


def _sorted_bridges(scenario: Scenario, broker_id: str) -> Iterable[Bridge]:
    return sorted((b for b in scenario.bridges if b.src == broker_id), key=lambda b: b.id)


def propagate(
    scenario: Scenario,
    origin: str,
    topic: str,
    *,
    max_states: int = 100_000,
) -> tuple[dict[tuple[str, str, str, str], MessageState], list[PathStep]]:
    """Deterministic worklist/fixpoint propagation.

    State retains immutable ``origin`` while ``visible_principal`` changes to the
    bridge identity after broker-to-broker forwarding.
    """
    validate_topic_name(topic)
    clients = scenario.client_map()
    if origin not in clients:
        raise SemanticError(f"Unknown origin client: {origin}")
    origin_client = clients[origin]
    if origin_client.role not in {"publisher", "both"}:
        raise SemanticError(f"Client {origin!r} is not a publisher")

    start_auth = authorize(scenario, origin_client.home_broker, origin, "publish", topic)
    start_step = PathStep(
        kind="publish",
        broker=origin_client.home_broker,
        visible_principal=origin,
        topic=topic,
        decision="allow" if start_auth.allowed else "deny",
        rule_id=start_auth.rule_id,
        detail=start_auth.reason,
    )
    if not start_auth.allowed:
        return {}, [start_step]

    start = MessageState(
        origin=origin,
        broker=origin_client.home_broker,
        visible_principal=origin,
        topic=topic,
        path=(start_step,),
    )

    queue: deque[MessageState] = deque([start])
    states: dict[tuple[str, str, str, str], MessageState] = {start.key(): start}
    blocked_steps: list[PathStep] = []

    while queue:
        state = queue.popleft()
        for bridge in _sorted_bridges(scenario, state.broker):
            if not bridge_eligible(bridge, state.topic):
                continue

            # The bridge behaves as a local subscriber to outgoing topics.
            read_auth = authorize(
                scenario, state.broker, bridge.visible_identity, "subscribe", state.topic
            )
            read_step = PathStep(
                kind="bridge_read",
                broker=state.broker,
                visible_principal=bridge.visible_identity,
                topic=state.topic,
                decision="allow" if read_auth.allowed else "deny",
                rule_id=read_auth.rule_id,
                bridge_id=bridge.id,
                detail=read_auth.reason,
            )
            if not read_auth.allowed:
                blocked_steps.append(read_step)
                continue

            mapped = bridge_map(bridge, state.topic)
            write_auth = authorize(
                scenario, bridge.dst, bridge.visible_identity, "publish", mapped
            )
            write_step = PathStep(
                kind="bridge_publish",
                broker=bridge.dst,
                visible_principal=bridge.visible_identity,
                topic=mapped,
                decision="allow" if write_auth.allowed else "deny",
                rule_id=write_auth.rule_id,
                bridge_id=bridge.id,
                detail=write_auth.reason,
            )
            if not write_auth.allowed:
                blocked_steps.append(write_step)
                continue

            next_state = MessageState(
                origin=state.origin,
                broker=bridge.dst,
                visible_principal=bridge.visible_identity,
                topic=mapped,
                path=state.path + (read_step, write_step),
            )
            key = next_state.key()
            if key not in states:
                states[key] = next_state
                queue.append(next_state)
                if len(states) > max_states:
                    raise SemanticError(
                        f"State-space safety limit exceeded ({max_states}); check rewrite cycles"
                    )

    return states, blocked_steps


def delivery_path(scenario: Scenario, flow: Flow) -> tuple[PathStep, ...] | None:
    clients = scenario.client_map()
    if flow.subscriber not in clients:
        raise SemanticError(f"Unknown subscriber client: {flow.subscriber}")
    sub_client = clients[flow.subscriber]
    if sub_client.role not in {"subscriber", "both"}:
        raise SemanticError(f"Client {flow.subscriber!r} is not a subscriber")

    states, _ = propagate(scenario, flow.origin, flow.topic)
    candidates: list[tuple[tuple, tuple[PathStep, ...]]] = []

    for sub in scenario.subscriptions:
        if sub.client != flow.subscriber:
            continue
        if sub.broker != sub_client.home_broker:
            continue
        for state in states.values():
            if state.broker != sub.broker:
                continue
            if not topic_matches(sub.topic_filter, state.topic):
                continue
            auth = authorize(scenario, sub.broker, sub.client, "subscribe", state.topic)
            step = PathStep(
                kind="deliver",
                broker=sub.broker,
                visible_principal=sub.client,
                topic=state.topic,
                decision="allow" if auth.allowed else "deny",
                rule_id=auth.rule_id,
                detail=auth.reason,
            )
            if not auth.allowed:
                continue
            path = state.path + (step,)
            # Canonical witness: shortest path, then stable lexical trace.
            lexical = tuple(
                (x.kind, x.broker, x.visible_principal, x.topic, x.rule_id or "", x.bridge_id or "")
                for x in path
            )
            candidates.append(((len(path), lexical), path))

    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1]


def enumerate_delivery_paths(
    scenario: Scenario,
    flow: Flow,
    *,
    max_paths: int = 10_000,
    max_states_per_path: int = 64,
) -> list[tuple[PathStep, ...]]:
    """Enumerate simple authorization-state delivery paths for exact repair synthesis.

    Unlike ``propagate()``, this routine intentionally keeps alternate paths that
    merge into the same state. Repeated states on one path are suppressed: if a
    delivery is reachable through a cyclic walk, removing the repeated state
    yields a simple reachability path under the frozen static semantics.
    """
    clients = scenario.client_map()
    if flow.origin not in clients:
        raise SemanticError(f"Unknown origin client: {flow.origin}")
    if flow.subscriber not in clients:
        raise SemanticError(f"Unknown subscriber client: {flow.subscriber}")

    origin_client = clients[flow.origin]
    sub_client = clients[flow.subscriber]
    if origin_client.role not in {"publisher", "both"}:
        raise SemanticError(f"Client {flow.origin!r} is not a publisher")
    if sub_client.role not in {"subscriber", "both"}:
        raise SemanticError(f"Client {flow.subscriber!r} is not a subscriber")

    validate_topic_name(flow.topic)
    start_auth = authorize(
        scenario, origin_client.home_broker, flow.origin, "publish", flow.topic
    )
    start_step = PathStep(
        kind="publish",
        broker=origin_client.home_broker,
        visible_principal=flow.origin,
        topic=flow.topic,
        decision="allow" if start_auth.allowed else "deny",
        rule_id=start_auth.rule_id,
        detail=start_auth.reason,
    )
    if not start_auth.allowed:
        return []

    start = MessageState(
        origin=flow.origin,
        broker=origin_client.home_broker,
        visible_principal=flow.origin,
        topic=flow.topic,
        path=(start_step,),
    )

    # LIFO stack with reversed bridge insertion gives deterministic lexical order.
    stack: list[tuple[MessageState, frozenset[tuple[str, str, str, str]]]] = [
        (start, frozenset({start.key()}))
    ]
    found: list[tuple[PathStep, ...]] = []

    while stack:
        state, visited = stack.pop()

        for sub in sorted(
            (
                s
                for s in scenario.subscriptions
                if s.client == flow.subscriber
                and s.broker == sub_client.home_broker
                and s.broker == state.broker
            ),
            key=lambda s: (s.broker, s.client, s.topic_filter),
        ):
            if not topic_matches(sub.topic_filter, state.topic):
                continue
            auth = authorize(scenario, sub.broker, sub.client, "subscribe", state.topic)
            if not auth.allowed:
                continue
            deliver = PathStep(
                kind="deliver",
                broker=sub.broker,
                visible_principal=sub.client,
                topic=state.topic,
                decision="allow",
                rule_id=auth.rule_id,
                detail=auth.reason,
            )
            found.append(state.path + (deliver,))
            if len(found) > max_paths:
                raise SemanticError(
                    f"Delivery path limit exceeded ({max_paths}); use bounded-reachability encoding"
                )

        if len(visited) >= max_states_per_path:
            raise SemanticError(
                f"Per-path state limit exceeded ({max_states_per_path}); use bounded-reachability encoding"
            )

        bridges = list(_sorted_bridges(scenario, state.broker))
        for bridge in reversed(bridges):
            if not bridge_eligible(bridge, state.topic):
                continue

            read_auth = authorize(
                scenario, state.broker, bridge.visible_identity, "subscribe", state.topic
            )
            if not read_auth.allowed:
                continue
            read_step = PathStep(
                kind="bridge_read",
                broker=state.broker,
                visible_principal=bridge.visible_identity,
                topic=state.topic,
                decision="allow",
                rule_id=read_auth.rule_id,
                bridge_id=bridge.id,
                detail=read_auth.reason,
            )

            mapped = bridge_map(bridge, state.topic)
            write_auth = authorize(
                scenario, bridge.dst, bridge.visible_identity, "publish", mapped
            )
            if not write_auth.allowed:
                continue
            write_step = PathStep(
                kind="bridge_publish",
                broker=bridge.dst,
                visible_principal=bridge.visible_identity,
                topic=mapped,
                decision="allow",
                rule_id=write_auth.rule_id,
                bridge_id=bridge.id,
                detail=write_auth.reason,
            )

            nxt = MessageState(
                origin=state.origin,
                broker=bridge.dst,
                visible_principal=bridge.visible_identity,
                topic=mapped,
                path=state.path + (read_step, write_step),
            )
            key = nxt.key()
            if key in visited:
                continue
            stack.append((nxt, visited | {key}))

    # Multiple overlapping subscriptions can generate the same authorization
    # trace. Deduplicate by the exact path-step tuple and sort canonically.
    unique = {path: None for path in found}
    paths = list(unique)
    paths.sort(
        key=lambda path: (
            len(path),
            tuple(
                (
                    x.kind,
                    x.broker,
                    x.visible_principal,
                    x.topic,
                    x.rule_id or "",
                    x.bridge_id or "",
                )
                for x in path
            ),
        )
    )
    return paths
