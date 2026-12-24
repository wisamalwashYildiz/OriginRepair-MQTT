"""Bounded QoS retry replay. Run from project root; loopback only."""
from __future__ import annotations
import argparse
import json
import socket
import struct
import threading
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from originrepair.qos_lifecycle import MODES, lifecycle, validate_trace
from experiments.run_r1c4_a import (
    plan, adapt_config, observe, require, write_json, TIMEOUT, HANDSHAKE
)

ROOT = Path("results/R1C4_B")


def varint(n):
    require(0 <= n <= 268435455, "invalid remaining length")
    out = bytearray()
    while True:
        n, digit = divmod(n, 128)
        out.append(digit | (128 if n else 0))
        if not n:
            return bytes(out)


def field(value):
    data = value.encode("utf-8") if isinstance(value, str) else value
    return struct.pack("!H", len(data)) + data


def packet(header, body):
    return bytes([header]) + varint(len(body)) + body


def connect_packet(version, client_id, username, password, first):
    # v3.1.1 persistent session from first connection; v5 clean start then resume.
    flags = 0xC0 | (2 if version == "50" and first else 0)
    body = field("MQTT") + bytes([5 if version == "50" else 4, flags]) + b"\x00\x14"
    if version == "50":
        # Session Expiry Interval = 120 seconds.
        body += b"\x05\x11" + struct.pack("!I", 120)
    body += field(client_id) + field(username) + field(password)
    return packet(0x10, body)


def publish_packet(version, topic, payload, qos, mid, dup=False):
    body = field(topic) + struct.pack("!H", mid)
    if version == "50":
        body += b"\x00"
    return packet(0x30 | (qos << 1) | (8 if dup else 0), body + payload)


def recv_exact(sock, n):
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        require(bool(chunk), "socket closed before acknowledgement")
        data.extend(chunk)
    return bytes(data)


def read_packet(sock):
    header = recv_exact(sock, 1)[0]
    size, factor = 0, 1
    for _ in range(4):
        byte = recv_exact(sock, 1)[0]
        size += (byte & 127) * factor
        if not byte & 128:
            require(size <= 65536, "unexpectedly large response")
            return header, recv_exact(sock, size)
        factor *= 128
    raise RuntimeError("malformed remaining length")


def raw_exchange(port, version, username, password, topic, payload, mode, trace):
    client_id = "r4b" + uuid4().hex[:16]
    mid = 37
    qos = 1 if mode == "q1_ack_loss" else 2
    sock = None

    def tx(header_name, wire):
        sock.sendall(wire)
        # Do not persist CONNECT credentials.
        trace.append({"event": header_name, "wire_hex": wire.hex() if header_name != "CONNECT" else None})

    def rx(header, name, has_mid=True):
        h, body = read_packet(sock)
        trace.append({"event": name, "header": h, "body_hex": body.hex()})
        require(h == header, f"expected {name}, header={h:#x}")
        if not has_mid:
            require(len(body) >= 2 and body[1] == 0, "connection not accepted")
            return body[0] & 1
        require(len(body) >= 2 and struct.unpack("!H", body[:2])[0] == mid, "wrong packet identifier")
        return body[2] if version == "50" and len(body) > 2 else 0

    def start(first):
        nonlocal sock
        sock = socket.create_connection(("127.0.0.1", port), timeout=HANDSHAKE)
        sock.settimeout(HANDSHAKE)
        tx("CONNECT", connect_packet(version, client_id, username, password, first))
        session = rx(0x20, "CONNACK", False)
        require(session == (0 if first else 1), f"unexpected Session Present: {session}")
        trace.append({"event": "SESSION_PRESENT", "value": session})

    def resume(discard):
        nonlocal sock
        trace.append({"event": discard})
        sock.close()
        sock = None
        # Let the old transport close; same client ID, same authenticated principal.
        time.sleep(0.15)
        start(False)

    def send_publish(dup=False):
        tx("DUP_PUBLISH" if dup else "PUBLISH",
           publish_packet(version, topic, payload, qos, mid, dup))
        return rx(0x40 if qos == 1 else 0x50, "PUBACK" if qos == 1 else "PUBREC")

    def release(repeat=False):
        tx("REPEAT_PUBREL" if repeat else "PUBREL", packet(0x62, struct.pack("!H", mid)))
        return rx(0x70, "PUBCOMP")

    negative_rec = False
    try:
        start(True)
        code = send_publish()
        if qos == 1:
            resume("DISCARD_PUBACK")
            last = send_publish(True)
        elif mode == "q2_rec_loss":
            resume("DISCARD_PUBREC")
            code = send_publish(True)
            negative_rec = code >= 128
            last = code if negative_rec else release()
        else:
            negative_rec = code >= 128
            if negative_rec:
                last = code
            else:
                release()
                resume("DISCARD_PUBCOMP")
                last = release(True)
        trace.append({"event": "TERMINAL", "reason": last, "negative_pubrec": negative_rec})
        tx("DISCONNECT", b"\xe0\x00")
    finally:
        if sock is not None:
            sock.close()
    return negative_rec


