"""Global deny-only feasibility and fixed-witness site margin.

No SMT solver is used here. Each path is represented by a set of candidate
indices that block it. Site labels group candidates by predeclared repair site.
"""
from itertools import product

def _ordered(sets):
    return sorted(set(sets), key=lambda x: (len(x), tuple(sorted(x))))

def _minimal(sets):
    result = []
    for s in _ordered(sets):
        if not any(t <= s for t in result):
            result.append(s)
    return result

def _inputs(sites, required, forbidden):
    sites = tuple(sites)
    n = len(sites)
    required = tuple(tuple(frozenset(p) for p in group) for group in required)
    forbidden = tuple(frozenset(p) for p in forbidden)
    for p in [p for group in required for p in group] + list(forbidden):
        if any(not isinstance(i, int) or i < 0 or i >= n for i in p):
            raise ValueError("invalid candidate index")
    return sites, required, forbidden

def _margin(sites, forbidden, protected):
    if not forbidden:
        return None  # vacuous: no baseline-reachable forbidden path
    return min(len({sites[i] for i in p - protected}) for p in forbidden)

def analyze(sites, required, forbidden, *, max_combinations=1_000_000):
    """Exact protected-witness antichain; errors on budget exhaustion.

    The protected set is the union of blockers of one witness per required
    flow. Inclusion-minimal unions dominate supersets for feasibility and
    fixed-witness site margin. The SAT witness selects all unprotected
    candidates (not a minimum-cost repair).
    """
    sites, required, forbidden = _inputs(sites, required, forbidden)
    frontier = [frozenset()]
    layers = [[[]]]
    considered = 0
    for group in required:
        paths = _minimal(group)
        considered += len(frontier) * len(paths)
        if considered > max_combinations:
            raise RuntimeError("antichain expansion limit; no verdict")
        frontier = _minimal(a | p for a in frontier for p in paths)
        layers.append([sorted(x) for x in frontier])
    if not frontier:
        status, margin, protected = "unsat", None, None
    elif not forbidden:
        status, margin, protected = "sat", None, frontier[0]
    else:
        protected = min(frontier, key=lambda x: (
            -_margin(sites, forbidden, x), len(x), tuple(sorted(x))))
        margin = _margin(sites, forbidden, protected)
        status = "sat" if margin > 0 else "unsat"
    selected = []
    if status == "sat" and forbidden:
        selected = sorted(set(range(len(sites))) - protected)
    return {"status": status, "site_margin": margin,
            "protected": None if protected is None else sorted(protected),
            "selected": selected, "antichain_layers": layers,
            "expanded_unions": considered,
            "raw_witness_combinations": _product_size(required)}

def _product_size(required):
    n = 1
    for group in required:
        n *= len(group)
    return n

def raw_witness_oracle(sites, required, forbidden, *, limit=1_000_000):
    """Independent small-case oracle: no antichain pruning."""
    sites, required, forbidden = _inputs(sites, required, forbidden)
    if _product_size(required) > limit:
        raise RuntimeError("raw witness oracle limit")
    scores = []
    for witnesses in product(*required):
        protected = frozenset().union(*witnesses)
        if not forbidden:
            return "sat", None
        scores.append(min(len(set(sites[i] for i in f if i not in protected))
                          for f in forbidden))
    if not scores:
        return "unsat", None
    margin = max(scores)
    return ("sat" if margin else "unsat"), margin

def exhaustive_feasibility(n, required, forbidden, *, limit=16):
    """Independent edit-subset oracle; does not enumerate witness unions."""
    if n > limit:
        raise RuntimeError("edit-subset oracle limit")
    req = [[set(p) for p in group] for group in required]
    forb = [set(p) for p in forbidden]
    for mask in range(1 << n):
        denied = {i for i in range(n) if mask & (1 << i)}
        if all(any(not (p & denied) for p in group) for group in req) and \
           all(p & denied for p in forb):
            return "sat"
    return "unsat"

def check_certificate(sites, required, forbidden, result):
    """Validate every recorded antichain layer and SAT envelope.

    Independent recurrence checker: explicit pairwise strict-subset
    condition, no use of analyze() or _minimal().
    """
    sites, required, forbidden = _inputs(sites, required, forbidden)
    layers = result["antichain_layers"]
    if len(layers) != len(required) + 1 or layers[0] != [[]]:
        return False
    prev = {frozenset()}
    for group, recorded in zip(required, layers[1:]):
        candidates = {a | b for a in prev for b in group}
        expected = {a for a in candidates if not any(b < a for b in candidates)}
        got = {frozenset(x) for x in recorded}
        if got != expected or len(got) != len(recorded):
            return False
        prev = got
    if not prev:
        return (result["status"] == "unsat" and result["site_margin"] is None
                and result["protected"] is None and result["selected"] == [])
    scores = {p: _margin(sites, forbidden, p) for p in prev}
    margin = max(scores.values()) if forbidden else None
    status = "sat" if not forbidden or margin > 0 else "unsat"
    if result["site_margin"] != margin or result["status"] != status:
        return False
    if result["protected"] is None:
        return False
    p = frozenset(result["protected"])
    if p not in prev or scores[p] != margin:
        return False
    d = set(result["selected"])
    if status == "unsat" or not forbidden:
        return not d
    return (d == set(range(len(sites))) - p
            and all(any(not (s & d) for s in group) for group in required)
            and all(s & d for s in forbidden))
