import itertools,unittest
import os,sys
if os.environ.get("R1C5_VENDOR"): sys.path.append(os.environ["R1C5_VENDOR"])
from types import SimpleNamespace as S
from experiments.r1c5_external import weights,encode_cnf,project,maxsat,graph_opt

class EncodingTests(unittest.TestCase):
    def test_lex_scalarization(self):
        costs=[1,1,2,5]; ranks=[3,1,0,2]
        w=weights(costs,ranks)
        choices=[tuple(i for i in range(4) if b[i]) for b in itertools.product([0,1],repeat=4)]
        for a,b in itertools.product(choices,repeat=2):
            def obj(s): return sum(costs[i] for i in s),len(s),sum(ranks[i] for i in s)
            self.assertEqual(obj(a)<obj(b),sum(w[i] for i in a)<sum(w[i] for i in b))
    def test_cnf_against_all_subsets(self):
        for req,forb in [([[{1},{2}]],[[{1,2}]]),([[]],[]),([],[[set()]]),([],[]),([[set()]],[[{1}]])]:
            nv,clauses=encode_cnf(2,req,forb)
            for x in itertools.product([False,True],repeat=2):
                selected={i+1 for i,v in enumerate(x) if v}
                expected=all(any(not h&selected for h in ps) for ps in req) and all(all(h&selected for h in ps) for ps in forb)
                actual=False
                for aux in itertools.product([False,True],repeat=nv-2):
                    v=(False,)+x+aux
                    actual|=all(any(v[abs(l)]==(l>0) for l in c) for c in clauses)
                self.assertEqual(expected,actual)
    def test_graph_projection(self):
        def step(kind,b,p,t,bridge=None,hits=()):
            return S(kind=kind,broker=b,visible_principal=p,topic=t,bridge_id=bridge,hits=hits)
        pub=step("publish","A","origin","a",hits=(1,))
        end=step("deliver","C","subscriber","z",hits=(4,))
        paths=[]
        for k,i in [("x",2),("y",3)]:
            paths.append((pub,step("bridge_read","A",k,"a",k,(i,)),
                step("bridge_publish","C",k,"z",k),end))
        nn,arcs=project(paths,lambda s:s.hits)
        for bits in itertools.product([0,1],repeat=4):
            selected={i+1 for i,v in enumerate(bits) if v}
            reachable={0}
            for _ in range(nn):
                reachable.update(v for u,v,h in arcs if u in reachable and not selected.intersection(h))
            self.assertEqual(1 in reachable,any(not any(selected.intersection(s.hits) for s in path) for path in paths))

class EngineTests(unittest.TestCase):
    def test_real_engines_against_known_optimum(self):
        w=weights([1,2],[1,0])
        self.assertEqual(maxsat(2,[[{1},{2}]],[[{1,2}]],w)[:2],("sat",[1]))
        self.assertEqual(maxsat(2,[[{1}]],[[{1}]],w)[0],"unsat")
        self.assertEqual(maxsat(0,[],[],[])[0],"sat")
        self.assertEqual(graph_opt(2,[(2,[(0,1,(1,)),(0,1,(2,))])],[(2,[(0,1,(1,2))])],w)[:2],("sat",[1]))
        self.assertEqual(graph_opt(2,[(2,[(0,1,(1,))])],[(2,[(0,1,(1,))])],w)[0],"unsat")
        self.assertEqual(graph_opt(0,[],[],[])[0],"sat")
        self.assertEqual(graph_opt(0,[(2,[])],[],[])[0],"unsat")

if __name__=="__main__": unittest.main()
