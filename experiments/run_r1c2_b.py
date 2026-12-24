"""R1C2-B: compare exact solvers on reproduced R1C2-A scenarios."""
import json
from collections import Counter
from pathlib import Path
from time import perf_counter
from itertools import combinations
from originrepair.model import scenario_from_dict
from originrepair.synthesize import solve_exact_repair, materialize_repair
from originrepair.baselines import solve_b4_exact_unpruned
from originrepair.verify import verify_scenario


def write(path, value):
    path.write_bytes((json.dumps(value, indent=2, sort_keys=True)+'\n').encode('utf-8'))


def objective(result):
    return (result.weighted_cost, result.edit_count, result.locality_score)


def oracle(scenario, candidates):
    ranks = {str(s['id']): i for i,s in enumerate(scenario.repair_sites)}
    best = None
    for k in range(len(candidates)+1):
        for subset in combinations(candidates,k):
            if verify_scenario(materialize_repair(scenario,subset)).specification_holds:
                key = (sum(c.cost for c in subset), k, sum(ranks[c.site_id] for c in subset))
                if best is None or key < best:
                    best = key
    return best


def run():
    source = Path('results/R1C2/evidence.json')
    out = Path('results/R1C2_B')
    if out.exists():
        raise SystemExit('Output exists; preserve it before rerunning')
    rows = json.loads(source.read_text(encoding='utf-8'))
    assert len(rows)==960 and all(r['passed'] for r in rows)
    cases = [r for r in rows if r['phase'] in ('before','stale','shared_allow')]
    assert len(cases)==480
    assert len({(r['seed'],r['variant'],r['adversaries'],r['phase']) for r in cases})==480
    out.mkdir(parents=True)
    results=[]
    for r in cases:
        s=scenario_from_dict(r['scenario'])
        expected='unsat' if r['phase']=='shared_allow' else 'sat'
        before=verify_scenario(s)
        assert [len(before.required_violations),len(before.forbidden_violations)]==r['actual']
        start=perf_counter(); a=solve_exact_repair(s); ta=perf_counter()-start
        start=perf_counter(); b=solve_b4_exact_unpruned(s); tb=perf_counter()-start
        verified={}
        for name, result in [('proposed',a),('b4',b)]:
            if result.is_sat:
                repaired=materialize_repair(s,result.selected)
                verified[name]=verify_scenario(repaired).to_dict()
        agreement=a.status==b.status==expected and objective(a)==objective(b)
        valid=all(v['specification_holds'] for v in verified.values()) and len(verified)==(2 if expected=='sat' else 0)
        # Exhaustive checks on a deterministic subset, capped at 12 candidates.
        checked=r['seed']==42 and len(b.candidates)<=12
        optimum=oracle(s,b.candidates) if checked else None
        oracle_ok=not checked or optimum==(objective(a) if a.is_sat else None)
        record={k:r[k] for k in ('seed','variant','adversaries','phase')}
        record.update(scenario_hash=s.stable_hash(),expected=expected,proposed=a.to_dict(),b4=b.to_dict(),post_verification=verified,oracle_checked=checked,oracle_optimum=optimum,passed=agreement and valid and oracle_ok,proposed_seconds=ta,b4_seconds=tb)
        results.append(record)
        print(f'{len(results)}/480 {record["phase"]}: {a.status}/{b.status} pass={record["passed"]}',flush=True)
    write(out/'evidence.json',results)
    summary=dict(configurations=len(results),solver_executions=2*len(results),passed=sum(r['passed'] for r in results),statuses=dict(Counter(r['proposed']['status'] for r in results)),oracle_checks=sum(r['oracle_checked'] for r in results),phases=dict(Counter(r['phase'] for r in results)))
    write(out/'summary.json',summary)
    print(json.dumps(summary,indent=2))
    if summary['passed']!=480: raise SystemExit(1)

if __name__=='__main__':
    run()