def interrupted_probe(scenario, flow, bundle, version, mode, label, directory):
    import paho.mqtt.client as mqtt
    from originrepair.mosquitto_adapter import TEST_PASSWORD, _subscription_for_flow, _paho_reason_is_failure
    from originrepair.verify import explain_flow
    qos = 1 if mode == "q1_ack_loss" else 2
    marker = ("R1C4B|" + uuid4().hex).encode()
    witness = explain_flow(scenario, flow)
    clients = scenario.client_map()
    ready, subscribed = threading.Event(), threading.Event()
    errors, grants, messages, trace = [], [], [], []
    protocol = mqtt.MQTTv311 if version == "311" else mqtt.MQTTv5
    kwargs = {"clean_session": True} if version == "311" else {}
    sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="r4bs"+uuid4().hex[:14], protocol=protocol, **kwargs)
    sub.username_pw_set(flow.subscriber, TEST_PASSWORD)

    def on_connect(client, userdata, flags, reason, props):
        if _paho_reason_is_failure(reason):
            errors.append(str(reason))
        ready.set()

    def on_subscribe(client, userdata, mid, codes, props):
        grants.extend(int(c.value) for c in codes)
        subscribed.set()

    def on_message(client, userdata, msg):
        if msg.payload == marker:
            messages.append({"qos": msg.qos, "topic": msg.topic, "retain": bool(msg.retain), "dup": bool(msg.dup), "at": time.monotonic()})

    sub.on_connect, sub.on_subscribe, sub.on_message = on_connect, on_subscribe, on_message
    options = {"clean_start": True} if version == "50" else {}
    sub.connect("127.0.0.1", bundle["ports"][clients[flow.subscriber].home_broker], 20, **options)
    sub.loop_start()
    start_time = time.monotonic()
    try:
        require(ready.wait(HANDSHAKE) and not errors, "subscriber connect failed")
        rc, _ = sub.subscribe(_subscription_for_flow(scenario, flow), qos=qos)
        require(rc == mqtt.MQTT_ERR_SUCCESS and subscribed.wait(HANDSHAKE) and grants == [qos], "SUBACK failed")
        negative = raw_exchange(bundle["ports"][clients[flow.origin].home_broker], version, flow.origin, TEST_PASSWORD, flow.topic, marker, mode, trace)
        time.sleep(TIMEOUT)
    finally:
        sub.disconnect()
        sub.loop_stop()
        write_json(directory / (label + "_trace.json"), trace)
    oracle = lifecycle(mode, witness.delivered, negative)
    # Acknowledgement reason code is separate from the delivery oracle.
    complete = sum(x["event"] == "SESSION_PRESENT" and x["value"] == 1 for x in trace)
    matches = all(m["qos"] == qos and m["topic"] == witness.final_topic and not m["retain"] for m in messages)
    passed = (oracle.delivery_min <= len(messages) <= oracle.delivery_max and matches
              and complete == oracle.reconnects and validate_trace(mode, trace, negative))
    for msg in messages:
        msg["elapsed_ms"] = round((msg.pop("at")-start_time)*1000, 3)
    return {"label": label, "origin": flow.origin, "subscriber": flow.subscriber,
            "marker": marker.decode(), "predicted": witness.delivered, "observed": bool(messages),
            "messages": messages, "suback": grants, "trace": trace, "oracle": asdict(oracle), "passed": passed}


