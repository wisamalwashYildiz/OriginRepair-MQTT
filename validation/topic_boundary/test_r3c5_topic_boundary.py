import pytest
from originrepair.model import Broker, Bridge, Client, Flow, Scenario, Subscription
from originrepair.mqtt_semantics import (bridge_eligible, bridge_map, topic_matches,
    propagate, enumerate_delivery_paths, SemanticError)

def make_bridge(pattern='#',local='sport/',remote='mirror/'):
    return Bridge('e','a','b','bridge',pattern,local,remote)

@pytest.mark.parametrize('pattern,local,remote,topic,expected', [
    ('#','sport/','mirror/','sport','mirror/sport'),
    ('#','sport/','mirror/','sport/','mirror/'),
    ('#','sport/','mirror/','sport/tennis','mirror/tennis'),
    ('#','sport/','mirror/','sport//tennis','mirror//tennis'),
    ('#','sport/','','sport','sport'),
    ('#','sport/','','sport/tennis','tennis'),
    ('sport/#','','mirror/','sport','mirror/sport'),
    ('sport/#','','','sport','sport'),
    ('+','sport/','mirror/','sport/','mirror/'),
    ('+','sport/','mirror/','sport/tennis','mirror/tennis'),
    ('#','sport/','mirror/','sports',None),
    ('#','sport/','mirror/','Sport',None),
    ('+','sport/','mirror/','sport',None),
    ('#','','mirror/','$SYS/broker/uptime',None),
    ('#','sport/','','sport/','INVALID'),
])
def test_mapping(pattern,local,remote,topic,expected):
    b=make_bridge(pattern,local,remote)
    assert bridge_eligible(b,topic)==(expected is not None)
    if expected in (None,'INVALID'):
        with pytest.raises(SemanticError):bridge_map(b,topic)
    else:assert bridge_map(b,topic)==expected

def test_mqtt_parent_wildcard():
    assert topic_matches('sport/#','sport')
    assert not topic_matches('sport/+','sport')

def test_parent_boundary_delivery_and_origin():
    flow=Flow('publisher','sub','sport')
    s=Scenario([Broker('a','allow'),Broker('b','allow')],
        [Client('publisher','a','publisher'),Client('sub','b','subscriber')],
        [make_bridge()],[],[Subscription('sub','b','mirror/sport')],[flow],[])
    states,_=propagate(s,'publisher','sport')
    assert ('publisher','b','bridge','mirror/sport') in states
    paths=enumerate_delivery_paths(s,flow)
    assert len(paths)==1
    assert any(step.kind=='bridge_publish' and step.topic=='mirror/sport' for step in paths[0])

@pytest.mark.parametrize('mode',['pruned','unpruned'])
def test_parent_boundary_repair(mode):
    from originrepair.synthesize import solve_exact_repair, materialize_repair, exhaustive_optimum
    from originrepair.verify import verify_scenario
    good=Flow('publisher','sub','sport/tennis')
    bad=Flow('publisher','sub','sport')
    s=Scenario([Broker('a','allow'),Broker('b','allow')],
        [Client('publisher','a','publisher'),Client('sub','b','subscriber')],
        [make_bridge()],[],[Subscription('sub','b','mirror/#')],[good],[bad],
        repair_sites=[{'id':'b.bridge_acl','broker':'b','kinds':['acl_deny'],
            'step_kinds':['bridge_publish']}],repair_costs={'bridge_acl':5})
    assert len(enumerate_delivery_paths(s,good))==len(enumerate_delivery_paths(s,bad))==1
    result=solve_exact_repair(s,mode=mode)
    assert result.status=='sat' and result.edit_count==1
    assert result.selected[0].topic_filter=='mirror/sport'
    assert verify_scenario(materialize_repair(s,result.selected)).specification_holds
    oracle=exhaustive_optimum(s,result.candidates)
    assert oracle is not None and oracle[:2]==(result.weighted_cost,result.edit_count)
