from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Any, Iterable
from uuid import uuid4

from .model import ACLRule, Flow, Scenario
from .mqtt_semantics import bridge_eligible, bridge_map, topic_matches
from .verify import explain_flow


TEST_PASSWORD = "originrepair-local-test-only"


class MosquittoReplayError(RuntimeError):
    pass


def _paho_reason_is_failure(reason_code: Any) -> bool:
    """Return whether a Paho callback reason code represents failure.

    Callback API v2 passes ``ReasonCode`` objects, including for MQTT 3.1.1.
    Those objects are not required to support ``int(reason_code)`` in Paho
    2.x. Prefer their ``is_failure`` property; retain a small compatibility
    fallback for plain numeric codes used by older/fake callback objects.
    """
    flag = getattr(reason_code, "is_failure", None)
    if flag is not None:
        return bool(flag)
    try:
        return bool(reason_code >= 128)
    except TypeError:
        value = getattr(reason_code, "value", None)
        if value is None:
            raise MosquittoReplayError(
                f"Unsupported Paho reason-code object: {reason_code!r}"
            )
        return bool(value >= 128)


@dataclass(frozen=True, slots=True)
class MosquittoTools:
    broker: Path
    passwd: Path
    version: str


@dataclass(slots=True)
class BrokerProcess:
    broker_id: str
    port: int
    config_path: Path
    log_path: Path
    process: subprocess.Popen
    log_handle: Any


