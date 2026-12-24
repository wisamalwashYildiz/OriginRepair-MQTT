"""R1C4-A: fresh-message QoS/protocol-version replay; not a conformance test."""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import re
import threading
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

VARIANTS = ("exact_2broker", "rewrite_2broker", "wildcard_2broker", "multihop_3broker")
VERSIONS = ("311", "50")
QOS_LEVELS = (0, 1, 2)
PHASES = ("before", "repaired")
TIMEOUT = 3.0
HANDSHAKE = 10.0
ROOT = Path("results/R1C4_A")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def write_json(path, obj):
    path.write_bytes((json.dumps(obj, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def adapt_config(config, version, qos, bridge_count):
    """Only transform known bridge protocol and QoS lines; fail on format drift."""
    require(version in VERSIONS and qos in QOS_LEVELS, "Invalid protocol/QoS")
    config, n = re.subn(r"(?m)^bridge_protocol_version mqttv311$", "bridge_protocol_version mqttv" + version, config)
    config, m = re.subn(r"(?m)^(topic \S+ out )0(?= )", lambda match: match.group(1) + str(qos), config)
    require(n == m == bridge_count, f"Unexpected bridge config layout: {n}, {m}, expected {bridge_count}")
    return config


def plan():
    from originrepair.replay_cases import make_replay_case
    from originrepair.synthesize import solve_exact_repair, materialize_repair
    from originrepair.verify import verify_scenario
    from originrepair.mosquitto_adapter import validate_replay_subset, render_broker_config
    for index, variant in enumerate(VARIANTS):
        base = make_replay_case(f"r1c4a{index}", variant)
        initial = verify_scenario(base)
        require(len(initial.required) == len(initial.forbidden) == 1, "Unexpected scenario size")
        require(initial.required[0].delivered and initial.forbidden[0].delivered, "Invalid baseline")
        solution = solve_exact_repair(base)
        require(solution.is_sat, f"No repair for {variant}")
        fixed = materialize_repair(base, solution.selected)
        require(verify_scenario(fixed).specification_holds, f"Invalid repair for {variant}")
        for version in VERSIONS:
            for qos in QOS_LEVELS:
                for phase, scenario in zip(PHASES, (base, fixed)):
                    validate_replay_subset(scenario)
                    ports = {b.id: 21000 + i for i, b in enumerate(scenario.brokers)}
                    for b in scenario.brokers:
                        raw = render_broker_config(scenario, b.id, ports, Path("passwd"), Path("acl"), Path("log"))
                        adapt_config(raw, version, qos, sum(br.src == b.id for br in scenario.bridges))
                    yield variant, version, qos, phase, scenario, solution.to_dict()


def observe(scenario, flow, bundle, version, qos, label):
    import paho.mqtt.client as mqtt
    from originrepair.mosquitto_adapter import TEST_PASSWORD, _subscription_for_flow, _paho_reason_is_failure
    from originrepair.verify import explain_flow
    marker = ("R1C4A|" + uuid4().hex).encode("ascii")
    witness = explain_flow(scenario, flow)
    clients = scenario.client_map()
    connected, pub_connected, subscribed, published, received = [threading.Event() for _ in range(5)]
    errors, grants, acknowledgments, records, wire_log = [], [], [], [], []
    protocol = mqtt.MQTTv311 if version == "311" else mqtt.MQTTv5

    def new_client(prefix, principal):
        kwargs = {"clean_session": True} if version == "311" else {}
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=prefix + uuid4().hex[:16], protocol=protocol, **kwargs)
        c.username_pw_set(principal, TEST_PASSWORD)
        return c

    sub = new_client("r4s", flow.subscriber)
    pub = new_client("r4p", flow.origin)
    running = []
    def connector(event, name):
        def callback(client, userdata, flags, reason, properties):
            if _paho_reason_is_failure(reason):
                errors.append(f"{name} CONNACK: {reason}")
            event.set()
        return callback

    def on_subscribe(client, userdata, mid, codes, properties):
        grants.extend(int(c.value) for c in codes)
        subscribed.set()

    def on_publish(client, userdata, mid, reason, properties):
        acknowledgments.append({"mid": mid, "code": int(reason.value), "reason": str(reason)})
        published.set()

    def on_message(client, userdata, message):
        if message.payload == marker:
            records.append({"topic": message.topic, "qos": message.qos, "retain": bool(message.retain), "dup": bool(message.dup)})
            received.set()

    def start(client, principal, event):
        port = bundle["ports"][clients[principal].home_broker]
        kwargs = {"clean_start": True} if version == "50" else {}
        require(client.connect("127.0.0.1", port, keepalive=20, **kwargs) == mqtt.MQTT_ERR_SUCCESS, "CONNECT submission failed")
        client.loop_start()
        running.append(client)
        require(event.wait(HANDSHAKE) and not errors, f"CONNECT failure: {principal}, {errors}")

    def logger(role):
        def callback(client, userdata, level, message):
            wire_log.append({"role": role, "level": int(level), "message": message})
        return callback

    sub.on_log = logger("subscriber")
    pub.on_log = logger("publisher")
    sub.on_connect = connector(connected, "subscriber")
    pub.on_connect = connector(pub_connected, "publisher")
    sub.on_subscribe = on_subscribe
    sub.on_message = on_message
    pub.on_publish = on_publish
    start_time = time.monotonic()
    try:
        start(sub, flow.subscriber, connected)
        result, _ = sub.subscribe(_subscription_for_flow(scenario, flow), qos=qos)
        require(result == mqtt.MQTT_ERR_SUCCESS, "SUBSCRIBE submission failed")
        require(subscribed.wait(HANDSHAKE) and grants == [qos], f"Unexpected SUBACK: {grants}")
        start(pub, flow.origin, pub_connected)
        info = pub.publish(flow.topic, payload=marker, qos=qos, retain=False)
        require(info.rc == mqtt.MQTT_ERR_SUCCESS, f"PUBLISH submission failed: {info.rc}")
        # QoS 0: local transmission callback, not server acknowledgement.
        # QoS 1/2: endpoint exchange completion callback, not end-to-end proof.
        require(published.wait(HANDSHAKE), f"PUBLISH completion missing for {label}; do not infer denial")
        require(len(acknowledgments) == 1 and acknowledgments[0]["mid"] == info.mid, "Unexpected publish callback")
        if witness.delivered:
            require(acknowledgments[0]["code"] < 128, "Required positive publish rejected")
        received.wait(TIMEOUT)
    except Exception as exc:
        raise RuntimeError(f"{label}: {exc}; callback records={acknowledgments}; client log={wire_log}") from exc
    finally:
        for client in reversed(running):
            try:
                client.disconnect()
            finally:
                client.loop_stop()
    observed = bool(records)
    correct_delivery = all(r["topic"] == witness.final_topic and r["qos"] == qos and not r["retain"] for r in records)
    passed = observed == witness.delivered and (not observed or correct_delivery)
    return {"label": label, "origin": flow.origin, "subscriber": flow.subscriber, "topic": flow.topic,
            "marker": marker.decode("ascii"), "predicted": witness.delivered, "observed": observed,
            "expected_final_topic": witness.final_topic, "messages": records, "suback": grants,
            "publish_callback": acknowledgments, "client_protocol_log": wire_log, "passed": passed, "elapsed_ms": round((time.monotonic()-start_time)*1000, 3)}


def main():
    from originrepair.mosquitto_adapter import locate_mosquitto, prepare_bundle, _start_brokers, _stop_brokers
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    tools = locate_mosquitto()
    paho_version = importlib.metadata.version("paho-mqtt")
    require(paho_version.split(".")[0] == "2", "Paho 2.x required")
    jobs = list(plan())
    require(len(jobs) == 48, "Incomplete campaign design")
    print(f"PREFLIGHT PASS: 48 deployments, 144 probes; Mosquitto {tools.version}; Paho {paho_version}", flush=True)
    if args.preflight:
        return
    ROOT.mkdir(parents=True, exist_ok=False)
    write_json(ROOT / "plan.json", {"deployments": 48, "probes": 144, "variants": VARIANTS, "versions": VERSIONS, "qos": QOS_LEVELS, "phases": PHASES, "timeout_s": TIMEOUT, "mosquitto_version": tools.version, "paho_version": paho_version})
    rows = []
    for i, (variant, version, qos, phase, scenario, solution) in enumerate(jobs, 1):
        deployment = f"{variant}_v{version}_q{qos}_{phase}"
        directory = ROOT / "deployments" / deployment
        directory.mkdir(parents=True)
        write_json(directory / "scenario.json", scenario.canonical_dict())
        write_json(directory / "solution.json", solution)
        bundle = prepare_bundle(scenario, tools, directory)
        for broker, files in bundle["brokers"].items():
            path = Path(files["config"])
            path.write_bytes(adapt_config(path.read_text(encoding="utf-8"), version, qos, sum(b.src == broker for b in scenario.bridges)).encode("utf-8"))
        write_json(directory / "bundle.json", bundle)
        processes = _start_brokers(scenario, tools, bundle)
        row = {"deployment": deployment, "scenario_hash": scenario.stable_hash(), "variant": variant,
               "version": version, "qos": qos, "phase": phase, "probes": []}
        try:
            for label, flow in (("required_pre", scenario.required_flows[0]), ("forbidden", scenario.forbidden_flows[0]), ("required_post", scenario.required_flows[0])):
                result = observe(scenario, flow, bundle, version, qos, label)
                row["probes"].append(result)
                write_json(directory / "partial.json", row)
                require(all(p.process.poll() is None for p in processes), "Broker exited during probe")
        finally:
            _stop_brokers(processes)
        row["passed"] = all(p["passed"] for p in row["probes"]) and len(row["probes"]) == 3
        write_json(directory / "evidence.json", row)
        rows.append(row)
        write_json(ROOT / "evidence.json", rows)
        print(f"{i}/48 {deployment}: pass={row['passed']}", flush=True)
    probes = [p for row in rows for p in row["probes"]]
    summary = {"deployments": len(rows), "passed": sum(r["passed"] for r in rows), "probes": len(probes),
               "agreements": sum(p["passed"] for p in probes), "delivered": sum(p["observed"] for p in probes),
               "not_observed": sum(not p["observed"] for p in probes),
               "labels": dict(Counter(p["label"] for p in probes)), "mosquitto_version": tools.version,
               "paho_version": paho_version, "timeout_s": TIMEOUT}
    write_json(ROOT / "summary.json", summary)
    print(json.dumps(summary, indent=2), flush=True)
    require(summary["passed"] == 48 and summary["agreements"] == 144, "Campaign mismatch; preserve evidence")


if __name__ == "__main__":
    main()
