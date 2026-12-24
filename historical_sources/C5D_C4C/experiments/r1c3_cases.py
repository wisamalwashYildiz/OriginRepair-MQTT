"""Predeclared R1C3/R3C8 cases; additive, no changes to frozen code."""
from __future__ import annotations
from dataclasses import dataclass
from random import Random
from originrepair.model import ACLRule, Bridge, Broker, Client, Flow, Scenario, Subscription

@dataclass(frozen=True)
class Profile:
    name: str
    brokers: int
    layers: int
    pairs: int

SYNTHETIC = (Profile("n16_chain",16,0,8), Profile("n16_paths64",16,6,8),
             Profile("n32_chain",32,0,8), Profile("n32_paths64",32,6,8),
             Profile("n32_paths256",32,8,8), Profile("n32_paths512",32,9,8),
             Profile("n32_paths256_more_policy",32,8,16))
MODES = ("collision", "separable", "restricted_collision", "restricted_separable", "expensive_source")
SEEDS = (42,43,44)
REAL = (*tuple(Profile(f"real_n{n}",n,0,2) for n in (8,12,16)),
        Profile("real_n8_paths4",8,2,2), Profile("real_n16_paths8",16,3,2))

def topology(p):
    # Two nodes per branch layer; all adjacent layers fully linked.
    if p.brokers < 2*p.layers+2:
        raise ValueError("Insufficient brokers")
    groups = [[0]]
    at = 1
    for _ in range(p.layers):
        groups.append([at,at+1]); at += 2
    groups += [[i] for i in range(at,p.brokers)]
    return [(u,v) for a,b in zip(groups,groups[1:]) for u in a for v in b]

def count_paths(n, edges):
    counts = [0]*n; counts[0] = 1
    for u in range(n):
        for a,b in edges:
            if a == u:
                assert a < b
                counts[b] += counts[a]
    return counts[-1]

def make_case(p,mode,seed):
    assert mode in MODES
    rng = Random(seed)
    tag = f"{p.name}_{mode}_{seed}"
    names = [f"B{i:02d}" for i in range(p.brokers)]
    edges = topology(p)
    npaths = count_paths(p.brokers,edges)
    assert npaths == 2**p.layers
    brokers = [Broker(b,"deny") for b in names]
    clients, bridges, acls, subs, required, forbidden = [],[],[],[],[],[]
    def allow(broker,principal,op,flt):
        acls.append(ACLRule(f"a{len(acls):05d}",broker,principal,op,flt,"allow"))
    for i,(u,v) in enumerate(edges):
        br = Bridge(f"br{i:03d}",names[u],names[v],f"bridge{i:03d}","scale/#")
        bridges.append(br)
        allow(br.src,br.visible_identity,"subscribe","scale/#")
        allow(br.dst,br.visible_identity,"publish","scale/#")
    # Two overlapping subscriber populations have overlapping topic coverage.
    for j in range(2):
        sub = f"s{j}"
        clients.append(Client(sub,names[-1],"subscriber","protected"))
        subs.append(Subscription(sub,names[-1],"scale/#"))
        allow(names[-1],sub,"subscribe","scale/#")
    for i in range(p.pairs):
        good,bad = f"g{i:03d}",f"b{i:03d}"
        tgood = f"scale/{tag}/required/{i}"
        tbad = tgood if mode in ("collision","restricted_collision") else f"scale/{tag}/forbidden/{i}"
        for user,t,domain in ((good,tgood,"trusted"),(bad,tbad,"untrusted")):
            clients.append(Client(user,names[0],"publisher",domain))
            allow(names[0],user,"publish",t)
        # Both subscribers must be considered for each publisher.
        for j in range(2):
            required.append(Flow(good,f"s{j}",tgood))
            forbidden.append(Flow(bad,f"s{j}",tbad))
    sites = []
    if not mode.startswith("restricted"):
        sites.append(dict(id=f"{names[0]}.publisher_acl",broker=names[0],kinds=["acl_deny"],step_kinds=["publish"],cost=12 if mode=="expensive_source" else 1))
    for b in names[1:]:
        sites.append(dict(id=f"{b}.bridge_acl",broker=b,kinds=["acl_deny"],step_kinds=["bridge_publish"],cost=rng.randint(2,6)))
    rng.shuffle(acls)
    return Scenario(brokers,clients,bridges,acls,subs,required,forbidden,sites,
                    {"local_acl":1,"bridge_acl":5},
                    {"campaign":"R1C3","case_id":tag,"profile":p.name,"mode":mode,"seed":seed,
                     "brokers":p.brokers,"edges":len(edges),"publishers":2*p.pairs,"subscribers":2,
                     "independent_paths_per_flow":npaths,"expected_status":"unsat" if mode=="restricted_collision" else "sat"})
