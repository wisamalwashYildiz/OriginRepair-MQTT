from originrepair.protected_witness import analyze, check_certificate, raw_witness_oracle, exhaustive_feasibility
from originrepair.protected_witness_mqtt import build, joint_conflict, verify_selected

def test_joint_conflict():
    sites = ["left", "right"]
    r, f = [[[0], [1]]], [[0], [1]]
    a = analyze(sites,r,f)
    assert a["status"] == "unsat" and a["site_margin"] == 0
    assert check_certificate(sites,r,f,a)

def test_relaxed_source():
    sites = ["left", "right", "source"]
    r, f = [[[0], [1]]], [[0,2], [1,2]]
    a = analyze(sites,r,f)
    assert a["status"] == "sat" and a["site_margin"] == 1
    assert 2 in a["selected"]

def test_dominance_and_site_grouping():
    s = ["same","same","other"]
    r,f = [[[0,1],[0],[]]], [[0,1,2]]
    a = analyze(s,r,f)
    assert a["antichain_layers"][-1] == [[]]
    assert a["site_margin"] == 2
    assert raw_witness_oracle(s,r,f) == ("sat",2)

def test_missing_required():
    a=analyze([], [[]], [])
    assert a["status"] == "unsat"
    assert check_certificate([], [[]], [], a)

def test_vacuous_and_unblockable():
    assert analyze([], [], [])["status"] == "sat"
    assert analyze([], [], [[]])["status"] == "unsat"

def test_tamper():
    a=analyze(["x"], [[[]]], [[0]])
    a["antichain_layers"][-1]=[[0]]
    assert not check_certificate(["x"], [[[]]], [[0]], a)

def test_budget_fail_closed():
    try:
        analyze(["x"], [[[],[0]]], [[0]], max_combinations=0)
    except RuntimeError:
        return
    raise AssertionError("budget exhaustion must not return a verdict")

def test_real_joint_and_relaxed():
    for relaxed in [False,True]:
        s=joint_conflict(42,relaxed)
        c,r,f=build(s)
        a=analyze([x[0] for x in c],r,f)
        assert len(r[0])==2 and len(f)==2
        assert a["status"] == ("sat" if relaxed else "unsat")
        assert exhaustive_feasibility(len(c),r,f)==a["status"]
        if relaxed:
            assert verify_selected(s,c,a["selected"])
        else:
            assert all(any(i not in path for path in r[0]) for i in range(len(c)))

def test_redundancy_controls():
    from originrepair.protected_witness_mqtt import redundancy_control
    from itertools import combinations
    for depth in (1,2,3):
        s=redundancy_control(42,depth)
        c,r,f=build(s)
        sites=[x[0] for x in c]
        a=analyze(sites,r,f)
        assert a["site_margin"]==depth
        assert verify_selected(s,c,a["selected"])
        for k in range(depth):
            for removed in combinations(set(sites),k):
                excluded={i for i,v in enumerate(sites) if v in removed}
                assert exhaustive_feasibility(len(sites),
                    [[set(p)-excluded for p in g] for g in r],
                    [set(p)-excluded for p in f])=="sat"
