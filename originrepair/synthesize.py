from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from itertools import combinations
from typing import Any, Iterable

from z3 import And, Bool, If, IntVal, Not, Optimize, Or, Sum, sat

from .distinguish import operation_for_step
from .model import ACLRule, PathStep, Scenario
from .mqtt_semantics import SemanticError, enumerate_delivery_paths
from .verify import VerificationReport, verify_scenario


@dataclass(frozen=True, slots=True)
class CandidateEdit:
    id: str
    site_id: str
    broker: str
    principal: str
    operation: str
    topic_filter: str
    cost: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SynthesisResult:
    status: str
    candidates: list[CandidateEdit]
    selected: list[CandidateEdit]
    weighted_cost: int | None
    edit_count: int | None
    verification: VerificationReport | None
    path_counts: dict[str, int]
    z3_variables: int
    z3_constraints: int
    allowed_site_ids: list[str] | None
    mode: str
    generated_candidate_count: int = 0
    pruned_candidate_count: int = 0
    pruned_candidates: list[dict[str, Any]] | None = None
    locality_score: int | None = None

    @property
    def is_sat(self) -> bool:
        return self.status == "sat"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "mode": self.mode,
            "allowed_site_ids": self.allowed_site_ids,
            "weighted_cost": self.weighted_cost,
            "edit_count": self.edit_count,
            "z3_variables": self.z3_variables,
            "z3_constraints": self.z3_constraints,
            "path_counts": self.path_counts,
            "generated_candidate_count": self.generated_candidate_count,
            "pruned_candidate_count": self.pruned_candidate_count,
            "pruned_candidates": self.pruned_candidates or [],
            "locality_score": self.locality_score,
            "candidates": [x.to_dict() for x in self.candidates],
            "selected": [x.to_dict() for x in self.selected],
            "verification": None if self.verification is None else self.verification.to_dict(),
        }


def _site_step_kinds(site: dict[str, Any]) -> set[str]:
    explicit = site.get("step_kinds")
    if explicit:
        return {str(x) for x in explicit}
    site_id = str(site.get("id", "")).lower()
    if "publisher" in site_id:
        return {"publish"}
    if "subscriber" in site_id:
        return {"deliver"}
    if "bridge" in site_id:
        return {"bridge_read", "bridge_publish"}
    return {"publish", "bridge_read", "bridge_publish", "deliver"}


def _site_cost(scenario: Scenario, site: dict[str, Any]) -> int:
    if "cost" in site:
        return int(site["cost"])
    cost_class = site.get("cost_class")
    if cost_class is not None:
        return int(scenario.repair_costs[str(cost_class)])

    site_id = str(site.get("id", "")).lower()
    if "namespace" in site_id:
        return int(scenario.repair_costs.get("namespace_rewrite", 10))
    if "bridge" in site_id:
        return int(scenario.repair_costs.get("bridge_acl", 5))
    return int(scenario.repair_costs.get("local_acl", 1))


def _sanitize(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value).strip("_")


def _candidate_from_step(
    scenario: Scenario,
    site: dict[str, Any],
    step: PathStep,
) -> CandidateEdit:
    site_id = str(site.get("id", "<unnamed>"))
    op = operation_for_step(step)
    cid = "deny__{}__{}__{}__{}__{}".format(
        _sanitize(site_id),
        _sanitize(step.broker),
        _sanitize(step.visible_principal),
        _sanitize(op),
        _sanitize(step.topic),
    )
    return CandidateEdit(
        id=cid,
        site_id=site_id,
        broker=step.broker,
        principal=step.visible_principal,
        operation=op,
        topic_filter=step.topic,
        cost=_site_cost(scenario, site),
    )


def candidate_blocks_step(candidate: CandidateEdit, step: PathStep) -> bool:
    return (
        candidate.broker == step.broker
        and candidate.principal == step.visible_principal
        and candidate.operation == operation_for_step(step)
        and candidate.topic_filter == step.topic
    )


def candidate_blocks_path(candidate: CandidateEdit, path: tuple[PathStep, ...]) -> bool:
    return any(candidate_blocks_step(candidate, step) for step in path)


def _candidate_observation_key(candidate: CandidateEdit) -> tuple[str, str, str, str]:
    return (candidate.broker, candidate.principal, candidate.operation, candidate.topic_filter)


def _step_observation_key(step: PathStep) -> tuple[str, str, str, str]:
    return (step.broker, step.visible_principal, operation_for_step(step), step.topic)


