"""R3C9: bounded independent objective enumeration; no production imports."""
from itertools import combinations
from pathlib import Path
import json,hashlib,csv,io,zipfile,sys
from dataclasses import asdict
from reference import Reference, candidate_superset, canonical_hash
HERE=Path(__file__).resolve().parent
ORDERS={'lex':(0,1,2),'count_first':(1,0,2),'locality_first':(2,0,1)}
def vector(edits):
    return (sum(e.cost for e in edits),len(edits),sum(e.rank for e in edits))
def enumerate_feasible(s):
    cs=candidate_superset(s)
    assert len(cs)<=20
    feasible=[]
    for n in range(len(cs)+1):
        for ed in combinations(cs,n):
            if Reference(s,ed).holds(): feasible.append((vector(ed),ed))
    return cs,feasible
def best_for(feasible,order):
    if not feasible:return None
    return min((v for v,_ in feasible),key=lambda v:tuple(v[i] for i in order))
def encoded(e):
    def clean(x):return ''.join(c if c.isalnum() else '_' for c in x).strip('_')
    return 'deny__'+'__'.join(map(clean,(e.site,e.broker,e.principal,e.op,e.topic)))
def make_case(family,depth,k):
    n=k+1 if family in ('cost_vs_count','count_vs_locality') else 1
    source=k if family not in ('cost_vs_count','count_vs_locality') else 1
    remote={'cost_vs_count':n+1,'cost_vs_locality':k,'count_vs_locality':n,'locality_tie':k,'reversed_rank_tie':k}[family]
    if family=='cost_vs_locality':source=k+1
    bs=[f'B{i}' for i in range(depth+1)]
    sink=bs[-1]; publishers=['good']+[f'bad{i}' for i in range(n)]
    sites=[dict(id='source',broker=bs[0],kinds=['acl_deny'],step_kinds=['publish'],cost=source),
           dict(id='downstream',broker=sink,kinds=['acl_deny'],step_kinds=['bridge_publish'],cost=remote)]
    if family=='reversed_rank_tie':sites.reverse()
    def flow(p,t):return dict(origin=p,subscriber='sub',logical_topic_class=t)
    # Different concrete topics preserve the good flow even when bridge denial
    # aggregates the bad publishers on a shared authenticated bridge principal.
    return dict(brokers=[dict(id=b,default_decision='allow') for b in bs],
        clients=[dict(id=p,home_broker=bs[0],role='publisher') for p in publishers]+[dict(id='sub',home_broker=sink,role='subscriber')],
        bridges=[dict(id=f'e{i}',src=b,dst=bs[i+1],visible_identity=f'bridge{i}',topic_filter='plant/#') for i,b in enumerate(bs[:-1])],
        acls=[],subscriptions=[dict(client='sub',broker=sink,topic_filter='plant/#')],
        required_flows=[flow('good','plant/required')],
        forbidden_flows=[flow(p,'plant/forbidden') for p in publishers[1:]],
        repair_sites=sites,repair_costs={},metadata=dict(case_id=f'{family}_d{depth}_k{k}',family=family,depth=depth,k=k))
def build():
    rows=[]
    for family in ('cost_vs_count','cost_vs_locality','count_vs_locality','locality_tie','reversed_rank_tie'):
        for depth in range(1,4):
            for k in range(1,5):
                s=make_case(family,depth,k); cs,fs=enumerate_feasible(s)
                assert fs and not Reference(s).holds()
                opt={key:best_for(fs,order) for key,order in ORDERS.items()}
                n=k+1
                # Predicted optimum and explicit competing feasible vector derived
                # analytically, before comparing against the independent oracle.
                expected,competitor={
                    'cost_vs_count':((n,n,0),(n+1,1,1)),
                    'cost_vs_locality':((k,1,1),(k+1,1,0)),
                    'count_vs_locality':((n,1,1),(n,n,0)),
                    'locality_tie':((k,1,0),(k,1,1)),
                    'reversed_rank_tie':((k,1,0),(k,1,1)),
                }[family]
                assert opt['lex']==expected and competitor in {v for v,_ in fs}
                if family=='cost_vs_count':assert opt['count_first']==competitor
                if family in ('cost_vs_locality','count_vs_locality'):assert opt['locality_first']==competitor
                minima=tuple(min(v[i] for v,_ in fs) for i in range(3))
                assert tuple(opt[key][i] for i,key in enumerate(ORDERS))==minima
                rows.append(dict(scenario=s,case_id=s['metadata']['case_id'],candidates=[asdict(e) for e in cs],subsets=2**len(cs),feasible_subsets=len(fs),feasible_vectors=sorted(set(v for v,_ in fs)),optima=opt,independent_minima=minima,competing_vector=competitor))
    return rows
def archive_audit(archive):
    z=zipfile.ZipFile(archive); prefix='OriginRepair-MQTT-project/results/FREEZE_v100/evidence/'
    rows=[]
    for tier in ('c2','c3'):
        base=prefix+tier+'/'
        scenarios={canonical_hash(s):s for nm in z.namelist() if nm.startswith(base+'scenarios/') and nm.endswith('.json') for s in [json.loads(z.read(nm))]}
        for r in csv.DictReader(io.StringIO(z.read(base+'scenario_results.csv').decode('utf-8-sig'))):
            s=scenarios[r['scenario_hash']]
            cs,fs=enumerate_feasible(s)
            best=best_for(fs,ORDERS['lex'])
            if r['proposed_status']=='sat':
                ids={encoded(e):e for e in cs};assert len(ids)==len(cs)
                selected=[ids[x] for x in r['proposed_selected'].split(';') if x]
                assert Reference(s,selected).holds()
                actual=vector(selected)
                assert actual[:2]==(int(r['proposed_cost']),int(r['proposed_edits']))
            else:
                assert r['proposed_status']=='unsat' and not r['proposed_selected'];actual=None
            assert actual==best,(r['case_id'],actual,best)
            rows.append(dict(case_id=r['case_id'],tier=tier,scenario_hash=r['scenario_hash'],scenario=s,archived_edit_ids=r['proposed_selected'],archived_objective=actual,reference_objective=best,subsets=2**len(cs)))
    return dict(archive_sha256=hashlib.sha256(Path(archive).read_bytes()).hexdigest(),rows=rows)
if __name__=='__main__':
    rows=build(); a=archive_audit(Path(sys.argv[1]))
    out={'conflict_cases':rows,'archived_small':a}
    (HERE/'reference_results.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
    print('New reference cases:',len(rows),'subsets:',sum(x['subsets'] for x in rows),'feasible subsets:',sum(x['feasible_subsets'] for x in rows))
    print('Archived full objective agreement:',len(a['rows']),'SAT',sum(x['archived_objective'] is not None for x in a['rows']),'subsets',sum(x['subsets'] for x in a['rows']))
