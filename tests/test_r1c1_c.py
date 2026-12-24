from originrepair.structural_explanations import *
from originrepair.explanation_cases import adaptive_case
from originrepair.protected_witness_mqtt import build,verify_selected
from originrepair.protected_witness import analyze

def _check(s,r,f,e):
    c=conflict_core(s,r,f); a=adaptive_failure(s,r,f); p=restore_permissions(s,r,f,e)
    assert check_outputs(s,r,f,e,c,a,p)
    return c,a,p

def test_joint_core():
    c,a,p=_check(["A","B"],[[[0],[1]]],[[0],[1]],[])
    assert c["size"]==3 and a["minimum"]==0 and p["minimum"] is None

def test_missing_required():
    c,a,p=_check([], [[]], [],[])
    assert c["size"]==1 and p["minimum"] is None

def test_empty_obligation():
    c,a,p=_check([], [], [],[])
    assert c is None and a["minimum"] is None and p["minimum"]==0

def test_adaptive_gap():
    s=["A","B"];r=[[[0],[1]]];f=[[0,1]]
    c,a,p=_check(s,r,f,[])
    assert analyze(s,r,f)["site_margin"]==1 and a["minimum"]==2 and p["minimum"]==1

def test_restore_two_sites():
    c,a,p=_check(["A","B"],[[[]]],[[0],[1]],[])
    assert p["minimum"]==2

def test_site_grouping():
    c,a,p=_check(["A","A","B"],[],[[0,1],[2]],[])
    assert p["minimum"]==2 and a["minimum"]==1

def test_tamper_core():
    s=["A","B"];r=[[[0],[1]]];f=[[0],[1]]
    c=conflict_core(s,r,f);c["deletion_witnesses"][0]["selected"]=[]
    assert not check_outputs(s,r,f,[],c,adaptive_failure(s,r,f),restore_permissions(s,r,f,[]))

def test_mqtt_adaptive_gap():
    q=adaptive_case(42);c,r,f=build(q);s=[x[0] for x in c]
    assert len(r[0])==3 and len(f)==1 and len(c)==2
    assert analyze(s,r,f)["site_margin"]==1
    _,a,p=_check(s,r,f,[])
    assert a["minimum"]==2 and p["minimum"]==1
    assert verify_selected(q,c,p["selected"])
