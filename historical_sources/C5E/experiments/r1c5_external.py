"""External-engine adaptations for a common deny-only MQTT repair problem.

The path bank, legal edits, pruning, and independent verifier are shared.
RC2 implements a weighted partial MaxSAT adaptation (not native IAMPERE).
CP-SAT implements a graph flow/cut adaptation (not native NEAt).
"""
from collections import defaultdict

def weights(costs, ranks):
    n = len(costs)
    assert n == len(ranks) and all(c >= 0 for c in costs) and all(r >= 0 for r in ranks)
    l = sum(ranks)
    b = l + 1
    a = n*b + l + 1
    return [c*a+b+r for c,r in zip(costs,ranks)]

def encode_cnf(n, required, forbidden):
    """1-based candidate literals; append private surviving-path selectors."""
    hard = []
    k = n
    for paths in forbidden:
        hard.extend(sorted(hits) for hits in paths)
    for paths in required:
        selectors = []
        for hits in paths:
            k += 1
            selectors.append(k)
            hard.extend([-k,-x] for x in sorted(hits))
        hard.append(selectors)
    return k, hard

def project(paths, blockers):
    """Per-flow state graph; parallel arcs retain distinct blocker sets."""
    source, sink = 0, 1
    nodes = {}
    arcs = set()
    def state(step):
        key = (step.broker,step.visible_principal,step.topic)
        if key not in nodes:
            nodes[key] = len(nodes)+2
        return nodes[key]
    def arc(u,v,steps):
        hits = frozenset(x for s in steps for x in blockers(s))
        arcs.add((u,v,tuple(sorted(hits))))
    for path in paths:
        assert len(path)>=2 and path[0].kind=="publish" and path[-1].kind=="deliver"
        assert (len(path)-2)%2==0
        prev = state(path[0])
        arc(source,prev,path[:1])
        for i in range(1,len(path)-1,2):
            read,write = path[i:i+2]
            assert read.kind=="bridge_read" and write.kind=="bridge_publish"
            assert read.bridge_id==write.bridge_id
            nxt = state(write)
            arc(prev,nxt,(read,write))
            prev = nxt
        arc(prev,sink,path[-1:])
    return len(nodes)+2, sorted(arcs)

def maxsat(n, required, forbidden, w):
    from pysat.formula import WCNF
    from pysat.examples.rc2 import RC2
    nv, hard = encode_cnf(n,required,forbidden)
    stats = dict(encoding_variables=nv,encoding_hard_constraints=len(hard),encoding_soft_constraints=n)
    if any(not clause for clause in hard):
        return "unsat", [], stats
    if n==0:
        return "sat", [], stats
    formula = WCNF()
    for clause in hard:
        formula.append(clause)
    for i,weight in enumerate(w,1):
        formula.append([-i],weight=weight)
    with RC2(formula,solver="g3") as engine:
        model = engine.compute()
        if model is None:
            return "unsat", [], stats
        selected = sorted(lit for lit in model if 0<lit<=n)
        assert engine.cost == sum(w[i-1] for i in selected)
        stats["scalar_objective"] = engine.cost
        return "sat", selected, stats

def graph_opt(n, required, forbidden, w):
    from ortools.sat.python import cp_model
    if sum(w)>=2**62:
        raise OverflowError("CP-SAT objective exceeds conservative int64 bound")
    m=cp_model.CpModel()
    x={i:m.new_bool_var(f"x{i}") for i in range(1,n+1)}
    for j,(nn,arcs) in enumerate(required):
        incoming=defaultdict(list); outgoing=defaultdict(list)
        for k,(u,v,hits) in enumerate(arcs):
            y=m.new_bool_var(f"r{j}a{k}")
            outgoing[u].append(y); incoming[v].append(y)
            for i in hits:
                m.add(y+x[i]<=1)
        for v in range(nn):
            m.add(sum(outgoing[v])-sum(incoming[v])==(1 if v==0 else -1 if v==1 else 0))
    for j,(nn,arcs) in enumerate(forbidden):
        z=[m.new_bool_var(f"f{j}v{i}") for i in range(nn)]
        m.add(z[0]==1); m.add(z[1]==0)
        for u,v,hits in arcs:
            m.add(z[u]-z[v]<=sum(x[i] for i in hits))
    m.minimize(sum(w[i-1]*x[i] for i in x))
    engine=cp_model.CpSolver()
    engine.parameters.num_search_workers=1
    engine.parameters.random_seed=42
    engine.parameters.max_time_in_seconds=150.0
    status=engine.solve(m)
    stats=dict(encoding_variables=len(m.proto.variables),encoding_hard_constraints=len(m.proto.constraints),
               graph_nodes=sum(nn for nn,_ in required+forbidden),
               graph_arcs=sum(len(arcs) for _,arcs in required+forbidden),backend_status=engine.status_name(status))
    if status==cp_model.INFEASIBLE:
        return "unsat",[],stats
    if status!=cp_model.OPTIMAL:
        return "unproven",[],stats
    selected=[i for i in x if engine.value(x[i])]
    stats["scalar_objective"]=sum(w[i-1] for i in selected)
    return "sat",selected,stats

def solve_external(scenario,engine,mode):
    from originrepair.synthesize import (_path_bank,_generate_candidates_from_bank,
        _prune_preservation_infeasible_candidates,materialize_repair)
    from originrepair.verify import verify_scenario
    from originrepair.distinguish import operation_for_step
    bank,counts=_path_bank(scenario)
    raw=_generate_candidates_from_bank(scenario,bank,mode=mode)
    candidates,pruned=_prune_preservation_infeasible_candidates(scenario,raw,bank) if mode=="pruned" else (raw,[])
    ids=[c.id for c in candidates]
    if len(ids)!=len(set(ids)):
        raise ValueError("Candidate IDs not unique")
    sites={str(s["id"]):i for i,s in enumerate(scenario.repair_sites)}
    ranks=[sites[c.site_id] for c in candidates]
    w=weights([c.cost for c in candidates],ranks)
    index=defaultdict(list)
    for i,c in enumerate(candidates,1):
        index[c.broker,c.principal,c.operation,c.topic_filter].append(i)
    def blockers(step):
        return index.get((step.broker,step.visible_principal,operation_for_step(step),step.topic),())
    def convert(flows):
        if engine=="RC2":
            return [[{i for step in p for i in blockers(step)} for p in bank[f.key()]] for f in flows]
        return [project(bank[f.key()],blockers) for f in flows]
    req,forb=convert(scenario.required_flows),convert(scenario.forbidden_flows)
    status,chosen,stats=(maxsat if engine=="RC2" else graph_opt)(len(candidates),req,forb,w)
    selected=[candidates[i-1] for i in chosen]
    verified=None
    if status=="sat":
        verified=verify_scenario(materialize_repair(scenario,selected))
    return dict(status=status,weighted_cost=sum(c.cost for c in selected) if status=="sat" else None,
        edit_count=len(selected) if status=="sat" else None,
        locality_score=sum(ranks[i-1] for i in chosen) if status=="sat" else None,
        verification=verified.to_dict() if verified else None,
        independent_verification=bool(verified and verified.specification_holds),
        candidate_count=len(candidates),generated_candidate_count=len(raw),pruned_candidate_count=len(pruned),
        candidate_ids=ids,selected=[c.to_dict() for c in selected],
        path_counts=counts,**stats)