def _generate_candidates_from_paths(
    scenario: Scenario,
    paths: Iterable[tuple[PathStep, ...]],
    *,
    allowed_site_ids: set[str] | None = None,
) -> list[CandidateEdit]:
    """Generate legal edits from a path collection using a step index.

    Candidate semantics are unchanged from the original nested-loop
    implementation.  The index removes repeated scanning of every path for
    every repair site, which becomes material at the 250/500-publisher scale.
    """
    indexed_steps: dict[tuple[str, str], dict[tuple[str, str, str, str, str | None], PathStep]] = {}
    for path in paths:
        for step in path:
            key = (step.broker, step.kind)
            bucket = indexed_steps.setdefault(key, {})
            step_key = (step.broker, step.visible_principal, step.kind, step.topic, step.bridge_id)
            bucket[step_key] = step

    candidates: dict[tuple[str, str, str, str, str], CandidateEdit] = {}
    for site in scenario.repair_sites:
        site_id = str(site.get("id", "<unnamed>"))
        if allowed_site_ids is not None and site_id not in allowed_site_ids:
            continue
        broker = str(site.get("broker", ""))
        step_kinds = _site_step_kinds(site)
        kinds = {str(x) for x in site.get("kinds", [])}
        if kinds and "acl_deny" not in kinds:
            continue
        for step_kind in step_kinds:
            for step in indexed_steps.get((broker, step_kind), {}).values():
                candidate = _candidate_from_step(scenario, site, step)
                key = (
                    candidate.site_id,
                    candidate.broker,
                    candidate.principal,
                    candidate.operation,
                    candidate.topic_filter,
                )
                candidates[key] = candidate
    # A sanitized identifier must never alias distinct structural edits.
    ids: dict[str, tuple[str, str, str, str, str]] = {}
    for key, candidate in candidates.items():
        previous = ids.setdefault(candidate.id, key)
        if previous != key:
            raise SemanticError(
                f"Candidate identifier collision: {candidate.id!r}; no exact verdict"
            )
    return sorted(candidates.values(), key=lambda c: c.id)


def _generate_candidates_from_bank(
    scenario: Scenario,
    bank: dict[tuple[str, str, str], list[tuple[PathStep, ...]]],
    *,
    allowed_site_ids: set[str] | None = None,
    mode: str = "pruned",
) -> list[CandidateEdit]:
    if mode not in {"pruned", "unpruned"}:
        raise ValueError("mode must be 'pruned' or 'unpruned'")
    flows = list(scenario.forbidden_flows)
    if mode == "unpruned":
        flows += list(scenario.required_flows)
    paths = (path for flow in flows for path in bank.get(flow.key(), []))
    return _generate_candidates_from_paths(scenario, paths, allowed_site_ids=allowed_site_ids)


def generate_candidates(
    scenario: Scenario,
    *,
    allowed_site_ids: set[str] | None = None,
    mode: str = "pruned",
) -> list[CandidateEdit]:
    """Generate deterministic exact-topic deny edits from legal repair sites.

    ``pruned`` considers authorization observations on currently forbidden
    delivery paths. ``unpruned`` (B4 parity mode) additionally considers required
    delivery paths. Both use the same repair language and costs.
    """
    if mode not in {"pruned", "unpruned"}:
        raise ValueError("mode must be 'pruned' or 'unpruned'")

    flows = list(scenario.forbidden_flows)
    if mode == "unpruned":
        flows += list(scenario.required_flows)
    paths: list[tuple[PathStep, ...]] = []
    for flow in flows:
        paths.extend(enumerate_delivery_paths(scenario, flow))
    return _generate_candidates_from_paths(scenario, paths, allowed_site_ids=allowed_site_ids)

def materialize_repair(scenario: Scenario, edits: Iterable[CandidateEdit]) -> Scenario:
    """Create a repaired scenario by adding normalized deny ACL rules.

    The original Scenario object is not mutated. Independent verification thus
    re-enters the normal semantic kernel with ordinary ACL rules.
    """
    new_rules = list(scenario.acls)
    for idx, edit in enumerate(sorted(edits, key=lambda x: x.id), start=1):
        new_rules.append(
            ACLRule(
                id=f"repair_{idx:03d}_{_sanitize(edit.id)}",
                broker=edit.broker,
                principal=edit.principal,
                operation=edit.operation,  # type: ignore[arg-type]
                topic_filter=edit.topic_filter,
                decision="deny",
            )
        )
    return replace(scenario, acls=new_rules)


def _path_bank(scenario: Scenario) -> tuple[dict[tuple[str, str, str], list[tuple[PathStep, ...]]], dict[str, int]]:
    bank: dict[tuple[str, str, str], list[tuple[PathStep, ...]]] = {}
    counts: dict[str, int] = {}
    for label, flows in (("required", scenario.required_flows), ("forbidden", scenario.forbidden_flows)):
        for flow in flows:
            paths = enumerate_delivery_paths(scenario, flow)
            bank[flow.key()] = paths
            counts[f"{label}:{'|'.join(flow.key())}"] = len(paths)
    return bank, counts


