from dataclasses import replace
from originrepair.model import ACLRule
from originrepair.replay_cases import make_replay_case
from originrepair.mosquitto_adapter import validate_replay_subset, MosquittoReplayError, render_acl_file
from originrepair.mqtt_semantics import authorize

def case(mode):
    s=make_replay_case("r2c3", "exact_2broker")
    f=s.forbidden_flows[0]
    if mode=="both":
        s.acls=[replace(r,operation="both") if r.principal==f.origin else r for r in s.acls]
    elif mode=="separate":
        s.acls.append(ACLRule("extra_read","B0",f.origin,"subscribe",f.topic,"allow"))
    elif mode=="global":
        s.acls.append(ACLRule("global_read","B0","*","subscribe",f.topic,"allow"))
    s.acls.append(ACLRule("repair_bad","B0",f.origin,"publish",f.topic,"deny"))
    return s,f

def reject(mode, message):
    s,f=case(mode)
    assert not authorize(s,"B0",f.origin,"publish",f.topic).allowed
    assert authorize(s,"B0",f.origin,"subscribe",f.topic).allowed
    try:
        validate_replay_subset(s)
    except MosquittoReplayError as exc:
        assert message in str(exc)
    else:
        raise AssertionError("Unsupported translation accepted: "+mode)

def test_r2c3_reject_combined_grant():
    reject("both","operation-specific deny")

def test_r2c3_reject_separate_grants():
    reject("separate","operation-specific deny")

def test_r2c3_reject_global_principal():
    reject("global","exact, supported username")

def test_r2c3_accept_publication_only():
    s,f=case("single")
    assert not authorize(s,"B0",f.origin,"subscribe",f.topic).allowed
    validate_replay_subset(s)
    assert "topic deny "+f.topic in render_acl_file(s,"B0")
