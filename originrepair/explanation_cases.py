"""An MQTT-model case with strict adaptive-versus-fixed witness margin."""
from .model import Broker,Client,Bridge,Subscription,Flow,Scenario

def adaptive_case(seed):
    # Same observable bridge identity at A, and same observable identity at B.
    # Good can use G-A-R or G-B-R; bad must use X-A-B-F.
    t=f"plant/zone{seed}/temperature"
    brokers=[Broker(x,"allow") for x in ("G","X","A","B","R","F")]
    clients=[Client("good","G","publisher"),Client("bad","X","publisher"),
             Client("required_sub","R","subscriber"),Client("forbidden_sub","F","subscriber")]
    edges=[("G","A","sharedA"),("X","A","sharedA"),("G","B","sharedB"),
           ("A","B","sharedB"),("A","R","toR_a"),("B","R","toR_b"),("B","F","toF")]
    bridges=[Bridge(f"edge_{i}",a,b,v,"#") for i,(a,b,v) in enumerate(edges)]
    sites=[{"id":b+".bridge_acl","broker":b,"kinds":["acl_deny"],
            "step_kinds":["bridge_publish"],"cost":1} for b in ("A","B")]
    return Scenario(brokers,clients,bridges,[],
                    [Subscription("required_sub","R","#"),Subscription("forbidden_sub","F","#")],
                    [Flow("good","required_sub",t)],[Flow("bad","forbidden_sub",t)],
                    sites,{"bridge_acl":1},{"family":"adaptive_witness_switch","seed":seed})