@dataclass(frozen=True, slots=True)
class ReplayDecision:
    deployment_id: str
    scenario_hash: str
    phase: str
    flow_class: str
    origin: str
    subscriber: str
    logical_topic: str
    predicted_delivered: bool
    observed_delivered: bool
    agreement: bool
    infrastructure_ready: bool
    received_topic: str | None
    marker: str
    elapsed_ms: float
    note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _candidate_broker_paths(hint: str | Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    if hint:
        candidates.append(Path(hint))
    if os.environ.get("ORIGINREPAIR_MOSQUITTO"):
        candidates.append(Path(os.environ["ORIGINREPAIR_MOSQUITTO"]))
    which = shutil.which("mosquitto") or shutil.which("mosquitto.exe")
    if which:
        candidates.append(Path(which))
    if os.name == "nt":
        candidates.extend([
            Path(r"C:\Program Files\mosquitto\mosquitto.exe"),
            Path(r"C:\Program Files (x86)\mosquitto\mosquitto.exe"),
        ])
    # Preserve order while de-duplicating.
    seen: set[str] = set()
    result: list[Path] = []
    for path in candidates:
        key = str(path).lower() if os.name == "nt" else str(path)
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def locate_mosquitto(hint: str | Path | None = None) -> MosquittoTools:
    broker: Path | None = None
    for candidate in _candidate_broker_paths(hint):
        if candidate.is_file():
            broker = candidate.resolve()
            break
    if broker is None:
        raise MosquittoReplayError(
            "Eclipse Mosquitto was not found. Run INSTALL_MOSQUITTO_WINDOWS.ps1 or set "
            "ORIGINREPAIR_MOSQUITTO to mosquitto.exe."
        )

    passwd_names = ["mosquitto_passwd.exe", "mosquitto_passwd"] if os.name == "nt" else ["mosquitto_passwd", "mosquitto_passwd.exe"]
    passwd: Path | None = None
    for name in passwd_names:
        sibling = broker.parent / name
        if sibling.is_file():
            passwd = sibling.resolve()
            break
        found = shutil.which(name)
        if found:
            passwd = Path(found).resolve()
            break
    if passwd is None:
        raise MosquittoReplayError(f"mosquitto_passwd was not found next to {broker}")

    probe = subprocess.run([str(broker), "-h"], capture_output=True, text=True, check=False)
    text = (probe.stdout or "") + "\n" + (probe.stderr or "")
    match = re.search(r"mosquitto version\s+([^\s]+)", text, re.IGNORECASE)
    version = match.group(1) if match else "unknown"
    return MosquittoTools(broker=broker, passwd=passwd, version=version)


def _full_local_filter(topic_filter: str, local_prefix: str) -> str:
    return f"{local_prefix}{topic_filter}"


def _full_remote_filter(topic_filter: str, remote_prefix: str) -> str:
    return f"{remote_prefix}{topic_filter}"


def _rules_for(scenario: Scenario, broker: str, principal: str, operation: str) -> list[ACLRule]:
    return [
        r for r in scenario.acls
        if r.broker == broker and r.principal == principal and r.operation in {operation, "both"}
    ]


def validate_replay_subset(scenario: Scenario) -> None:
    """Fail closed unless the scenario maps exactly to the C4A Mosquitto subset."""
    broker_ids = {b.id for b in scenario.brokers}
    if len(broker_ids) != len(scenario.brokers):
        raise MosquittoReplayError("duplicate broker ids are not replayable")
    if any(b.default_decision != "deny" for b in scenario.brokers):
        raise MosquittoReplayError("C4A replay supports default-deny brokers only")
    if not scenario.bridges:
        raise MosquittoReplayError("C4A handcases require at least one bridge")

    for client in scenario.clients:
        if client.home_broker not in broker_ids:
            raise MosquittoReplayError(f"client {client.id} references unknown broker")
        if ":" in client.id or any(ch.isspace() for ch in client.id):
            raise MosquittoReplayError(f"client id/username {client.id!r} is not supported by password-file replay")

    for bridge in scenario.bridges:
        if bridge.src not in broker_ids or bridge.dst not in broker_ids:
            raise MosquittoReplayError(f"bridge {bridge.id} references unknown broker")
        if ":" in bridge.visible_identity or any(ch.isspace() for ch in bridge.visible_identity):
            raise MosquittoReplayError(f"bridge username {bridge.visible_identity!r} is not supported")
        local_filter = _full_local_filter(bridge.topic_filter, bridge.local_prefix)
        remote_filter = _full_remote_filter(bridge.topic_filter, bridge.remote_prefix)
        src_allows = _rules_for(scenario, bridge.src, bridge.visible_identity, "subscribe")
        dst_allows = _rules_for(scenario, bridge.dst, bridge.visible_identity, "publish")
        if not any(r.decision == "allow" and r.topic_filter == local_filter for r in src_allows):
            raise MosquittoReplayError(
                f"bridge {bridge.id} local subscription {local_filter!r} lacks an exact allow ACL in the canonical scenario"
            )
        if not any(r.decision == "allow" and r.topic_filter == remote_filter for r in dst_allows):
            raise MosquittoReplayError(
                f"bridge {bridge.id} remote publish filter {remote_filter!r} lacks an exact allow ACL in the canonical scenario"
            )

    client_map = scenario.client_map()
    for sub in scenario.subscriptions:
        client = client_map.get(sub.client)
        if client is None or client.home_broker != sub.broker:
            raise MosquittoReplayError(f"subscription {sub.client} must be on the client's home broker")
        rules = _rules_for(scenario, sub.broker, sub.client, "subscribe")
        if not any(r.decision == "allow" and r.topic_filter == sub.topic_filter for r in rules):
            raise MosquittoReplayError(
                f"subscriber {sub.client} filter {sub.topic_filter!r} lacks an exact allow ACL"
            )

    # Exact user sections cannot encode the abstract global principal.
    for rule in scenario.acls:
        if (rule.principal == "*" or not rule.principal
                or ":" in rule.principal
                or any(ch.isspace() for ch in rule.principal)):
            raise MosquittoReplayError("ACL requires an exact, supported username")

    # Topic deny affects read and write. Reject conservatively when the
    # same broker/principal has ACL operations in both directions.
    for rule in scenario.acls:
        if rule.decision != "deny" or rule.operation == "both":
            continue
        ops = {
            operation
            for r in scenario.acls
            if r.broker == rule.broker and r.principal == rule.principal
            for operation in (
                ("publish", "subscribe") if r.operation == "both"
                else (r.operation,)
            )
        }
        if len(ops) > 1:
            raise MosquittoReplayError(
                f"operation-specific deny for {rule.principal}@{rule.broker} cannot be mapped exactly to built-in Mosquitto ACL deny"
            )

    for flow in [*scenario.required_flows, *scenario.forbidden_flows]:
        if "+" in flow.topic or "#" in flow.topic:
            raise MosquittoReplayError("flow topics must be concrete MQTT topic names")


def render_acl_file(scenario: Scenario, broker_id: str) -> str:
    validate_replay_subset(scenario)
    principals = sorted({r.principal for r in scenario.acls if r.broker == broker_id})
    lines = ["# Generated by OriginRepair-MQTT C4A; do not edit."]
    for principal in principals:
        lines.append(f"user {principal}")
        rules = sorted(
            (r for r in scenario.acls if r.broker == broker_id and r.principal == principal),
            key=lambda r: (0 if r.decision == "deny" else 1, r.id),
        )
        for rule in rules:
            if rule.decision == "deny":
                lines.append(f"topic deny {rule.topic_filter}")
            elif rule.operation == "publish":
                lines.append(f"topic write {rule.topic_filter}")
            elif rule.operation == "subscribe":
                lines.append(f"topic read {rule.topic_filter}")
            elif rule.operation == "both":
                lines.append(f"topic readwrite {rule.topic_filter}")
            else:  # pragma: no cover - dataclass type limits values
                raise MosquittoReplayError(f"unsupported ACL operation {rule.operation}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _config_path(path: Path) -> str:
    return path.resolve().as_posix()


def render_broker_config(
    scenario: Scenario,
    broker_id: str,
    ports: dict[str, int],
    password_file: Path,
    acl_file: Path,
    log_file: Path,
) -> str:
    validate_replay_subset(scenario)
    if broker_id not in ports:
        raise MosquittoReplayError(f"missing port for {broker_id}")

    lines = [
        f"listener {ports[broker_id]} 127.0.0.1",
        "allow_anonymous false",
        f"password_file {_config_path(password_file)}",
        f"acl_file {_config_path(acl_file)}",
        "persistence false",
        "connection_messages true",
        f"log_dest file {_config_path(log_file)}",
        "log_type all",
    ]

    for bridge in sorted((b for b in scenario.bridges if b.src == broker_id), key=lambda b: b.id):
        local_prefix = bridge.local_prefix if bridge.local_prefix else '""'
        remote_prefix = bridge.remote_prefix if bridge.remote_prefix else '""'
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", bridge.id)
        lines.extend([
            "",
            f"connection {safe}",
            f"address 127.0.0.1:{ports[bridge.dst]}",
            "bridge_protocol_version mqttv311",
            "cleansession true",
            "local_cleansession true",
            "notifications false",
            "start_type automatic",
            "restart_timeout 1",
            "try_private false",
            f"local_clientid local_{safe}",
            f"remote_clientid remote_{safe}",
            f"local_username {bridge.visible_identity}",
            f"local_password {TEST_PASSWORD}",
            f"remote_username {bridge.visible_identity}",
            f"remote_password {TEST_PASSWORD}",
            f"topic {bridge.topic_filter} out 0 {local_prefix} {remote_prefix}",
        ])
    return "\n".join(lines) + "\n"


def _broker_users(scenario: Scenario, broker_id: str) -> list[str]:
    users = {r.principal for r in scenario.acls if r.broker == broker_id}
    return sorted(users)


def _make_password_file(tools: MosquittoTools, path: Path, users: list[str]) -> None:
    if not users:
        raise MosquittoReplayError(f"no users for password file {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    for i, user in enumerate(users):
        args = [str(tools.passwd), "-b"]
        if i == 0:
            args.append("-c")
        args.extend([str(path), user, TEST_PASSWORD])
        proc = subprocess.run(args, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise MosquittoReplayError(
                f"mosquitto_passwd failed for {user}: {(proc.stderr or proc.stdout).strip()}"
            )


def _wait_port(port: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.15)
            try:
                sock.connect(("127.0.0.1", port))
                return True
            except OSError:
                time.sleep(0.05)
    return False


def allocate_ports(scenario: Scenario) -> dict[str, int]:
    ports: dict[str, int] = {}
    sockets: list[socket.socket] = []
    try:
        for broker in sorted(scenario.brokers, key=lambda b: b.id):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
            sockets.append(sock)
            ports[broker.id] = port
    finally:
        for sock in sockets:
            sock.close()
    return ports


def prepare_bundle(
    scenario: Scenario,
    tools: MosquittoTools,
    out_dir: Path,
    ports: dict[str, int] | None = None,
) -> dict[str, Any]:
    validate_replay_subset(scenario)
    out_dir.mkdir(parents=True, exist_ok=True)
    ports = ports or allocate_ports(scenario)
    broker_files: dict[str, dict[str, str]] = {}

    for broker in sorted(scenario.brokers, key=lambda b: b.id):
        bdir = out_dir / broker.id
        bdir.mkdir(parents=True, exist_ok=True)
        passwd = bdir / "passwd.txt"
        acl = bdir / "acl.txt"
        log = bdir / "broker.log"
        conf = bdir / "mosquitto.conf"
        _make_password_file(tools, passwd, _broker_users(scenario, broker.id))
        acl.write_text(render_acl_file(scenario, broker.id), encoding="utf-8")
        conf.write_text(render_broker_config(scenario, broker.id, ports, passwd, acl, log), encoding="utf-8")
        broker_files[broker.id] = {
            "config": str(conf), "acl": str(acl), "password": str(passwd), "log": str(log)
        }

    return {"ports": ports, "brokers": broker_files, "mosquitto_version": tools.version}


def _start_brokers(scenario: Scenario, tools: MosquittoTools, bundle: dict[str, Any]) -> list[BrokerProcess]:
    processes: list[BrokerProcess] = []
    # Start downstream brokers first so bridge endpoints are listening when the
    # upstream broker creates its bridge connection.
    ordered = sorted(scenario.brokers, key=lambda b: b.id, reverse=True)
    try:
        for broker in ordered:
            info = bundle["brokers"][broker.id]
            process_log = Path(info["config"]).parent / "process_stdout_stderr.log"
            handle = process_log.open("w", encoding="utf-8")
            proc = subprocess.Popen(
                [str(tools.broker), "-c", info["config"], "-v"],
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
            bp = BrokerProcess(
                broker_id=broker.id,
                port=int(bundle["ports"][broker.id]),
                config_path=Path(info["config"]),
                log_path=Path(info["log"]),
                process=proc,
                log_handle=handle,
            )
            processes.append(bp)
            if not _wait_port(bp.port, timeout=5.0):
                raise MosquittoReplayError(f"broker {broker.id} did not become ready on port {bp.port}")
        # Give bridge CONNECT/SUBSCRIBE handshakes a short deterministic window.
        time.sleep(0.8)
        for bp in processes:
            if bp.process.poll() is not None:
                raise MosquittoReplayError(f"broker {bp.broker_id} exited early with code {bp.process.returncode}")
        return processes
    except Exception:
        _stop_brokers(processes)
        raise


def _stop_brokers(processes: Iterable[BrokerProcess]) -> None:
    items = list(processes)
    for bp in reversed(items):
        if bp.process.poll() is None:
            try:
                bp.process.terminate()
            except OSError:
                pass
    for bp in reversed(items):
        try:
            bp.process.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            try:
                bp.process.kill()
                bp.process.wait(timeout=2.0)
            except Exception:
                pass
        try:
            bp.log_handle.close()
        except Exception:
            pass


def _topology_topics_at_broker(
    scenario: Scenario,
    flow: Flow,
    *,
    max_states: int = 10_000,
) -> tuple[str, ...]:
    """Return topics that can reach the subscriber broker by bridge topology alone.

    This deliberately ignores ACL allow/deny decisions. During repaired replay a
    forbidden flow can be blocked at its publisher before the formal delivery
    witness acquires a final topic. The real subscriber still needs to subscribe
    to the topic *that would arrive* after bridge prefix mapping so absence of a
    marker is a valid observation rather than an adapter setup failure.
    """
    clients = scenario.client_map()
    publisher = clients[flow.origin]
    subscriber = clients[flow.subscriber]

    pending: list[tuple[str, str]] = [(publisher.home_broker, flow.topic)]
    visited: set[tuple[str, str]] = set()
    target_topics: set[str] = set()

    while pending:
        broker_id, topic = pending.pop(0)
        state = (broker_id, topic)
        if state in visited:
            continue
        visited.add(state)
        if len(visited) > max_states:
            raise MosquittoReplayError(
                f"topology-only topic projection exceeded {max_states} states for {flow.key()}"
            )

        if broker_id == subscriber.home_broker:
            target_topics.add(topic)

        for bridge in sorted(
            (b for b in scenario.bridges if b.src == broker_id),
            key=lambda b: b.id,
        ):
            if bridge_eligible(bridge, topic):
                pending.append((bridge.dst, bridge_map(bridge, topic)))

    return tuple(sorted(target_topics))


def _subscription_for_flow(scenario: Scenario, flow: Flow) -> str:
    client = scenario.client_map()[flow.subscriber]
    choices = [
        s.topic_filter
        for s in scenario.subscriptions
        if s.client == flow.subscriber and s.broker == client.home_broker
    ]

    witness = explain_flow(scenario, flow)
    if witness.delivered and witness.final_topic is not None:
        candidate_topics = (witness.final_topic,)
    else:
        candidate_topics = _topology_topics_at_broker(scenario, flow)

    matching = [
        topic_filter
        for topic_filter in choices
        if any(topic_matches(topic_filter, topic) for topic in candidate_topics)
    ]
    if not matching:
        detail = ", ".join(candidate_topics) if candidate_topics else "<none>"
        raise MosquittoReplayError(
            f"no matching subscription for {flow.key()}; projected subscriber topics={detail}"
        )
    return sorted(
        matching,
        key=lambda x: (x.count("#") + x.count("+"), len(x), x),
    )[0]


def _observe_one_flow(
    scenario: Scenario,
    flow: Flow,
    ports: dict[str, int],
    deployment_id: str,
    phase: str,
    flow_class: str,
    timeout_s: float,
) -> ReplayDecision:
    try:
        import paho.mqtt.client as mqtt
    except ImportError as exc:  # pragma: no cover - requirements installs it
        raise MosquittoReplayError("paho-mqtt is required for real replay") from exc

    client_map = scenario.client_map()
    subscriber = client_map[flow.subscriber]
    publisher = client_map[flow.origin]
    predicted = explain_flow(scenario, flow).delivered
    sub_filter = _subscription_for_flow(scenario, flow)
    marker = f"ORIGINREPAIR|{deployment_id}|{flow_class}|{uuid4().hex}"

    connected = threading.Event()
    subscribed = threading.Event()
    received = threading.Event()
    received_topic: list[str] = []
    sub_error: list[str] = []

    sub_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"c4a_sub_{uuid4().hex[:12]}", protocol=mqtt.MQTTv311)
    sub_client.username_pw_set(flow.subscriber, TEST_PASSWORD)

    def on_connect(client, userdata, flags, reason_code, properties):
        if _paho_reason_is_failure(reason_code):
            sub_error.append(f"subscriber connect reason={reason_code}")
        connected.set()

    def on_subscribe(client, userdata, mid, reason_codes, properties):
        codes = list(reason_codes or [])
        if any(_paho_reason_is_failure(code) for code in codes):
            sub_error.append(f"subscription rejected: {codes}")
        subscribed.set()

    def on_message(client, userdata, msg):
        try:
            payload = msg.payload.decode("utf-8", errors="replace")
        except Exception:
            payload = repr(msg.payload)
        if payload == marker:
            received_topic.append(msg.topic)
            received.set()

    sub_client.on_connect = on_connect
    sub_client.on_subscribe = on_subscribe
    sub_client.on_message = on_message
    sub_client.connect("127.0.0.1", ports[subscriber.home_broker], keepalive=20)
    sub_client.loop_start()
    try:
        if not connected.wait(3.0) or sub_error:
            raise MosquittoReplayError("; ".join(sub_error) or "subscriber did not connect")
        sub_client.subscribe(sub_filter, qos=0)
        if not subscribed.wait(3.0) or sub_error:
            raise MosquittoReplayError("; ".join(sub_error) or "subscriber did not receive SUBACK")
        time.sleep(0.15)

        pub_connected = threading.Event()
        pub_error: list[str] = []
        pub_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"c4a_pub_{uuid4().hex[:12]}", protocol=mqtt.MQTTv311)
        pub_client.username_pw_set(flow.origin, TEST_PASSWORD)

        def on_pub_connect(client, userdata, flags, reason_code, properties):
            if _paho_reason_is_failure(reason_code):
                pub_error.append(f"publisher connect reason={reason_code}")
            pub_connected.set()

        pub_client.on_connect = on_pub_connect
        pub_client.connect("127.0.0.1", ports[publisher.home_broker], keepalive=20)
        pub_client.loop_start()
        start = time.perf_counter()
        try:
            if not pub_connected.wait(3.0) or pub_error:
                raise MosquittoReplayError("; ".join(pub_error) or "publisher did not connect")
            info = pub_client.publish(flow.topic, payload=marker, qos=0, retain=False)
            # wait_for_publish can raise if broker closes immediately on denied QoS0;
            # observation at the subscriber remains the security oracle.
            try:
                info.wait_for_publish(timeout=1.0)
            except Exception:
                pass
            received.wait(timeout_s)
        finally:
            pub_client.loop_stop()
            try:
                pub_client.disconnect()
            except Exception:
                pass
        elapsed_ms = (time.perf_counter() - start) * 1000.0
    finally:
        sub_client.loop_stop()
        try:
            sub_client.disconnect()
        except Exception:
            pass

    observed = received.is_set()
    return ReplayDecision(
        deployment_id=deployment_id,
        scenario_hash=scenario.stable_hash(),
        phase=phase,
        flow_class=flow_class,
        origin=flow.origin,
        subscriber=flow.subscriber,
        logical_topic=flow.topic,
        predicted_delivered=predicted,
        observed_delivered=observed,
        agreement=(predicted == observed),
        infrastructure_ready=True,
        received_topic=received_topic[0] if received_topic else None,
        marker=marker,
        elapsed_ms=elapsed_ms,
        note="",
    )


def replay_scenario(
    scenario: Scenario,
    tools: MosquittoTools,
    out_dir: Path,
    *,
    deployment_id: str,
    phase: str,
    timeout_s: float = 1.5,
) -> tuple[list[ReplayDecision], dict[str, Any]]:
    """Replay required flows first, then forbidden flows, on fresh brokers.

    A blocked-flow decision is accepted only after all required flows for the
    same fresh deployment have traversed successfully. This prevents broker or
    bridge startup failures from being misclassified as authorization denials.
    """
    validate_replay_subset(scenario)
    bundle = prepare_bundle(scenario, tools, out_dir)
    processes = _start_brokers(scenario, tools, bundle)
    decisions: list[ReplayDecision] = []
    try:
        for flow in scenario.required_flows:
            d = _observe_one_flow(scenario, flow, bundle["ports"], deployment_id, phase, "required", timeout_s)
            decisions.append(d)
        required_ready = all(d.observed_delivered and d.predicted_delivered and d.agreement for d in decisions)
        if not required_ready:
            raise MosquittoReplayError(
                "required-flow readiness check failed; blocked-flow observations are not security evidence"
            )
        for flow in scenario.forbidden_flows:
            decisions.append(_observe_one_flow(scenario, flow, bundle["ports"], deployment_id, phase, "forbidden", timeout_s))
    finally:
        _stop_brokers(processes)
    return decisions, bundle
