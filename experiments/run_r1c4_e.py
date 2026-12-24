"""Selected MQTT5 feature checks on local bridged deployments."""
from __future__ import annotations
import argparse
import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from experiments.run_r1c4_a import require, write_json, HANDSHAKE, TIMEOUT
from experiments.run_r1c4_c import jobs as retained_jobs, retained_config
from originrepair.mqtt5_features import (
    multiplicity, shared_count, no_local, retained_at_subscribe,
    live_retain_flag, surviving_queue
)
ROOT=Path("results/R1C4_E")
FEATURES=("shared","alias","subscription_id","no_local","retain_handling","retain_as_published","message_expiry","session_expiry")


def jobs():
    from originrepair.model import ACLRule
    from originrepair.verify import verify_scenario
    for variant,version,check,base,fixed,solution,source,path in retained_jobs():
        if version!="50" or not check:
            continue
        for phase,scenario in (("before",base),("repaired",fixed)):
            good=scenario.required_flows[0]
            # Source-only subscribe permission for the No Local test.
            # The original destination flows and repair are unchanged.
            extended=replace(scenario,acls=list(scenario.acls)+[
                ACLRule("r1c4e_good_local_sub",source,good.origin,"subscribe",good.topic,"allow")
            ])
            a,b=verify_scenario(scenario),verify_scenario(extended)
            require([w.delivered for w in a.required+a.forbidden]==[w.delivered for w in b.required+b.forbidden],"extension changed flow verdict")
            yield variant,phase,scenario,extended,solution,source,path


class Client:
    def __init__(self, scenario, bundle, principal, client_id=None, expiry=0, clean=True):
        import paho.mqtt.client as mqtt
        from paho.mqtt.properties import Properties
        from paho.mqtt.packettypes import PacketTypes
        from originrepair.mosquitto_adapter import TEST_PASSWORD
        self.mqtt=mqtt
        self.Properties=Properties
        self.PacketTypes=PacketTypes
        self.messages=[]
        self.acks=[]
        self.grants=[]
        self.ready=threading.Event()
        self.subscribed=threading.Event()
        self.sent=threading.Event()
        self.closed=threading.Event()
        self.connect_reason=None
        self.session_present=None
        self.alias_max=0
        self.id=client_id or "r4e"+uuid4().hex[:16]
        self.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=self.id,protocol=mqtt.MQTTv5)
        self.client.username_pw_set(principal,TEST_PASSWORD)
        def on_connect(c,u,flags,reason,props):
            self.connect_reason=int(reason.value)
            self.session_present=bool(flags.session_present)
            self.alias_max=getattr(props,"TopicAliasMaximum",0)
            self.ready.set()
        def on_subscribe(c,u,mid,codes,props):
            self.grants.extend(int(x.value) for x in codes)
            self.subscribed.set()
        def on_publish(c,u,mid,reason,props):
            self.acks.append({"mid":mid,"reason":int(reason.value)})
            self.sent.set()
        def on_message(c,u,msg):
            ids=getattr(msg.properties,"SubscriptionIdentifier",[])
            if isinstance(ids,int):
                ids=[ids]
            self.messages.append({"payload":msg.payload.decode("utf-8",errors="replace"),"topic":msg.topic,
                "qos":msg.qos,"retain":bool(msg.retain),"subscription_ids":list(ids),
                "expiry":getattr(msg.properties,"MessageExpiryInterval",None)})
        def on_disconnect(c,u,flags,reason,props):
            self.closed.set()
        self.client.on_connect=on_connect
        self.client.on_subscribe=on_subscribe
        self.client.on_publish=on_publish
        self.client.on_message=on_message
        self.client.on_disconnect=on_disconnect
        props=Properties(PacketTypes.CONNECT)
        props.SessionExpiryInterval=expiry
        port=bundle["ports"][scenario.client_map()[principal].home_broker]
        require(self.client.connect("127.0.0.1",port,20,clean_start=clean,properties=props)==mqtt.MQTT_ERR_SUCCESS,"CONNECT submit failed")
        self.client.loop_start()
        self.stopped=False
        try:
            require(self.ready.wait(HANDSHAKE) and self.connect_reason==0,"CONNACK rejected")
        except BaseException:
            self.close()
            raise
    def subscribe(self,topic, no_local_flag=False, rap=False, rh=0, sub_id=None):
        self.grants.clear()
        self.subscribed.clear()
        opts=self.mqtt.SubscribeOptions(qos=1,noLocal=no_local_flag,retainAsPublished=rap,retainHandling=rh)
        props=None
        if sub_id is not None:
            props=self.Properties(self.PacketTypes.SUBSCRIBE)
            props.SubscriptionIdentifier=sub_id
        rc,_=self.client.subscribe(topic,options=opts,properties=props)
        require(rc==self.mqtt.MQTT_ERR_SUCCESS and self.subscribed.wait(HANDSHAKE) and self.grants==[1],"SUBACK rejected: "+str(self.grants))
    def publish(self,topic,payload,retain=False,alias=None,expiry=None,authorized=True):
        props=self.Properties(self.PacketTypes.PUBLISH)
        if alias is not None:
            require(self.alias_max>=alias,"server did not advertise selected alias")
            props.TopicAlias=alias
        if expiry is not None:
            props.MessageExpiryInterval=expiry
        self.sent.clear()
        previous=len(self.acks)
        info=self.client.publish(topic,payload=payload,qos=1,retain=retain,properties=props)
        require(info.rc==self.mqtt.MQTT_ERR_SUCCESS and self.sent.wait(HANDSHAKE),"PUBLISH callback missing")
        require(len(self.acks)==previous+1 and self.acks[-1]["mid"]==info.mid,"wrong PUBACK")
        if authorized:
            require(self.acks[-1]["reason"]<128,"authorized PUBLISH failed")
        return dict(self.acks[-1])
    def close(self):
        if not self.stopped:
            self.client.disconnect()
            self.closed.wait(HANDSHAKE)
            self.client.loop_stop()
            self.stopped=True
            require(self.closed.is_set(),"disconnect not confirmed")


