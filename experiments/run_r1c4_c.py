"""Retained-state replay across a source-only ACL repair/restart.
Downstream processes remain running. No disk persistence or live ACL reload.
"""
from __future__ import annotations
import argparse
import copy
import json
import shutil
import threading
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from originrepair.retained_lifecycle import RetainedState
from experiments.run_r1c4_a import (
    VARIANTS, VERSIONS, adapt_config, observe, require, write_json, TIMEOUT, HANDSHAKE
)

ROOT = Path("results/R1C4_C")


def retained_config(config, version, bridge_count, check):
    config = adapt_config(config, version, 1, bridge_count)
    require(config.count("try_private false\n") == bridge_count, "bridge config drift")
    require(config.count("persistence false\n") == 1, "persistence config drift")
    return config.replace("try_private false\n", "try_private true\nbridge_outgoing_retain true\n").replace(
        "persistence false\n", f"persistence false\ncheck_retain_source {'true' if check else 'false'}\n")


def route(witness):
    return tuple((x.broker, x.topic) for x in witness.path if x.kind in ("publish", "bridge_publish"))


def jobs():
    from originrepair.replay_cases import make_replay_case
    from originrepair.synthesize import solve_exact_repair, materialize_repair
    from originrepair.verify import verify_scenario
    from originrepair.mqtt_semantics import authorize
    from originrepair.mosquitto_adapter import render_acl_file
    for index, variant in enumerate(VARIANTS):
        base = make_replay_case(f"r1c4c{index}", variant)
        result = solve_exact_repair(base)
        require(result.is_sat, "repair unavailable")
        fixed = materialize_repair(base, result.selected)
        before, after = verify_scenario(base), verify_scenario(fixed)
        require(before.required[0].delivered and before.forbidden[0].delivered and after.specification_holds, "invalid static witnesses")
        good, bad = base.required_flows[0], base.forbidden_flows[0]
        source = base.client_map()[good.origin].home_broker
        require(source == base.client_map()[bad.origin].home_broker and good.topic == bad.topic, "shared source/topic required")
        require(route(before.required[0]) == route(before.forbidden[0]) == route(after.required[0]), "route drift")
        require(not authorize(fixed, source, bad.origin, "publish", bad.topic).allowed, "repair must deny at ingress")
        require(all(render_acl_file(base,b.id)==render_acl_file(fixed,b.id) for b in base.brokers if b.id!=source), "downstream ACL changed")
        for version in VERSIONS:
            for check in (True, False):
                yield variant, version, check, base, fixed, result.to_dict(), source, route(before.required[0])


def connection(client, scenario, principal, bundle, version, ready, errors):
    import paho.mqtt.client as mqtt
    from originrepair.mosquitto_adapter import TEST_PASSWORD, _paho_reason_is_failure
    def on_connect(c, userdata, flags, reason, props):
        if _paho_reason_is_failure(reason):
            errors.append(str(reason))
        ready.set()
    client.on_connect = on_connect
    client.username_pw_set(principal, TEST_PASSWORD)
    options = {"clean_start": True} if version == "50" else {}
    port = bundle["ports"][scenario.client_map()[principal].home_broker]
    require(client.connect("127.0.0.1", port, 20, **options)==mqtt.MQTT_ERR_SUCCESS, "CONNECT submission failed")
    client.loop_start()
    try:
        require(ready.wait(HANDSHAKE) and not errors, "CONNECT failed: "+str(errors))
    except BaseException:
        client.disconnect()
        client.loop_stop()
        raise


def client_for(version, prefix):
    import paho.mqtt.client as mqtt
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=prefix+uuid4().hex[:16],
                       protocol=mqtt.MQTTv5 if version=="50" else mqtt.MQTTv311,
                       **({"clean_session":True} if version=="311" else {}))


def publish_retained(scenario, flow, bundle, version, payload, authorized):
    import paho.mqtt.client as mqtt
    c = client_for(version,"r4cp")
    ready, done = threading.Event(), threading.Event()
    errors, acks = [], []
    def on_publish(client, userdata, mid, reason, props):
        acks.append({"mid":mid,"reason":int(reason.value)})
        done.set()
    c.on_publish = on_publish
    connection(c,scenario,flow.origin,bundle,version,ready,errors)
    try:
        info = c.publish(flow.topic, payload=payload, qos=1, retain=True)
        require(info.rc == mqtt.MQTT_ERR_SUCCESS and done.wait(HANDSHAKE), "PUBLISH completion failed")
        require(len(acks)==1 and acks[0]["mid"]==info.mid,"wrong publish callback")
        if authorized:
            require(acks[0]["reason"]<128,"authorized retained operation rejected")
    finally:
        c.disconnect()
        c.loop_stop()
    # Settle the stable local bridges before a fresh subscription.
    time.sleep(0.8)
    return {"origin":flow.origin,"topic":flow.topic,"payload":payload,"qos":1,"retain":True,"ack":acks[0]}


