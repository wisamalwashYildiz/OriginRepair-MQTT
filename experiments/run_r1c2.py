"""Deterministic model-level threat boundary campaign; run from project root."""
from dataclasses import replace
from pathlib import Path
import json
from originrepair.generate import make_collision_case
from originrepair.model import ACLRule
from originrepair.verify import verify_scenario


def run():
    rows = []
    for seed in range(42, 52):
        for variant in ('exact_2broker','rewrite_2broker','multihop','wildcard'):
            base = make_collision_case(seed, variant)
            bad = base.forbidden_flows[0]
            client = base.client_map()[bad.origin]
            rule = next(a for a in base.acls if a.principal == bad.origin)
            for n in (1,2,4,8):
                ids = [bad.origin] + [f'{bad.origin}_extra_{i}' for i in range(1,n)]
                s = replace(base, clients=base.clients+[replace(client,id=x) for x in ids[1:]], acls=base.acls+[replace(rule,id=f'extra_{i}',principal=x) for i,x in enumerate(ids[1:])], forbidden_flows=[replace(bad,origin=x) for x in ids])
                denies = [ACLRule(f'r1c2_deny_{i}',client.home_broker,x,'publish',bad.topic,'deny') for i,x in enumerate(ids)]
                repaired = replace(s,acls=s.acls+denies)
                new = f'{bad.origin}_new'
                stale = replace(repaired,clients=repaired.clients+[replace(client,id=new)],acls=repaired.acls+[replace(rule,id='new_allow',principal=new)],forbidden_flows=repaired.forbidden_flows+[replace(bad,origin=new)])
                refreshed = replace(stale,acls=stale.acls+[ACLRule('new_deny',client.home_broker,new,'publish',bad.topic,'deny')])
                shared = replace(repaired,forbidden_flows=repaired.forbidden_flows+[repaired.required_flows[0]])
                blocked = replace(shared,acls=shared.acls+[ACLRule('shared_deny',client.home_broker,shared.required_flows[0].origin,'publish',bad.topic,'deny')])
                for phase,case,expected in [('before',s,(0,n)),('repaired',repaired,(0,0)),('stale',stale,(0,1)),('refreshed',refreshed,(0,0)),('shared_allow',shared,(0,1)),('shared_deny',blocked,(1,0))]:
                    report=verify_scenario(case)
                    actual=(len(report.required_violations),len(report.forbidden_violations))
                    rows.append(dict(seed=seed,variant=variant,adversaries=n,phase=phase,expected=list(expected),actual=list(actual),passed=actual==expected,scenario=case.canonical_dict(),verification=report.to_dict()))
    out=Path('results/R1C2'); out.mkdir(parents=True,exist_ok=True)
    (out/'evidence.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    summary={'evaluations':len(rows),'passed':sum(r['passed'] for r in rows),'phases':{p:sum(r['passed'] for r in rows if r['phase']==p) for p in sorted({r['phase'] for r in rows})}}
    (out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2))
    if not all(r['passed'] for r in rows): raise SystemExit(1)

if __name__=='__main__': run()
