"""Run from the active project root using its Python. No production files edited."""
import hashlib,json,sys,platform,datetime
from pathlib import Path
from collections import Counter
from experiment import build, enumerate_feasible, best_for, encoded, vector, ORDERS
from reference import Reference
ROOT=Path.cwd()
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
EXPECTED={
 'originrepair/synthesize.py':'aa486944d3d47d13edc895dc7d8c4b6391a33a751ecf7836322c2fb2e1022591',
 'originrepair/mqtt_semantics.py':'49ee7677708ef484f396269fc3420e62d5fce715be54b504298781f27d24e2cf',
 'originrepair/verify.py':'1bb87d3543aa1ce9d2d55b580eec671bcea3e0e8bf690c0ac27cccf9ae1db4ce'}
if not __debug__:raise RuntimeError('Assertions must be enabled')
hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in EXPECTED}
if hashes!=EXPECTED:raise RuntimeError(f'Unexpected source snapshot: {hashes}')
import z3
from originrepair import synthesize as production
from originrepair.model import scenario_from_dict
from dataclasses import asdict
raw=production.Optimize
# Production calls exactly three min objectives. For the priority controls,
# change only their registration order in memory. The normal lex tests call
# the original production Optimize class directly.
def reordered(order):
    class Proxy:
        def __init__(self,*a,**kw):
            self.inner=raw(*a,**kw);self.terms=[]
        def minimize(self,term):
            self.terms.append(term)
        def check(self,*a,**kw):
            assert len(self.terms)==3
            for i in order:self.inner.minimize(self.terms[i])
            return self.inner.check(*a,**kw)
        def __getattr__(self,name):return getattr(self.inner,name)
    return Proxy
def selected_edits(s,cs,result):
    m={(e.site,e.broker,e.principal,e.op,e.topic):e for e in cs}
    edits=[]
    for c in result.selected:
        e=m[(c.site_id,c.broker,c.principal,c.operation,c.topic_filter)]
        assert c.cost==e.cost
        edits.append(e)
    assert len(edits)==len(set(edits))
    assert Reference(s,edits).holds()
    return edits
def main():
    evidence=json.loads((HERE/'reference_results.json').read_text(encoding='utf-8'))
    generated=build()
    assert json.loads(json.dumps(generated))==evidence['conflict_cases']
    ar=[]
    for r in evidence['archived_small']['rows']:
        s=r['scenario'];cs,fs=enumerate_feasible(s)
        best=best_for(fs,ORDERS['lex'])
        m={encoded(e):e for e in cs};assert len(m)==len(cs)
        if r['archived_objective'] is None:
            assert best is None and not r['archived_edit_ids'];actual=None
        else:
            ed=[m[x] for x in r['archived_edit_ids'].split(';') if x]
            assert Reference(s,ed).holds();actual=vector(ed)
        assert actual==best
        assert (list(actual) if actual is not None else None)==r['archived_objective']==r['reference_objective']
        ar.append(dict(case_id=r['case_id'],status='UNSAT' if best is None else 'SAT',objective=best,subsets=2**len(cs)))
    print('PASS: archived 110 full-objective reference comparisons',flush=True)
    records=[]
    for r in generated:
        s=r['scenario'];cs,fs=enumerate_feasible(s)
        for mode in ('pruned','unpruned'):
            for label,order in ORDERS.items():
                try:
                    production.Optimize=raw if label=='lex' else reordered(order)
                    result=production.solve_exact_repair(scenario_from_dict(s),mode=mode)
                finally:
                    production.Optimize=raw
                assert result.status=='sat' and result.verification.specification_holds,(r['case_id'],mode,label,result.status)
                ed=selected_edits(s,cs,result)
                actual=(result.weighted_cost,result.edit_count,result.locality_score)
                assert actual==vector(ed)==r['optima'][label],(r['case_id'],mode,label,actual,r['optima'][label])
                records.append(dict(case_id=r['case_id'],family=s['metadata']['family'],mode=mode,priority=label,actual=actual,reference=r['optima'][label],selected=[asdict(e) for e in ed],production_verified=True,reference_verified=True))
        print('PASS:',r['case_id'],'all 6 comparisons',flush=True)
    assert len(records)==360 and len(ar)==110
    assert hashes=={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in EXPECTED}
    report=dict(created=datetime.datetime.now().isoformat(),python=sys.version,z3=z3.get_version_string(),platform=platform.platform(),source_sha256=hashes,reference_file_sha256=hashlib.sha256((HERE/'reference_results.json').read_bytes()).hexdigest(),archive_sha256=evidence['archived_small']['archive_sha256'],archived=ar,conflict_cases=generated,solver_checks=records,summary=dict(archived_checks=len(ar),archived_sat=sum(x['status']=='SAT' for x in ar),archived_subsets=sum(x['subsets'] for x in ar),new_cases=len(generated),new_subsets=sum(x['subsets'] for x in generated),new_feasible_subsets=sum(x['feasible_subsets'] for x in generated),checks_per_priority=dict(Counter(x['priority'] for x in records)),solver_checks=len(records),production_verified=len(records),reference_verified=len(records)))
    out=ROOT/'results'/'R3C9'/'objective_validation.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('w',encoding='utf-8') as f:json.dump(report,f,indent=2)
    print('R3C9 completed:',json.dumps(report['summary']),flush=True)
    print('Report:',out,flush=True)
if __name__=='__main__':main()
