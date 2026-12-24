"""Bounded offline-session queues across a source-only authorization repair."""
from __future__ import annotations
import argparse
import copy
import json
import shutil
import threading
import time
from dataclasses import replace, asdict
from pathlib import Path
from uuid import uuid4

from originrepair.session_lifecycle import OfflineSession
from experiments.run_r1c4_a import adapt_config, observe, require, write_json, HANDSHAKE, TIMEOUT
from experiments.run_r1c4_c import jobs as retained_jobs

ROOT = Path("results/R1C4_D")
MODES = ("persistent", "clean")
EXPIRY = 120


def jobs():
    for variant, version, check, base, fixed, solution, source, path in retained_jobs():
        if check:
            for mode in MODES:
                yield variant, version, mode, base, fixed, solution, source, path


def session_options(version, persistent, initial=False, reset=False):
    if version == "311":
        return {"clean_session": not persistent or reset}, {}
    if version != "50":
        raise ValueError("unknown MQTT version")
    return {}, {"clean_start": initial or reset, "expiry": EXPIRY if persistent and not reset else 0}


class Subscriber:
    def __init__(self, scenario, flow, bundle, version, client_id, persistent, initial=False, reset=False):
        import paho.mqtt.client as mqtt
        from paho.mqtt.properties import Properties
        from paho.mqtt.packettypes import PacketTypes
        from originrepair.mosquitto_adapter import TEST_PASSWORD, _paho_reason_is_failure
        self.mqtt = mqtt
        self.ready, self.subscribed, self.closed = threading.Event(), threading.Event(), threading.Event()
        self.errors, self.grants, self.messages, self.session = [], [], [], []
        self.client_id = client_id
        ctor, opts = session_options(version, persistent, initial, reset)
        proto = mqtt.MQTTv311 if version == "311" else mqtt.MQTTv5
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=proto, **ctor)
        self.client.username_pw_set(flow.subscriber, TEST_PASSWORD)

        def on_connect(client, userdata, flags, reason, props):
            if _paho_reason_is_failure(reason):
                self.errors.append(str(reason))
            self.session.append(bool(flags.session_present))
            self.ready.set()

        def on_subscribe(client, userdata, mid, codes, props):
            self.grants.extend(int(c.value) for c in codes)
            self.subscribed.set()

        def on_message(client, userdata, msg):
            self.messages.append({"payload":msg.payload.decode("utf-8",errors="replace"),"topic":msg.topic,"qos":msg.qos,"retain":bool(msg.retain),"dup":bool(msg.dup)})

        def on_disconnect(client, userdata, flags, reason, props):
            self.closed.set()

        self.client.on_connect = on_connect
        self.client.on_subscribe = on_subscribe
        self.client.on_message = on_message
        self.client.on_disconnect = on_disconnect
        kwargs = {}
        if version == "50":
            props = Properties(PacketTypes.CONNECT)
            props.SessionExpiryInterval = opts["expiry"]
            kwargs = {"clean_start":opts["clean_start"],"properties":props}
        port = bundle["ports"][scenario.client_map()[flow.subscriber].home_broker]
        require(self.client.connect("127.0.0.1",port,20,**kwargs)==mqtt.MQTT_ERR_SUCCESS,"subscriber CONNECT submit failed")
        self.client.loop_start()
        try:
            require(self.ready.wait(HANDSHAKE) and not self.errors and len(self.session)==1,"subscriber CONNACK failed")
        except BaseException:
            self.client.disconnect()
            self.client.loop_stop()
            raise
        self.stopped=False

    def subscribe(self, scenario, flow):
        from originrepair.mosquitto_adapter import _subscription_for_flow
        self.grants.clear()
        self.subscribed.clear()
        rc,_ = self.client.subscribe(_subscription_for_flow(scenario,flow),qos=1)
        require(rc==self.mqtt.MQTT_ERR_SUCCESS and self.subscribed.wait(HANDSHAKE) and self.grants==[1],"SUBACK failed")

    def close(self):
        if not self.stopped:
            self.client.disconnect()
            self.closed.wait(HANDSHAKE)
            self.client.loop_stop()
            self.stopped=True
            require(self.closed.is_set(),"subscriber disconnect not confirmed")


