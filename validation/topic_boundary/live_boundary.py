"""Isolated live Mosquitto outgoing bridge observations (MQTT 3.1.1, QoS 1)."""
import json, subprocess, socket, threading, time, uuid
from pathlib import Path
from contextlib import ExitStack
from queue import Queue, Empty
import paho.mqtt.client as mqtt
from originrepair.mosquitto_adapter import locate_mosquitto
from originrepair.model import Bridge
from originrepair.mqtt_semantics import bridge_eligible, bridge_map

CONFIGS = [
    ('prefix_rewrite','#','sport/','mirror/', ['sport','sport/','sport/tennis','sport//tennis','sports']),
    ('remove_only','#','sport/','', ['sport','sport/tennis','sport//tennis','sports']),
    ('filter_only','sport/#','','mirror/', ['sport','sport/','sport/tennis','sports']),
    ('single_level','+','sport/','mirror/', ['sport','sport/','sport/tennis','sport/a/b']),
]

def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]

def stop(p):
    if p.poll() is None:
        p.terminate()
        try:p.wait(5)
        except subprocess.TimeoutExpired:p.kill();p.wait(5)

def wait_port(port,p):
    end=time.monotonic()+10
    while time.monotonic()<end:
        if p.poll() is not None:raise RuntimeError(f'Broker exited: {p.returncode}')
        try:
            with socket.create_connection(('127.0.0.1',port),timeout=0.2):return
        except OSError:time.sleep(0.05)
    raise RuntimeError('Broker startup timeout')

def client(port,stack,subscribe=False):
    c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='r3c5-'+uuid.uuid4().hex,protocol=mqtt.MQTTv311)
    conn=threading.Event(); suback=threading.Event(); messages=Queue()
    errors=[]
    def on_connect(c,u,flags,reason,props):
        if reason.is_failure:errors.append(str(reason))
        elif subscribe:c.subscribe('#',qos=1)
        conn.set()
    def on_subscribe(c,u,mid,reasons,props):
        if any(x.is_failure for x in reasons):errors.append(str(reasons))
        suback.set()
    c.on_connect=on_connect;c.on_subscribe=on_subscribe
    c.on_message=lambda c,u,msg:messages.put((msg.topic,msg.payload.decode(),msg.qos))
    c.connect('127.0.0.1',port,60);c.loop_start()
    def close():
        c.disconnect();c.loop_stop()
    stack.callback(close)
    if not conn.wait(10) or (subscribe and not suback.wait(10)) or errors:raise RuntimeError(f'MQTT initialization failed: {errors}')
    return c,messages

def send(pub,topic,token):
    x=pub.publish(topic,token,qos=1,retain=False)
    x.wait_for_publish(5)
    if not x.is_published():raise RuntimeError('PUBACK timeout')

def receive(q,token,seconds):
    end=time.monotonic()+seconds; found=[]
    while time.monotonic()<end:
        try:
            t,p,qos=q.get(timeout=max(0.001,end-time.monotonic()))
        except Empty:break
        if p==token:found.append({'topic':t,'qos':qos})
    return found

def experiment(root):
    tools=locate_mosquitto()
    if tools.version!='2.1.2':raise RuntimeError(f'Expected Mosquitto 2.1.2; found {tools.version}')
    root.mkdir(parents=True,exist_ok=True)
    rows=[]
    for name,pattern,local,remote,inputs in CONFIGS:
        d=root/name;d.mkdir(exist_ok=True)
        dest=free_port();src=free_port()
        while dest==src:src=free_port()
        conf=lambda p:f'listener {p} 127.0.0.1\nallow_anonymous true\npersistence false\nlog_type all\n'
        (d/'destination.conf').write_text(conf(dest),encoding='ascii')
        bridge=f'connection r3c5-{name}\naddress 127.0.0.1:{dest}\nremote_clientid r3c5-{name}\nstart_type automatic\nnotifications false\nbridge_protocol_version mqttv311\ntry_private false\ncleansession true\nlocal_cleansession true\n'
        lp=local or '""'; rp=remote or '""'
        (d/'source.conf').write_text(conf(src)+bridge+f'topic {pattern} out 1 {lp} {rp}\n',encoding='ascii')
        b=Bridge('e','a','b','bridge',pattern,local,remote)
        with ExitStack() as stack:
            for prefix,port in [('destination',dest),('source',src)]:
                logfile=stack.enter_context((d/(prefix+'.log')).open('w',encoding='utf-8'))
                p=subprocess.Popen([str(tools.broker),'-c',str(d/(prefix+'.conf'))],stdout=logfile,stderr=subprocess.STDOUT)
                stack.callback(stop,p)
                wait_port(port,p)
            _,q=client(dest,stack,True)
            pub,_=client(src,stack)
            def control():
                token=uuid.uuid4().hex
                send(pub,'sport/tennis',token)
                return receive(q,token,1.0)
            expected_control=bridge_map(b,'sport/tennis')
            for _ in range(12):
                if [x['topic'] for x in control()]==[expected_control]:break
            else:raise RuntimeError(f'Bridge readiness not established: {name}')
            for topic in inputs:
                expected=bridge_map(b,topic) if bridge_eligible(b,topic) else None
                token=uuid.uuid4().hex
                send(pub,topic,token)
                observed=receive(q,token,2.0)
                topics=[x['topic'] for x in observed]
                control_ok=[x['topic'] for x in control()]==[expected_control]
                passed=(topics==([expected] if expected is not None else [])) and control_ok
                row=dict(config=name,pattern=pattern,local_prefix=local,remote_prefix=remote,input_topic=topic,token=token,
                         model_expected=expected,observed=observed,post_control_ok=control_ok,passed=passed)
                rows.append(row)
                (root/'observations.json').write_text(json.dumps({'mosquitto_version':tools.version,'rows':rows},indent=2),encoding='utf-8')
                print(f"{'PASS' if passed else 'FAIL'} {name} {topic!r} => {topics}",flush=True)
    if not all(x['passed'] for x in rows):raise RuntimeError('Broker/model disagreement')
    print(f'{len(rows)} live observations passed.',flush=True)

if __name__=='__main__':experiment(Path.cwd()/'results'/'R3C5'/'live')