def jobs():
    for variant, version, qos, phase, scenario, solution in plan():
        if qos:
            for mode in MODES:
                if (qos == 1) == (mode == "q1_ack_loss"):
                    yield variant, version, qos, phase, scenario, solution, mode


def main():
    from originrepair.mosquitto_adapter import locate_mosquitto, prepare_bundle, _start_brokers, _stop_brokers
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    tools = locate_mosquitto()
    matrix = list(jobs())
    require(len(matrix) == 48, "wrong design size")
    print(f"PREFLIGHT PASS: 48 deployments, 96 interrupted probes, 48 fresh controls; Mosquitto {tools.version}", flush=True)
    if args.preflight:
        return
    ROOT.mkdir(parents=True, exist_ok=False)
    write_json(ROOT / "plan.json", {"deployments": 48, "modes": MODES, "interrupted_probes": 96, "fresh_controls": 48, "timeout_s": TIMEOUT, "mosquitto_version": tools.version})
    rows = []
    for i, (variant, version, qos, phase, scenario, solution, mode) in enumerate(matrix, 1):
        deployment = f"{variant}_v{version}_{mode}_{phase}"
        directory = ROOT / "deployments" / deployment
        directory.mkdir(parents=True)
        write_json(directory / "scenario.json", scenario.canonical_dict())
        write_json(directory / "solution.json", solution)
        bundle = prepare_bundle(scenario, tools, directory)
        for broker, files in bundle["brokers"].items():
            path = Path(files["config"])
            path.write_bytes(adapt_config(path.read_text(encoding="utf-8"), version, qos, sum(b.src == broker for b in scenario.bridges)).encode())
        write_json(directory / "bundle.json", bundle)
        processes = _start_brokers(scenario, tools, bundle)
        row = {"deployment": deployment, "variant": variant, "version": version, "qos": qos, "phase": phase, "mode": mode, "scenario_hash": scenario.stable_hash(), "probes": []}
        try:
            for label, flow in (("required_retry", scenario.required_flows[0]), ("forbidden_retry", scenario.forbidden_flows[0])):
                row["probes"].append(interrupted_probe(scenario, flow, bundle, version, mode, label, directory))
                write_json(directory / "partial.json", row)
                require(all(p.process.poll() is None for p in processes), "broker exited")
            row["probes"].append(observe(scenario, scenario.required_flows[0], bundle, version, qos, "required_fresh"))
            require(all(p.process.poll() is None for p in processes), "broker exited")
        finally:
            _stop_brokers(processes)
        row["passed"] = all(p["passed"] for p in row["probes"])
        rows.append(row)
        write_json(directory / "evidence.json", row)
        write_json(ROOT / "evidence.json", rows)
        print(f"{i}/48 {deployment}: pass={row['passed']}", flush=True)
    probes = [p for row in rows for p in row["probes"]]
    retry = [p for p in probes if "oracle" in p]
    summary = {"deployments": len(rows), "passed": sum(r["passed"] for r in rows), "probes": len(probes), "agreements": sum(p["passed"] for p in probes), "observed": sum(p["observed"] for p in probes), "not_observed": sum(not p["observed"] for p in probes), "interrupted_probes": len(retry), "resumed_sessions": sum(p["oracle"]["reconnects"] for p in retry), "negative_pubrec": sum(p["oracle"]["terminal_rejection"] for p in retry), "by_label": dict(Counter(p["label"] for p in probes)), "mosquitto_version": tools.version}
    write_json(ROOT / "summary.json", summary)
    print(json.dumps(summary, indent=2), flush=True)
    require(summary["passed"] == 48 and summary["agreements"] == 144, "mismatch: preserve evidence")


if __name__ == "__main__":
    main()