def read_retained(scenario, flow, bundle, version, final_topic, expected, label, state):
    import paho.mqtt.client as mqtt
    from originrepair.mosquitto_adapter import _subscription_for_flow
    c = client_for(version,"r4cs")
    ready, subscribed = threading.Event(), threading.Event()
    errors, grants, messages = [], [], []
    def on_subscribe(client, userdata, mid, codes, props):
        grants.extend(int(code.value) for code in codes)
        subscribed.set()
    def on_message(client, userdata, msg):
        messages.append({"topic":msg.topic,"payload":msg.payload.decode("utf-8",errors="replace"),"qos":msg.qos,"retain":bool(msg.retain),"dup":bool(msg.dup)})
    c.on_subscribe, c.on_message = on_subscribe,on_message
    connection(c,scenario,flow.subscriber,bundle,version,ready,errors)
    try:
        rc,_ = c.subscribe(_subscription_for_flow(scenario,flow), qos=1)
        require(rc==mqtt.MQTT_ERR_SUCCESS and subscribed.wait(HANDSHAKE) and grants==[1],"SUBACK failed")
        time.sleep(TIMEOUT)
    finally:
        c.disconnect()
        c.loop_stop()
    wanted = [] if expected is None else [expected.marker]
    actual = [m["payload"] for m in messages]
    passed = actual == wanted and all(m["topic"]==final_topic and m["qos"]==1 and m["retain"] for m in messages)
    return {"label":label,"kind":"retained","expected_origin":None if expected is None else expected.origin,
            "expected_payload":None if expected is None else expected.marker,"messages":messages,
            "suback":grants,"state":state.snapshot(),"passed":passed}


def run_case(variant,version,check,base,fixed,solution,source,path,tools,directory):
    from originrepair.mosquitto_adapter import prepare_bundle, _start_brokers,_stop_brokers,render_broker_config,render_acl_file
    good,bad = base.required_flows[0],base.forbidden_flows[0]
    target,final_topic = path[-1]
    directory.mkdir(parents=True)
    write_json(directory/"before.json",base.canonical_dict())
    write_json(directory/"repaired.json",fixed.canonical_dict())
    write_json(directory/"solution.json",solution)
    bundle0 = prepare_bundle(base,tools,directory/"initial")
    for b,files in bundle0["brokers"].items():
        config = Path(files["config"])
        config.write_bytes(retained_config(config.read_text(encoding="utf-8"),version,sum(x.src==b for x in base.bridges),check).encode())
    write_json(directory/"initial_bundle.json",bundle0)
    processes = _start_brokers(base,tools,bundle0)
    state = RetainedState()
    row = {"variant":variant,"version":version,"check_retain_source":check,"source":source,
           "before_hash":base.stable_hash(),"repaired_hash":fixed.stable_hash(),"route":path,"probes":[],"writes":[]}
    active = list(processes)
    original_downstream = {p.broker_id:p.process.pid for p in active if p.broker_id!=source}
    def record(p):
        row["probes"].append(p)
        write_json(directory/"partial.json",row)
        require(all(p.process.poll() is None for p in active),"broker exited")
        return p
    def write(scenario,flow,bundle,payload,authorized):
        row["writes"].append(publish_retained(scenario,flow,bundle,version,payload,authorized))
        state.apply(path,flow.origin,payload or None,authorized)
        write_json(directory/"partial.json",row)
    def late(scenario,bundle,label):
        return record(read_retained(scenario,good,bundle,version,final_topic,state.get(target,final_topic),label,state))
    try:
        stale = "R1C4C_BAD|"+uuid4().hex
        restored = "R1C4C_GOOD|"+uuid4().hex
        overwrite = "R1C4C_DENIED|"+uuid4().hex
        write(base,bad,bundle0,stale,True)
        require(late(base,bundle0,"seeded")["passed"],"retained seed not established; preserve evidence")
        # Stop only ingress. Intermediate and destination stores survive.
        upstream = [p for p in active if p.broker_id==source]
        require(len(upstream)==1,"source process missing")
        _stop_brokers(upstream)
        active = [p for p in active if p.broker_id!=source]
        state.restart(source)
        # Preserve initial artifacts; use a new source configuration and log.
        repair_dir = directory/"repaired_source"
        repair_dir.mkdir()
        passwd,acl,config,log = (repair_dir/name for name in ("passwd.txt","acl.txt","mosquitto.conf","broker.log"))
        shutil.copy2(bundle0["brokers"][source]["password"],passwd)
        acl.write_text(render_acl_file(fixed,source),encoding="utf-8")
        raw = render_broker_config(fixed,source,bundle0["ports"],passwd,acl,log)
        config.write_bytes(retained_config(raw,version,sum(x.src==source for x in fixed.bridges),check).encode())
        bundle1 = copy.deepcopy(bundle0)
        bundle1["brokers"][source] = {"config":str(config),"acl":str(acl),"password":str(passwd),"log":str(log)}
        write_json(directory/"repaired_bundle.json",bundle1)
        source_only = replace(fixed,brokers=[b for b in fixed.brokers if b.id==source])
        active.extend(_start_brokers(source_only,tools,bundle1))
        row["downstream_pids_before"] = original_downstream
        row["downstream_pids_after"] = {p.broker_id:p.process.pid for p in active if p.broker_id!=source}
        require(row["downstream_pids_before"]==row["downstream_pids_after"],"downstream process changed")
        record(observe(fixed,good,bundle1,version,1,"fresh_required"))
        record(observe(fixed,bad,bundle1,version,1,"fresh_forbidden"))
        late(fixed,bundle1,"stale_after_repair")
        write(fixed,good,bundle1,"",True)
        late(fixed,bundle1,"cleared")
        write(fixed,good,bundle1,restored,True)
        late(fixed,bundle1,"restored")
        write(fixed,bad,bundle1,overwrite,False)
        late(fixed,bundle1,"denied_overwrite")
        record(observe(fixed,good,bundle1,version,1,"final_control"))
    finally:
        _stop_brokers(active)
    row["passed"] = len(row["probes"])==8 and all(p["passed"] for p in row["probes"])
    write_json(directory/"evidence.json",row)
    return row