class Case:
    def __init__(self,scenario,bundle,phase):
        from originrepair.mosquitto_adapter import _subscription_for_flow
        from originrepair.verify import explain_flow
        self.s,self.bundle,self.phase=scenario,bundle,phase
        self.good,self.bad=scenario.required_flows[0],scenario.forbidden_flows[0]
        self.bad_allowed=explain_flow(scenario,self.bad).delivered
        self.topic=explain_flow(scenario,self.good).final_topic
        self.filter=_subscription_for_flow(scenario,self.good)
        self.clients=[]
        self.current=None
    def new(self,principal=None,**kwargs):
        c=Client(self.s,self.bundle,principal or self.good.subscriber,**kwargs)
        self.clients.append(c)
        return c
    def start(self,name):
        self.current={"feature":name,"checks":[],"publications":[]}
    def pub(self,c,flow,marker=None,**kwargs):
        marker=marker if marker is not None else "R1C4E|"+uuid4().hex
        wire_topic=kwargs.pop("topic",flow.topic)
        ack=c.publish(wire_topic,marker,authorized=(flow==self.good or self.bad_allowed),**kwargs)
        self.current["publications"].append({"origin":flow.origin,"marker":marker,"wire_topic":wire_topic,"options":kwargs,"ack":ack})
        return marker
    def check(self,label,actual,expected,records=None):
        self.current["checks"].append({"label":label,"actual":actual,"expected":expected,"passed":actual==expected,"records":records})
    def capture(self,label,clients,marker,count,topic=None,retain=False,ids=None):
        records=[dict(m,client_id=c.id) for c in clients for m in c.messages if m["payload"]==marker]
        correct=all(m["topic"]==(topic or self.topic) and m["qos"]==1 and m["retain"]==retain and (ids is None or m["subscription_ids"]==ids) for m in records)
        self.check(label,len(records),count,records)
        self.check(label+"_metadata",correct,True)
    def settle(self,seconds=TIMEOUT):
        time.sleep(seconds)
    def stop(self):
        try:
            for c in reversed(self.clients):
                c.close()
        finally:
            self.clients.clear()
        self.current["passed"]=bool(self.current["checks"]) and all(c["passed"] for c in self.current["checks"])
        return self.current

    def shared(self):
        a,b=self.new(),self.new()
        filt="$share/r4e"+uuid4().hex[:8]+"/"+self.filter
        a.subscribe(filt); b.subscribe(filt)
        g,bad=self.new(self.good.origin),self.new(self.bad.origin)
        good_marker=self.pub(g,self.good)
        bad_marker=self.pub(bad,self.bad)
        self.settle()
        self.capture("shared_required",[a,b],good_marker,shared_count(True,2))
        self.capture("shared_forbidden",[a,b],bad_marker,shared_count(self.bad_allowed,2))

    def alias(self):
        listener=self.new(); listener.subscribe(self.filter)
        for flow in (self.good,self.bad):
            pub=self.new(flow.origin)
            allowed=flow==self.good or self.bad_allowed
            a=self.pub(pub,flow,alias=1)
            b=self.pub(pub,flow,alias=1,topic="")
            self.settle()
            self.capture("alias_registration_"+flow.origin,[listener],a,multiplicity(allowed))
            self.capture("alias_reuse_"+flow.origin,[listener],b,multiplicity(allowed))
            pub.close()

    def subscription_id(self):
        listener=self.new(); listener.subscribe(self.filter,sub_id=17)
        g,b=self.new(self.good.origin),self.new(self.bad.origin)
        a=self.pub(g,self.good); z=self.pub(b,self.bad)
        self.settle()
        self.capture("id_required",[listener],a,1,ids=[17])
        self.capture("id_forbidden",[listener],z,multiplicity(self.bad_allowed),ids=[17])

    def no_local(self):
        local=self.new(self.good.origin)
        local.subscribe(self.good.topic,no_local_flag=True)
        monitor=self.new(self.good.origin)
        monitor.subscribe(self.good.topic)
        remote=self.new(self.good.origin)
        bad=self.new(self.bad.origin)
        a=self.pub(local,self.good)
        b=self.pub(remote,self.good)
        c=self.pub(bad,self.bad)
        self.settle()
        for name,marker,allowed,same in (("self",a,True,True),("same_principal_other_connection",b,True,False),("forbidden_other_connection",c,self.bad_allowed,False)):
            self.capture("no_local_"+name,[local],marker,int(no_local(allowed,same,True)),topic=self.good.topic)
            self.capture("monitor_"+name,[monitor],marker,int(allowed),topic=self.good.topic)

    def retain_handling(self):
        g=self.new(self.good.origin)
        bad=self.new(self.bad.origin)
        marker=self.pub(g,self.good,retain=True)
        self.settle(0.8)
        for rh in (0,1,2):
            listener=self.new(); listener.subscribe(self.filter,rh=rh)
            self.settle()
            self.capture("rh"+str(rh)+"_new",[listener],marker,int(retained_at_subscribe(rh,False)),retain=True)
            if rh==1:
                listener.messages.clear()
                listener.subscribe(self.filter,rh=1)
                self.settle()
                self.capture("rh1_existing",[listener],marker,int(retained_at_subscribe(1,True)),retain=True)
            listener.close()
        other=self.pub(bad,self.bad,retain=True)
        self.settle(0.8)
        listener=self.new();listener.subscribe(self.filter,rh=0)
        self.settle()
        self.capture("rh_after_forbidden_attempt_good",[listener],marker,int(not self.bad_allowed),retain=True)
        self.capture("rh_after_forbidden_attempt_bad",[listener],other,int(self.bad_allowed),retain=True)
        listener.close()
        self.pub(g,self.good,marker="",retain=True)
        self.settle(0.8)

    def retain_as_published(self):
        a,b=self.new(),self.new()
        a.subscribe(self.filter,rap=False,rh=2)
        b.subscribe(self.filter,rap=True,rh=2)
        g,bad=self.new(self.good.origin),self.new(self.bad.origin)
        for pub,flow in ((g,self.good),(bad,self.bad)):
            allowed=flow==self.good or self.bad_allowed
            marker=self.pub(pub,flow,retain=True)
            self.settle()
            self.capture("rap0_"+flow.origin,[a],marker,int(allowed),retain=live_retain_flag(True,False))
            self.capture("rap1_"+flow.origin,[b],marker,int(allowed),retain=live_retain_flag(True,True))
        a.close();b.close()
        self.pub(g,self.good,marker="",retain=True)
        self.settle(0.8)

    def message_expiry(self):
        offline=self.new(expiry=60);offline.subscribe(self.filter)
        client_id=offline.id
        offline.close()
        live=self.new();live.subscribe(self.filter)
        g,b=self.new(self.good.origin),self.new(self.bad.origin)
        short=self.pub(g,self.good,expiry=2)
        long=self.pub(g,self.good,expiry=60)
        forbidden=self.pub(b,self.bad,expiry=60)
        self.settle(4)
        self.capture("expiry_live_short",[live],short,1)
        self.capture("expiry_live_long",[live],long,1)
        self.capture("expiry_live_forbidden",[live],forbidden,int(self.bad_allowed))
        resumed=self.new(client_id=client_id,expiry=0,clean=False)
        self.settle()
        self.check("message_expiry_session_present",resumed.session_present,True)
        expected=surviving_queue(((short,2,True),(long,60,True),(forbidden,60,self.bad_allowed)),4)
        self.check("message_expiry_queue",sorted(m["payload"] for m in resumed.messages),sorted(expected),resumed.messages)
        self.capture("expired_short",[resumed],short,0)
        self.capture("unexpired_long",[resumed],long,1)
        self.capture("unexpired_forbidden",[resumed],forbidden,int(self.bad_allowed))

    def session_expiry(self):
        short=self.new(expiry=4);short.subscribe(self.filter)
        long=self.new(expiry=60);long.subscribe(self.filter)
        sid,lid=short.id,long.id
        offline_start=time.monotonic()
        short.close();long.close()
        live=self.new();live.subscribe(self.filter)
        g,b=self.new(self.good.origin),self.new(self.bad.origin)
        a=self.pub(g,self.good); z=self.pub(b,self.bad)
        self.check("publication_completed_before_short_expiry",time.monotonic()-offline_start<4,True)
        self.settle(5.5)
        self.capture("session_expiry_live_required",[live],a,1)
        self.capture("session_expiry_live_forbidden",[live],z,int(self.bad_allowed))
        expired=self.new(client_id=sid,expiry=0,clean=False)
        surviving=self.new(client_id=lid,expiry=0,clean=False)
        self.settle()
        self.check("expired_session_present",expired.session_present,False)
        self.check("surviving_session_present",surviving.session_present,True)
        self.check("expired_session_queue",expired.messages,[])
        expected=surviving_queue(((a,None,True),(z,None,self.bad_allowed)),5.5)
        self.check("surviving_session_queue",sorted(m["payload"] for m in surviving.messages),sorted(expected),surviving.messages)
        self.capture("surviving_session_required",[surviving],a,1)
        self.capture("surviving_session_forbidden",[surviving],z,int(self.bad_allowed))


