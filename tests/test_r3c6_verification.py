"""Acceptance/rejection truth table for the actual semantic verifier."""
from itertools import product
from dataclasses import replace
import pytest
from originrepair.model import ACLRule, Broker, Bridge, Client, Flow, Scenario, Subscription
from originrepair import mqtt_semantics as sem
from originrepair.verify import verify_scenario

def make_case(req_flags,forb_flags):
    """One distinct flow per topic, two brokers, actual bridge delivery and denies."""
    flags=tuple(req_flags)+tuple(forb_flags)
    flows=[Flow('p','s',f't/{i}') for i in range(len(flags))]
    acls=[ACLRule(f'd{i}','b','br','publish',f't/{i}','deny')
          for i,v in enumerate(flags) if not v]
    return Scenario([Broker('a','allow'),Broker('b','allow')],
        [Client('p','a','publisher'),Client('s','b','subscriber')],
        [Bridge('e','a','b','br','#')],acls,[Subscription('s','b','#')],
        flows[:len(req_flags)],flows[len(req_flags):])

def assert_report(s,req_flags,forb_flags):
    report=verify_scenario(s)
    assert [w.delivered for w in report.required]==list(req_flags)
    assert [w.delivered for w in report.forbidden]==list(forb_flags)
    expected_req=[f.key() for f,v in zip(s.required_flows,req_flags) if not v]
    expected_forb=[f.key() for f,v in zip(s.forbidden_flows,forb_flags) if v]
    assert [w.flow.key() for w in report.required_violations]==expected_req
    assert [w.flow.key() for w in report.forbidden_violations]==expected_forb
    assert report.specification_holds==(all(req_flags) and not any(forb_flags))
    packed=report.to_dict()
    assert packed['specification_holds']==(not expected_req and not expected_forb)
    assert packed['required_violations']==len(expected_req)
    assert packed['forbidden_violations']==len(expected_forb)
    assert report.scenario_hash==s.stable_hash()
    for w in report.required+report.forbidden:
        if w.delivered:
            assert w.path and w.path[-1].kind=='deliver'
            assert w.final_topic==w.path[-1].topic
        else:
            assert w.path==() and w.final_topic is None

@pytest.mark.parametrize('r,f',list(product([False,True],repeat=2)))
def test_single_required_forbidden_truth_table(r,f):
    assert_report(make_case((r,),(f,)),(r,),(f,))

@pytest.mark.parametrize('values',list(product([False,True],repeat=4)))
def test_two_required_two_forbidden_truth_table(values):
    assert_report(make_case(values[:2],values[2:]),values[:2],values[2:])

@pytest.mark.parametrize('r,f',[((),()),((True,),()),((False,),()),((),(False,)),((),(True,))])
def test_empty_constraint_sets(r,f):
    assert_report(make_case(r,f),r,f)

@pytest.mark.parametrize('block_both',[False,True])
def test_alternative_paths(block_both):
    # A required delivery survives any authorized path; a forbidden one fails
    # verification if even one path remains. Isolate that condition in one scenario.
    s=make_case((True,),(True,))
    s.bridges.append(Bridge('e2','a','b','br2','#'))
    s.acls.extend([ACLRule('block_first_good','b','br','publish','t/0','deny'),
                   ACLRule('block_first_bad','b','br','publish','t/1','deny')])
    if block_both:
        s.acls.append(ACLRule('block_second_bad','b','br2','publish','t/1','deny'))
    assert_report(s,(True,),(not block_both,))

@pytest.mark.parametrize('kind',['required','forbidden'])
def test_invalid_flow_propagates_error(kind):
    s=make_case((True,),(False,))
    fs=s.required_flows if kind=='required' else s.forbidden_flows
    fs[0]=replace(fs[0],subscriber='absent')
    with pytest.raises(sem.SemanticError,match='Unknown subscriber'):
        verify_scenario(s)

def test_actual_propagation_limit_propagates_error(monkeypatch):
    s=make_case((True,),(False,))
    # Invoke the real worklist with a deliberately small safety bound.
    actual=sem.propagate
    def bounded(scenario,origin,topic):
        return actual(scenario,origin,topic,max_states=1)
    monkeypatch.setattr(sem,'propagate',bounded)
    with pytest.raises(sem.SemanticError,match='State-space safety limit exceeded'):
        verify_scenario(s)

@pytest.mark.parametrize('kind',['required','forbidden'])
def test_invalid_mapped_topic_propagates_error(kind):
    s=make_case((True,),(False,))
    s.bridges=[Bridge('e','a','b','br','#','sport/','')]
    fs=s.required_flows if kind=='required' else s.forbidden_flows
    fs[0]=replace(fs[0],logical_topic_class='sport/')
    with pytest.raises(sem.SemanticError,match='non-empty string'):
        verify_scenario(s)

def repair_case():
    s=make_case((True,),(True,))
    s.repair_sites=[{'id':'b.bridge_acl','broker':'b','kinds':['acl_deny'],
                     'step_kinds':['bridge_publish']}]
    s.repair_costs={'bridge_acl':5}
    return s

def test_solver_accepts_valid_materialized_repair():
    from originrepair.synthesize import solve_exact_repair, materialize_repair
    s=repair_case()
    result=solve_exact_repair(s)
    assert result.status=='sat'
    assert result.verification.specification_holds
    assert_report(materialize_repair(s,result.selected),(True,),(False,))

@pytest.mark.parametrize('fault',['required_lost','forbidden_reachable'])
def test_solver_rejects_fault_injected_materialization(monkeypatch,fault):
    from originrepair import synthesize as syn
    s=repair_case()
    actual=syn.materialize_repair
    def broken(scenario,selected):
        repaired=actual(scenario,selected)
        if fault=='required_lost':
            repaired.acls.append(ACLRule('injected_required_deny','b','br','publish','t/0','deny'))
        else:
            # Remove the selected denial, leaving the original reachable forbidden flow.
            repaired.acls=list(scenario.acls)
        return repaired
    monkeypatch.setattr(syn,'materialize_repair',broken)
    with pytest.raises(AssertionError,match='failed independent semantic verification'):
        syn.solve_exact_repair(s)
