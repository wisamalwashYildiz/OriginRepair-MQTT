"""Independent path-incidence adapter for the existing MQTT semantic kernel."""
from dataclasses import replace
from .model import ACLRule, Flow
from .mqtt_semantics import enumerate_delivery_paths
from .verify import verify_scenario
from .generate import make_c3_parallel_paths

def operation(step):
    if step.kind in ("publish", "bridge_publish"):
        return "publish"
    if step.kind in ("bridge_read", "deliver"):
        return "subscribe"
    raise ValueError("unknown step kind")

def obs(step):
    return step.broker, step.visible_principal, operation(step), step.topic

def _site_kinds(site):
    if site.get("step_kinds"):
        return set(site["step_kinds"])
    sid = str(site["id"]).lower()
    if "publisher" in sid:
        return {"publish"}
    if "subscriber" in sid:
        return {"deliver"}
    if "bridge" in sid:
        return {"bridge_read", "bridge_publish"}
    return {"publish", "bridge_read", "bridge_publish", "deliver"}

def build(scenario):
    """Candidates keyed by full structural tuple, not sanitized string IDs."""
    req = [enumerate_delivery_paths(scenario, f) for f in scenario.required_flows]
    forb_groups = [enumerate_delivery_paths(scenario, f) for f in scenario.forbidden_flows]
    forb = [p for group in forb_groups for p in group]
    sites = scenario.repair_sites
    if len({s["id"] for s in sites}) != len(sites):
        raise ValueError("duplicate repair-site identifiers")
    candidates = sorted({
        (site["id"], *obs(step))
        for path in forb for step in path for site in sites
        if site.get("broker") == step.broker and step.kind in _site_kinds(site)
        and (not site.get("kinds") or "acl_deny" in site["kinds"])
    })
    def blockers(path):
        observed = {obs(step) for step in path}
        return sorted(i for i, c in enumerate(candidates) if c[1:] in observed)
    return candidates, [[blockers(p) for p in g] for g in req], [blockers(p) for p in forb]

def verify_selected(scenario, candidates, selected):
    rules = list(scenario.acls)
    ids = {x.id for x in rules}
    for i in selected:
        _, broker, principal, op, topic = candidates[i]
        rid = f"r1c1_a_deny_{i}"
        while rid in ids:
            rid += "_"
        ids.add(rid)
        rules.append(ACLRule(rid, broker, principal, op, topic, "deny"))
    return verify_scenario(replace(scenario, acls=rules)).specification_holds

def joint_conflict(seed, relaxed=False):
    """Two branches, same topic, distinct publishers; each sink deny
    preserves one required path but both are needed to cut forbidden traffic.
    Relaxed counterpart permits a publisher-specific source deny.
    """
    s = make_c3_parallel_paths(seed)
    r, f = s.required_flows[0], s.forbidden_flows[0]
    # Both origins now publish on the same topic. Existing source ACLs
    # allowed different prefixes, so explicitly authorize the forbidden
    # source principal for the required topic.
    rules = [*s.acls, ACLRule("r1c1_shared_topic", "B0", f.origin,
                            "publish", r.topic, "allow")]
    sites = list(s.repair_sites)
    if relaxed:
        sites = [{"id": "B0.publisher_acl", "broker": "B0",
                  "step_kinds": ["publish"], "kinds": ["acl_deny"], "cost": 1}, *sites]
    return replace(s, acls=rules, forbidden_flows=[Flow(f.origin, f.subscriber, r.topic)],
                   repair_sites=sites, metadata={"family": "joint_conflict_relaxed" if relaxed
                   else "joint_conflict", "seed": seed, "expected_status": "sat" if relaxed else "unsat"})

def redundancy_control(seed, depth):
    """Distinct topics: 1, 2 or 3 available sites on every forbidden path.
    The depth-2 case adds two branch-local sites; depth-3 also adds source.
    """
    s=make_c3_parallel_paths(seed)
    if depth not in (1,2,3):
        raise ValueError("invalid depth")
    sites=list(s.repair_sites)
    if depth>=2:
        sites += [{"id": f"{b}.bridge_acl", "broker": b, "step_kinds":["bridge_publish"],
                   "kinds":["acl_deny"], "cost":1} for b in ("B1","B2")]
    if depth>=3:
        sites += [{"id":"B0.publisher_acl","broker":"B0","step_kinds":["publish"],
                   "kinds":["acl_deny"],"cost":1}]
    return replace(s, repair_sites=sites, metadata={"family":f"redundancy_{depth}",
                   "seed":seed,"expected_status":"sat","expected_margin":depth})