def queue_probe(label, client, model, reset, topic):
    present, expected = model.resume(reset)
    time.sleep(TIMEOUT)
    messages = list(client.messages)
    wanted = [m.marker for m in expected]
    actual = [m["payload"] for m in messages]
    # One copy per controlled, fault-free QoS-1 publication is the
    # pre-specified hypothesis here, not a general QoS-1 guarantee.
    passed = (client.session==[present] and sorted(actual)==sorted(wanted)
              and all(m["topic"]==topic and m["qos"]==1 and not m["retain"] for m in messages))
    return {"label":label,"kind":"queue","client_id":client.client_id,
            "session_present":client.session[0],"expected_session_present":present,
            "expected_messages":[asdict(m) for m in expected],"messages":messages,
            "passed":passed}


def control_probe(label, client, old_count, marker, topic):
    end=time.monotonic()+TIMEOUT
    while time.monotonic()<end and not any(m["payload"]==marker for m in client.messages[old_count:]):
        time.sleep(0.02)
    messages=list(client.messages[old_count:])
    return {"label":label,"kind":"resubscribed_control","client_id":client.client_id,
            "marker":marker,"messages":messages,"suback":list(client.grants),
            "passed":len(messages)==1 and messages[0]["payload"]==marker
            and messages[0]["topic"]==topic and messages[0]["qos"]==1 and not messages[0]["retain"]}


def run_case(variant,version,mode,base,fixed,solution,source,path,tools,directory):
    from originrepair.mosquitto_adapter import prepare_bundle,_start_brokers,_stop_brokers,render_broker_config,render_acl_file
    good,bad=base.required_flows[0],base.forbidden_flows[0]
    persistent=mode=="persistent"
    final_topic=path[-1][1]
    directory.mkdir(parents=True)
    write_json(directory/"before.json",base.canonical_dict())
    write_json(directory/"repaired.json",fixed.canonical_dict())
    write_json(directory/"solution.json",solution)
    bundle0=prepare_bundle(base,tools,directory/"initial")
    for broker,files in bundle0["brokers"].items():
        p=Path(files["config"])
        p.write_bytes(adapt_config(p.read_text(encoding="utf-8"),version,1,sum(b.src==broker for b in base.bridges)).encode())
    write_json(directory/"initial_bundle.json",bundle0)
    active=_start_brokers(base,tools,bundle0)
    models=[OfflineSession(persistent),OfflineSession(persistent)]
    ids=["r4d"+uuid4().hex[:16] for _ in models]
    row={"variant":variant,"version":version,"mode":mode,"source":source,"route":path,
         "before_hash":base.stable_hash(),"repaired_hash":fixed.stable_hash(),
         "session_ids":ids,"initial_subscriptions":[],"probes":[]}
    clients=[]
    pids={p.broker_id:p.process.pid for p in active if p.broker_id!=source}

    def record(p):
        row["probes"].append(p)
        write_json(directory/"partial.json",row)
        require(all(p.process.poll() is None for p in active),"broker exited")
        return p

    def publish(scenario,flow,bundle,label,expected):
        result=record(observe(scenario,flow,bundle,version,1,label))
        require(result["passed"] and result["observed"]==expected,"publication live control failed; queue interpretation invalid")
        for model in models:
            model.publish(flow.origin,result["marker"],expected)
        return result

    try:
        for client_id in ids:
            c=Subscriber(base,good,bundle0,version,client_id,persistent,initial=True)
            clients.append(c)
            require(c.session==[False],"new client unexpectedly resumed")
            c.subscribe(base,good)
            c.close()
            row["initial_subscriptions"].append({"client_id":client_id,"session_present":False,"suback":list(c.grants),"disconnect_confirmed":c.closed.is_set()})
        publish(base,good,bundle0,"old_required",True)
        publish(base,bad,bundle0,"old_forbidden",True)
        upstream=[p for p in active if p.broker_id==source]
        require(len(upstream)==1,"source process missing")
        _stop_brokers(upstream)
        active=[p for p in active if p.broker_id!=source]
        repair_dir=directory/"repaired_source"
        repair_dir.mkdir()
        passwd,acl,config,log=(repair_dir/name for name in ("passwd.txt","acl.txt","mosquitto.conf","broker.log"))
        shutil.copy2(bundle0["brokers"][source]["password"],passwd)
        acl.write_text(render_acl_file(fixed,source),encoding="utf-8")
        raw=render_broker_config(fixed,source,bundle0["ports"],passwd,acl,log)
        config.write_bytes(adapt_config(raw,version,1,sum(b.src==source for b in fixed.bridges)).encode())
        bundle1=copy.deepcopy(bundle0)
        bundle1["brokers"][source]={"config":str(config),"acl":str(acl),"password":str(passwd),"log":str(log)}
        write_json(directory/"repaired_bundle.json",bundle1)
        source_only=replace(fixed,brokers=[b for b in fixed.brokers if b.id==source])
        active.extend(_start_brokers(source_only,tools,bundle1))
        row["downstream_pids_before"]=pids
        row["downstream_pids_after"]={p.broker_id:p.process.pid for p in active if p.broker_id!=source}
        require(pids==row["downstream_pids_after"],"downstream broker process changed")
        publish(fixed,good,bundle1,"new_required",True)
        publish(fixed,bad,bundle1,"new_forbidden",False)
        resumed=Subscriber(fixed,good,bundle1,version,ids[0],persistent)
        clients.append(resumed)
        record(queue_probe("resume_queue",resumed,models[0],False,final_topic))
        reset=Subscriber(fixed,good,bundle1,version,ids[1],persistent,reset=True)
        clients.append(reset)
        record(queue_probe("reset_queue",reset,models[1],True,final_topic))
        resumed.subscribe(fixed,good)
        reset.subscribe(fixed,good)
        n1,n2=len(resumed.messages),len(reset.messages)
        final=record(observe(fixed,good,bundle1,version,1,"final_fresh"))
        record(control_probe("resume_control",resumed,n1,final["marker"],final_topic))
        record(control_probe("reset_control",reset,n2,final["marker"],final_topic))
    finally:
        try:
            for c in reversed(clients):
                c.close()
        finally:
            _stop_brokers(active)
    row["passed"]=len(row["probes"])==9 and all(p["passed"] for p in row["probes"])
    write_json(directory/"evidence.json",row)
    return row