def summarize(rows,version):
    features={name:{"checks":0,"passed":0} for name in FEATURES}
    for row in rows:
        for feature in row["features"]:
            stat=features[feature["feature"]]
            stat["checks"]+=1;stat["passed"]+=int(feature["passed"])
    return {"deployments":len(rows),"passed":sum(r["passed"] for r in rows),
            "feature_checks":sum(x["checks"] for x in features.values()),
            "feature_agreements":sum(x["passed"] for x in features.values()),
            "assertions":sum(len(f["checks"]) for r in rows for f in r["features"]),
            "passed_assertions":sum(c["passed"] for r in rows for f in r["features"] for c in f["checks"]),
            "features":features,"mosquitto_version":version}

def main():
    from originrepair.mosquitto_adapter import locate_mosquitto,prepare_bundle,_start_brokers,_stop_brokers,render_broker_config
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight",action="store_true")
    args=parser.parse_args()
    tools=locate_mosquitto()
    matrix=list(jobs())
    require(len(matrix)==8,"wrong campaign design")
    for _,_,_,scenario,_,_,_ in matrix:
        ports={b.id:21000+i for i,b in enumerate(scenario.brokers)}
        for b in scenario.brokers:
            raw=render_broker_config(scenario,b.id,ports,Path("pw"),Path("acl"),Path("log"))
            retained_config(raw,"50",sum(x.src==b.id for x in scenario.bridges),True)
    print(f"PREFLIGHT PASS: 8 deployments, 64 feature checks; Mosquitto {tools.version}",flush=True)
    if args.preflight:
        return
    ROOT.mkdir(parents=True,exist_ok=False)
    write_json(ROOT/"plan.json",{"deployments":8,"feature_checks":64,"features":FEATURES,"timeout_s":TIMEOUT,"mosquitto_version":tools.version})
    rows=[]
    for i,(variant,phase,original,scenario,solution,source,path) in enumerate(matrix,1):
        name=f"{variant}_{phase}"
        directory=ROOT/"deployments"/name
        directory.mkdir(parents=True)
        write_json(directory/"original_scenario.json",original.canonical_dict())
        write_json(directory/"scenario.json",scenario.canonical_dict())
        write_json(directory/"solution.json",solution)
        bundle=prepare_bundle(scenario,tools,directory)
        for b,f in bundle["brokers"].items():
            p=Path(f["config"])
            p.write_bytes(retained_config(p.read_text(encoding="utf-8"),"50",sum(x.src==b for x in scenario.bridges),True).encode())
        write_json(directory/"bundle.json",bundle)
        processes=_start_brokers(scenario,tools,bundle)
        row={"deployment":name,"variant":variant,"phase":phase,"scenario_hash":scenario.stable_hash(),"original_hash":original.stable_hash(),"features":[]}
        case=Case(scenario,bundle,phase)
        try:
            for feature in FEATURES:
                case.start(feature)
                try:
                    getattr(case,feature)()
                finally:
                    result=case.stop()
                    row["features"].append(result)
                    write_json(directory/"partial.json",row)
                require(all(p.process.poll() is None for p in processes),"broker exited")
                print(f"{name} {feature}: pass={result['passed']}",flush=True)
        finally:
            _stop_brokers(processes)
        row["passed"]=len(row["features"])==8 and all(f["passed"] for f in row["features"])
        rows.append(row)
        write_json(directory/"evidence.json",row)
        write_json(ROOT/"evidence.json",rows)
        print(f"{i}/8 {name}: pass={row['passed']}",flush=True)
    summary=summarize(rows,tools.version)
    write_json(ROOT/"summary.json",summary)
    print(json.dumps(summary,indent=2),flush=True)
    require(summary["passed"]==8 and summary["feature_agreements"]==64,"campaign mismatch; preserve evidence")

if __name__=="__main__":
    main()