def main():
    from originrepair.mosquitto_adapter import locate_mosquitto, render_broker_config
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight",action="store_true")
    args=parser.parse_args()
    tools=locate_mosquitto()
    matrix=list(jobs())
    require(len(matrix)==16,"wrong design size")
    for _,version,check,base,fixed,_,_,_ in matrix:
        for scenario in (base,fixed):
            ports={b.id:21000+i for i,b in enumerate(scenario.brokers)}
            for b in scenario.brokers:
                raw=render_broker_config(scenario,b.id,ports,Path("pw"),Path("acl"),Path("log"))
                retained_config(raw,version,sum(x.src==b.id for x in scenario.bridges),check)
    print(f"PREFLIGHT PASS: 16 stateful campaigns, 128 probes, 64 retained operations; Mosquitto {tools.version}",flush=True)
    if args.preflight:
        return
    ROOT.mkdir(parents=True,exist_ok=False)
    write_json(ROOT/"plan.json",{"campaigns":16,"probes":128,"retained_writes":64,"variants":VARIANTS,"versions":VERSIONS,"timeout_s":TIMEOUT,"mosquitto_version":tools.version})
    rows=[]
    for i,(variant,version,check,base,fixed,solution,source,path) in enumerate(matrix,1):
        name=f"{variant}_v{version}_check{int(check)}"
        row=run_case(variant,version,check,base,fixed,solution,source,path,tools,ROOT/"deployments"/name)
        row["campaign"]=name
        rows.append(row)
        write_json(ROOT/"deployments"/name/"evidence.json",row)
        write_json(ROOT/"evidence.json",rows)
        print(f"{i}/16 {name}: pass={row['passed']}",flush=True)
    probes=[p for r in rows for p in r["probes"]]
    by_label={}
    for label in sorted({p["label"] for p in probes}):
        selected=[p for p in probes if p["label"]==label]
        by_label[label]={"probes":len(selected),"passed":sum(p["passed"] for p in selected),"observed":sum(bool(p["messages"]) for p in selected)}
    summary={"campaigns":len(rows),"passed":sum(r["passed"] for r in rows),"probes":len(probes),"agreements":sum(p["passed"] for p in probes),"retained_writes":sum(len(r["writes"]) for r in rows),"source_restarts":len(rows),"by_label":by_label,"mosquitto_version":tools.version}
    write_json(ROOT/"summary.json",summary)
    print(json.dumps(summary,indent=2),flush=True)
    require(summary["passed"]==16 and summary["agreements"]==128,"campaign mismatch; preserve evidence")

if __name__=="__main__":
    main()