def _candidate_path_hits(
    candidates: list[CandidateEdit],
    path: tuple[PathStep, ...],
) -> set[str]:
    by_observation: dict[tuple[str, str, str, str], list[str]] = {}
    for candidate in candidates:
        by_observation.setdefault(_candidate_observation_key(candidate), []).append(candidate.id)
    hits: set[str] = set()
    for step in path:
        hits.update(by_observation.get(_step_observation_key(step), ()))
    return hits


def _blocker_index(
    candidates: list[CandidateEdit],
    bank: dict[tuple[str, str, str], list[tuple[PathStep, ...]]],
) -> dict[tuple[str, str, str], list[set[str]]]:
    """Map every path to the candidate IDs that cut it.

    This is semantically equivalent to calling ``candidate_blocks_path`` for
    every candidate/path pair, but indexes candidates by the exact local
    observation they deny.  The result is reused by pruning and Z3 encoding.
    """
    by_observation: dict[tuple[str, str, str, str], list[str]] = {}
    for candidate in candidates:
        by_observation.setdefault(_candidate_observation_key(candidate), []).append(candidate.id)

    result: dict[tuple[str, str, str], list[set[str]]] = {}
    for flow_key, paths in bank.items():
        flow_hits: list[set[str]] = []
        for path in paths:
            hits: set[str] = set()
            for step in path:
                hits.update(by_observation.get(_step_observation_key(step), ()))
            flow_hits.append(hits)
        result[flow_key] = flow_hits
    return result


def _prune_preservation_infeasible_candidates(
    scenario: Scenario,
    candidates: list[CandidateEdit],
    bank: dict[tuple[str, str, str], list[tuple[PathStep, ...]]],
) -> tuple[list[CandidateEdit], list[dict[str, Any]]]:
    """Soundly remove deny edits that can never participate in a valid repair.

    A deny-only edit is preservation-infeasible when it cuts every baseline path
    of at least one required flow. Additional deny edits can only remove more
    paths, so such an edit cannot appear in any repair that preserves all
    required flows.  The implementation uses an incidence index rather than
    repeatedly rescanning path steps for every candidate.
    """
    req_bank = {flow.key(): bank.get(flow.key(), []) for flow in scenario.required_flows}
    blockers = _blocker_index(candidates, req_bank)
    hit_counts: dict[tuple[str, tuple[str, str, str]], int] = {}
    for flow in scenario.required_flows:
        key = flow.key()
        for path_hits in blockers.get(key, []):
            for cid in path_hits:
                k = (cid, key)
                hit_counts[k] = hit_counts.get(k, 0) + 1

    conflicts_by_candidate: dict[str, list[str]] = {}
    for candidate in candidates:
        conflicts: list[str] = []
        for flow in scenario.required_flows:
            key = flow.key()
            paths = req_bank.get(key, [])
            if paths and hit_counts.get((candidate.id, key), 0) == len(paths):
                conflicts.append("|".join(key))
        if conflicts:
            conflicts_by_candidate[candidate.id] = conflicts

    kept: list[CandidateEdit] = []
    pruned: list[dict[str, Any]] = []
    for candidate in candidates:
        conflicts = conflicts_by_candidate.get(candidate.id)
        if conflicts:
            pruned.append({
                "candidate": candidate.to_dict(),
                "reason": "local_observation_collision_blocks_all_required_paths",
                "required_flows": conflicts,
            })
        else:
            kept.append(candidate)
    return kept, pruned

