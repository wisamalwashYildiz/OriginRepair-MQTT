from originrepair.structural_optimum import exact_search, exhaustive_objective, reduce_problem, check_reductions

def _check(w,r,f,expected):
    for m in ("none","baseline","equivalent","full"):
        a=exact_search(w,r,f,mode=m)
        assert a["objective"]==expected
    assert exhaustive_objective(w,r,f)==expected

def test_equivalent_cost():
    _check([(2,0),(1,8)],[[[]]],[[0,1]],[1,1,8])

def test_equivalent_rank():
    _check([(1,4),(1,2)],[],[[0,1]],[1,1,2])

def test_asymmetric_dominance():
    w=[(1,0),(1,1),(2,0)]
    r=[[[0],[2]]]; f=[[0,1],[1,2]]
    _check(w,r,f,[1,1,1])
    a=exact_search(w,r,f)
    assert any(x["reason"]=="asymmetric_dominance" for x in a["reductions"])

def test_not_dominated_when_rank_worse():
    w=[(1,1),(1,9),(1,0)]
    r=[]; f=[[0,1],[1,2]]
    _check(w,r,f,[1,1,9])

def test_joint_conflict():
    _check([(1,0),(1,1)],[[[0],[1]]],[[0],[1]],None)

def test_zero_cost_and_count_tiebreak():
    _check([(0,2),(0,0),(0,1)],[],[[0,1],[0,2]],[0,1,2])

def test_no_paths():
    _check([], [[]],[],None)
    _check([],[],[],[0,0,0])
    _check([],[],[[]],None)

def test_subsumption():
    w=[(1,0),(1,1),(1,2)]
    r=[[[0],[0,2],[]]]; f=[[0,1],[0,1,2],[2]]
    a=exact_search(w,r,f)
    assert a["paths_after"]<a["paths_before"]
    assert a["objective"]==exhaustive_objective(w,r,f)

def test_invalid_certificate():
    w=[(1,0),(2,0)];r=[];f=[[0,1]]
    active,rr,ff,log=reduce_problem(w,r,f)
    assert check_reductions(w,r,f,active,rr,ff,log,"full")
    bad=[{"remove":0,"replace":1,"reason":"equivalent"}]
    assert not check_reductions(w,r,f,{1},(),(frozenset({1}),),bad,"full")

def test_budget():
    try: exact_search([(1,0)],[],[[0]],max_nodes=0)
    except RuntimeError: return
    raise AssertionError("budget failure must not be reported as UNSAT")
