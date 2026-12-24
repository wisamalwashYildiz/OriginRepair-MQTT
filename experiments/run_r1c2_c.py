"""Controlled real-broker replay of R1C2-A/B-derived scenarios."""
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from originrepair.model import ACLRule, scenario_from_dict
from originrepair.synthesize import solve_exact_repair, materialize_repair
from originrepair.verify import verify_scenario
from originrepair.mosquitto_adapter import locate_mosquitto, validate_replay_subset, replay_scenario


def write(path, value):
    path.write_bytes((json.dumps(value, indent=2, sort_keys=True)+'\n').encode('utf-8'))


def adapt(s):
    # Adapter requires bridge ACLs matching the configured bridge filter exactly.
    # Add these allows; claims are restricted to the declared concrete flows.
    rules = [ACLRule(f'c_bridge_{i}_{op}', broker, b.visible_identity, op, prefix+b.topic_filter, 'allow')
             for i,b in enumerate(s.bridges)
             for broker,op,prefix in [(b.src,'subscribe',b.local_prefix),(b.dst,'publish',b.remote_prefix)]]
    good = s.required_flows[0]
    client = s.client_map()[good.origin]
    control = replace(good, origin='r1c2_positive_control')
    return replace(s, clients=s.clients+[replace(client,id=control.origin)],
                   acls=s.acls+rules+[ACLRule('c_positive_control',client.home_broker,control.origin,'publish',good.topic,'allow')],
                   required_flows=s.required_flows+[control])


def repair(s):
    result=solve_exact_repair(s)
    if not result.is_sat: raise RuntimeError('Expected feasible synthesis')
    fixed=materialize_repair(s,result.selected)
    if not verify_scenario(fixed).specification_holds: raise RuntimeError('Repair verification failed')
    return fixed,result.to_dict()


def cases(rows):
    groups={}
    for r in rows:
        if r['seed']==42:
            groups.setdefault((r['variant'],r['adversaries']),{})[r['phase']]=r
    assert len(groups)==16
    for (variant,n), group in sorted(groups.items()):
        before=adapt(scenario_from_dict(group['before']['scenario']))
        fixed,sol=repair(before)
        old_stale=scenario_from_dict(group['stale']['scenario'])
        ids={c.id for c in fixed.clients}
        added=[c for c in old_stale.clients if c.id not in ids]
        assert len(added)==1
        new=added[0].id
        stale=replace(fixed,clients=fixed.clients+added,acls=fixed.acls+[a for a in old_stale.acls if a.principal==new],forbidden_flows=fixed.forbidden_flows+[f for f in old_stale.forbidden_flows if f.origin==new])
        refreshed,sol2=repair(stale)
        good=before.required_flows[0]
        shared=replace(fixed,forbidden_flows=fixed.forbidden_flows+[good])
        # Replay the same authenticated principal in separate sessions. In the deny
        # phase reclassify the original required probe as a blocked probe; the
        # separate control remains required and traverses the same bridge path.
        denied=replace(shared,required_flows=[f for f in shared.required_flows if f!=good],acls=shared.acls+[ACLRule('c_shared_deny',before.client_map()[good.origin].home_broker,good.origin,'publish',good.topic,'deny')])
        for phase,s,expected,solution in [('before',before,n,None),('repaired',fixed,0,sol),('stale',stale,1,None),('refreshed',refreshed,0,sol2),('shared_allow',shared,1,None),('shared_deny',denied,0,None)]:
            validate_replay_subset(s)
            v=verify_scenario(s)
            assert len(v.required_violations)==0 and len(v.forbidden_violations)==expected,(variant,n,phase)
            yield variant,n,phase,s,expected,solution


def run():
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('--preflight',action='store_true'); args=p.parse_args()
    rows=json.loads(Path('results/R1C2/evidence.json').read_text(encoding='utf-8'))
    assert len(rows)==960 and all(r['passed'] for r in rows)
    tools=locate_mosquitto(); plan=list(cases(rows)); assert len(plan)==96
    assert sum(len(s.required_flows)+len(s.forbidden_flows) for _,_,_,s,_,_ in plan)==600
    print('PREFLIGHT PASS: 96 deployments, 600 probes; Mosquitto',tools.version,flush=True)
    if args.preflight: return
    out=Path('results/R1C2_C'); out.mkdir(parents=True,exist_ok=False)
    records=[]
    for variant,n,phase,s,expected,solution in plan:
        name=f'{variant}_{n}_{phase}'; folder=out/'deployments'/name; folder.mkdir(parents=True)
        write(folder/'scenario.json',s.canonical_dict())
        decisions,bundle=replay_scenario(s,tools,folder,deployment_id=name,phase=phase,timeout_s=3.0)
        assert len(decisions)==len(s.required_flows)+len(s.forbidden_flows)
        observed=sum(d.observed_delivered for d in decisions if d.flow_class=='forbidden')
        passed=all(d.agreement and d.infrastructure_ready for d in decisions) and observed==expected
        record=dict(deployment=name,variant=variant,adversaries=n,phase=phase,expected_forbidden_delivered=expected,observed_forbidden_delivered=observed,passed=passed,solution=solution,decisions=[d.to_dict() for d in decisions],bundle=bundle)
        records.append(record); write(out/'evidence.json',records)
        print(f'{len(records)}/96 {name}: pass={passed}',flush=True)
        if not passed: raise RuntimeError('Unexpected replay outcome; evidence preserved')
    summary=dict(deployments=len(records),passed=sum(r['passed'] for r in records),probes=sum(len(r['decisions']) for r in records),agreements=sum(d['agreement'] for r in records for d in r['decisions']),phases=dict(Counter(r['phase'] for r in records)),mosquitto_version=tools.version,timeout_s=3.0)
    write(out/'summary.json',summary); print(json.dumps(summary,indent=2))

if __name__=='__main__': run()