def solve_exact_repair(
    scenario: Scenario,
    *,
    allowed_site_ids: set[str] | None = None,
    mode: str = "pruned",
) -> SynthesisResult:
    """Exact minimum-cost deny repair using a path-cut Optimize encoding."""
    bank, path_counts = _path_bank(scenario)
    raw_candidates = _generate_candidates_from_bank(
        scenario, bank, allowed_site_ids=allowed_site_ids, mode=mode
    )
    pruned_details: list[dict[str, Any]] = []
    if mode == "pruned":
        candidates, pruned_details = _prune_preservation_infeasible_candidates(
            scenario, raw_candidates, bank
        )
    else:
        candidates = raw_candidates

    opt = Optimize()
    opt.set(priority="lex")
    vars_by_id = {c.id: Bool(c.id) for c in candidates}
    constraint_count = 0

    blocker_sets = _blocker_index(candidates, bank)

    # Every baseline-reachable forbidden path must be cut. A forbidden flow
    # that is already unreachable contributes no path and requires no edit.
    for flow in scenario.forbidden_flows:
        for blocker_ids in blocker_sets.get(flow.key(), []):
            blockers = [vars_by_id[cid] for cid in blocker_ids if cid in vars_by_id]
            if not blockers:
                opt.add(False)
            else:
                opt.add(Or(blockers))
            constraint_count += 1

    # For every required flow, at least one baseline path must survive all
    # selected deny edits. Deny-only repair cannot create a missing path.
    for flow in scenario.required_flows:
        paths = bank[flow.key()]
        if not paths:
            opt.add(False)
            constraint_count += 1
            continue
        survivors = []
        for blocker_ids in blocker_sets.get(flow.key(), []):
            blockers = [vars_by_id[cid] for cid in blocker_ids if cid in vars_by_id]
            survivors.append(And([Not(v) for v in blockers]) if blockers else True)
        opt.add(Or(survivors))
        constraint_count += 1

    # z3.Sum([]) returns the native Python integer 0. Optimize.minimize(),
    # however, requires a Z3 arithmetic expression. This occurs legitimately
    # when safe pruning removes every candidate (for example, the M1
    # downstream-only repair), so represent empty objectives as IntVal(0).
    weighted_terms = [If(vars_by_id[c.id], IntVal(c.cost), IntVal(0)) for c in candidates]
    count_terms = [If(vars_by_id[c.id], IntVal(1), IntVal(0)) for c in candidates]

    # Frozen objective 3: when weighted cost and edit count tie, prefer the
    # earliest predeclared repair site.  Generators list source-local sites
    # before downstream bridge sites, so this gives a deterministic upstream/
    # locality tie-break without changing the primary security objectives.
    site_rank = {str(site.get("id", "")): rank for rank, site in enumerate(scenario.repair_sites)}
    locality_terms = [
        If(vars_by_id[c.id], IntVal(site_rank.get(c.site_id, len(site_rank))), IntVal(0))
        for c in candidates
    ]

    weighted = Sum(weighted_terms) if weighted_terms else IntVal(0)
    count = Sum(count_terms) if count_terms else IntVal(0)
    locality = Sum(locality_terms) if locality_terms else IntVal(0)
    opt.minimize(weighted)
    opt.minimize(count)
    opt.minimize(locality)

    check = opt.check()
    allowed_list = None if allowed_site_ids is None else sorted(allowed_site_ids)
    if check != sat:
        return SynthesisResult(
            status="unsat" if str(check) == "unsat" else str(check),
            candidates=candidates,
            selected=[],
            weighted_cost=None,
            edit_count=None,
            verification=None,
            path_counts=path_counts,
            z3_variables=len(candidates),
            z3_constraints=constraint_count,
            allowed_site_ids=allowed_list,
            mode=mode,
            generated_candidate_count=len(raw_candidates),
            pruned_candidate_count=len(pruned_details),
            pruned_candidates=pruned_details,
            locality_score=None,
        )

    model = opt.model()
    # Convert Z3 Boolean model values explicitly.
    from z3 import is_true

    selected = [c for c in candidates if is_true(model.eval(vars_by_id[c.id], model_completion=True))]
    repaired = materialize_repair(scenario, selected)
    verification = verify_scenario(repaired)
    if not verification.specification_holds:
        raise AssertionError(
            "Z3-selected repair failed independent semantic verification; synthesis result rejected"
        )

    return SynthesisResult(
        status="sat",
        candidates=candidates,
        selected=selected,
        weighted_cost=sum(c.cost for c in selected),
        edit_count=len(selected),
        verification=verification,
        path_counts=path_counts,
        z3_variables=len(candidates),
        z3_constraints=constraint_count,
        allowed_site_ids=allowed_list,
        mode=mode,
        generated_candidate_count=len(raw_candidates),
        pruned_candidate_count=len(pruned_details),
        pruned_candidates=pruned_details,
        locality_score=sum(site_rank.get(c.site_id, len(site_rank)) for c in selected),
    )


def exhaustive_optimum(
    scenario: Scenario,
    candidates: list[CandidateEdit],
    *,
    max_candidates: int = 20,
) -> tuple[int, int, tuple[str, ...]] | None:
    """Independent tiny-instance oracle used only for correctness tests/pilots."""
    if len(candidates) > max_candidates:
        raise ValueError("Exhaustive oracle candidate limit exceeded")

    best: tuple[int, int, tuple[str, ...]] | None = None
    for k in range(len(candidates) + 1):
        for subset in combinations(candidates, k):
            report = verify_scenario(materialize_repair(scenario, subset))
            if not report.specification_holds:
                continue
            key = (sum(x.cost for x in subset), len(subset), tuple(sorted(x.id for x in subset)))
            if best is None or key < best:
                best = key
    return best
