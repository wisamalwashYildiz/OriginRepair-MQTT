"""Independent reference for the declared static MQTT subset.
Standard library only; no imports from originrepair, solver libraries, or adapter.
Input: raw JSON dictionaries. Evaluation: finite graph reachability with direct ACL
checks; optimization: exhaustive structural deny subsets with independent replay.
"""
import re
from functools import lru_cache
from collections import defaultdict, deque
from itertools import combinations
from dataclasses import dataclass
import hashlib,json

@lru_cache(maxsize=65536)
def matcher(pattern):
    if not pattern or '\0' in pattern:raise ValueError('invalid filter')
    levels=pattern.split('/')
    if any(('+' in x and x!='+') or ('#' in x and (x!='#' or i!=len(levels)-1)) for i,x in enumerate(levels)):
        raise ValueError('invalid wildcard')
    def part(x):return '[^/]*' if x=='+' else re.escape(x)
    if levels==['#']: body='.*'
    elif levels[-1]=='#':body='/'.join(map(part,levels[:-1]))+'(?:/.*)?'
    else:body='/'.join(map(part,levels))
    return re.compile(body, re.DOTALL)

def matches(pattern,topic):
    if not topic or any(c in topic for c in '\0+#'):raise ValueError('invalid topic')
    if topic.startswith('$') and pattern[0] in '+#':return False
    return matcher(pattern).fullmatch(topic) is not None

@dataclass(frozen=True,order=True)
class Edit:
    site:str
    broker:str
    principal:str
    op:str
    topic:str
    cost:int
    rank:int

class Reference:
    def __init__(self,s,edits=()):
        self.s=s
        self.brokers={b['id']:b for b in s['brokers']}
        self.clients={c['id']:c for c in s['clients']}
        self.rules=defaultdict(list)
        self.bridges=defaultdict(list)
        self.subs=defaultdict(list)
        for a in s['acls']:
            self.rules[a['broker'],a['principal']].append((a['operation'],a['topic_filter'],a['decision']))
        for b in s['bridges']:self.bridges[b['src']].append(b)
        for sub in s['subscriptions']:self.subs[sub['client'],sub['broker']].append(sub['topic_filter'])
        for e in edits:self.rules[e.broker,e.principal].append((e.op,e.topic,'deny'))
        self.auth=lru_cache(maxsize=None)(self._auth)
    def _auth(self,b,p,op,t):
        rules=self.rules[b,p]+(self.rules[b,'*'] if p!='*' else [])
        decisions={d for o,pat,d in rules if o in (op,'both') and matches(pat,t)}
        if 'deny' in decisions:return False
        if 'allow' in decisions:return True
        return self.brokers[b].get('default_decision','deny')=='allow'
    def reach(self,flow,collect=False):
        # State only tracks broker, visible publisher, current topic:
        # original publisher is fixed for a single flow invocation.
        p=flow['origin']; target=flow['subscriber']; t=flow['logical_topic_class']
        start=(self.clients[p]['home_broker'],p,t)
        sink=self.clients[target]['home_broker']
        if not self.auth(start[0],p,'publish',t):return set(),set()
        obs={(start[0],p,'publish',t,'publish')}
        q=deque([start]); seen={start}; delivered=set()
        while q:
            b,principal,t=q.popleft()
            if b==sink and any(matches(f,t) for f in self.subs[target,b]) and self.auth(b,target,'subscribe',t):
                delivered.add(t);obs.add((b,target,'subscribe',t,'deliver'))
            for edge in self.bridges[b]:
                l=edge.get('local_prefix','');r=edge.get('remote_prefix','');v=edge['visible_identity']
                if not matches(l+edge['topic_filter'],t) or not self.auth(b,v,'subscribe',t):continue
                mapped=r+t.removeprefix(l)
                if not mapped or any(c in mapped for c in '\0+#'):raise ValueError('invalid mapped topic')
                d=edge['dst']
                if not self.auth(d,v,'publish',mapped):continue
                obs.add((b,v,'subscribe',t,'bridge_read'));obs.add((d,v,'publish',mapped,'bridge_publish'))
                state=(d,v,mapped)
                if state not in seen:
                    seen.add(state);q.append(state)
                    if len(seen)>100000:raise RuntimeError('reference reachability guard')
        return delivered,obs if collect else set()
    def holds(self):
        return all(self.reach(f)[0] for f in self.s['required_flows']) and not any(self.reach(f)[0] for f in self.s['forbidden_flows'])

def cost(s,site):
    if 'cost' in site:return int(site['cost'])
    if 'cost_class' in site:return int(s['repair_costs'][site['cost_class']])
    # Archived C2/C3 sites declare only publisher or bridge ACL sites.
    step_kinds=set(site['step_kinds'])
    if step_kinds=={'publish'}:return int(s['repair_costs'].get('local_acl',1))
    if step_kinds=={'bridge_publish'}:return int(s['repair_costs'].get('bridge_acl',5))
    raise ValueError('unsupported implicit cost')

def candidate_superset(s):
    # All reachable allowed observations, including non-delivering branches.
    # Any candidate outside all successful walks cannot improve reachability;
    # positive costs ensure such extra edits cannot improve the minimum.
    ref=Reference(s);obs=set()
    for f in s['required_flows']+s['forbidden_flows']:
        obs.update(ref.reach(f,True)[1])
    result=set()
    for rank,site in enumerate(s['repair_sites']):
        if 'acl_deny' not in site['kinds']:continue
        c=cost(s,site)
        if c<=0:raise ValueError('requires positive costs')
        for b,p,op,t,k in obs:
            if b==site['broker'] and k in site['step_kinds']:
                result.add(Edit(site['id'],b,p,op,t,c,rank))
    return sorted(result)

def optimize(s):
    candidates=candidate_superset(s)
    if len(candidates)>20:raise RuntimeError('exhaustive guard')
    best=None; checked=0
    for n in range(len(candidates)+1):
        for edits in combinations(candidates,n):
            checked+=1
            if Reference(s,edits).holds():
                objective=(sum(e.cost for e in edits),n,sum(e.rank for e in edits))
                if best is None or objective<best:best=objective
    return best,candidates,checked

def canonical_hash(s):
    # Frozen canonical dictionaries are already in canonical list order.
    return hashlib.sha256(json.dumps(s,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