def summarize(rows,version):
    probes=[p for row in rows for p in row["probes"]]
    labels={}
    for label in sorted({p["label"] for p in probes}):
        selected=[p for p in probes if p["label"]==label]
        labels[label]={"probes":len(selected),"passed":sum(p["passed"] for p in selected),
                       "observed":sum(bool(p["messages"]) for p in selected),
                       "messages":sum(len(p["messages"]) for p in selected)}
    return {"campaigns":len(rows),"passed":sum(r["passed"] for r in rows),"probes":len(probes),
            "agreements":sum(p["passed"] for p in probes),"session_present":sum(p.get("session_present",False) for p in probes),
            "by_label":labels,"mosquitto_version":version}


def main():
    from originrepair.mosquitto_adapter import locate_mosquitto,render_broker_config
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight",action="store_true")
    args=parser.parse_args()
    tools=locate_mosquitto()
    matrix=list(jobs())
    require(len(matrix)==16,"wrong campaign design")
    for _,version,mode,base,fixed,_,_,_ in matrix:
        for scenario in (base,fixed):
            ports={b.id:21000+i for i,b in enumerate(scenario.brokers)}
            for b in scenario.brokers:
                raw=render_broker_config(scenario,b.id,ports,Path("pw"),Path("acl"),Path("log"))
                adapt_config(raw,version,1,sum(x.src==b.id for x in scenario.bridges))
    print(f"PREFLIGHT PASS: 16 stateful campaigns, 144 probes, 32 offline sessions; Mosquitto {tools.version}",flush=True)
    if args.preflight:
        return
    ROOT.mkdir(parents=True,exist_ok=False)
    write_json(ROOT/"plan.json",{"campaigns":16,"probes":144,"offline_sessions":32,"session_modes":MODES,"mqtt5_expiry_s":EXPIRY,"timeout_s":TIMEOUT,"mosquitto_version":tools.version})
    rows=[]
    for i,(variant,version,mode,base,fixed,solution,source,path) in enumerate(matrix,1):
        name=f"{variant}_v{version}_{mode}"
        row=run_case(variant,version,mode,base,fixed,solution,source,path,tools,ROOT/"deployments"/name)
        row["campaign"]=name
        rows.append(row)
        write_json(ROOT/"deployments"/name/"evidence.json",row)
        write_json(ROOT/"evidence.json",rows)
        print(f"{i}/16 {name}: pass={row['passed']}",flush=True)
    summary=summarize(rows,tools.version)
    write_json(ROOT/"summary.json",summary)
    print(json.dumps(summary,indent=2),flush=True)
    require(summary["passed"]==16 and summary["agreements"]==144,"campaign mismatch; preserve evidence")

if __name__=="__main__":
    main()
