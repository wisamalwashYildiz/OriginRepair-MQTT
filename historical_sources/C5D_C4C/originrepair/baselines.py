from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .distinguish import observable_signature
from .model import Flow, Scenario
from .mqtt_semantics import enumerate_delivery_paths
from .synthesize import (
    CandidateEdit,
    SynthesisResult,
    generate_candidates,
    materialize_repair,
    solve_exact_repair,
)
from .verify import VerificationReport, explain_flow, verify_scenario


@dataclass(slots=True)
class OriginObliviousResult:
    status: str
    required_signatures: list[tuple[str, str, str, str]]
    forbidden_signatures: list[tuple[str, str, str, str]]
    conflicts: list[tuple[str, str, str, str]]
    synthesis: SynthesisResult | None = None

    @property
    def is_sat(self) -> bool:
        return self.status == "sat"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "abstraction": "terminal_local_observation_without_original_publisher",
            "required_signatures": [list(x) for x in self.required_signatures],
            "forbidden_signatures": [list(x) for x in self.forbidden_signatures],
            "conflicts": [list(x) for x in self.conflicts],
            "synthesis": None if self.synthesis is None else self.synthesis.to_dict(),
        }


@dataclass(slots=True)
class GreedyResult:
    status: str
    candidates: list[CandidateEdit]
    selected: list[CandidateEdit]
    weighted_cost: int | None
    edit_count: int | None
    verification: VerificationReport | None
    iterations: int

    @property
    def is_sat(self) -> bool:
        return self.status == "sat"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "weighted_cost": self.weighted_cost,
            "edit_count": self.edit_count,
            "iterations": self.iterations,
            "candidates": [x.to_dict() for x in self.candidates],
            "selected": [x.to_dict() for x in self.selected],
            "verification": None if self.verification is None else self.verification.to_dict(),
        }


def _terminal_signature(scenario: Scenario, flow: Flow) -> tuple[str, str, str, str]:
    witness = explain_flow(scenario, flow)
    if not witness.delivered or not witness.path:
        raise ValueError("B2 origin-oblivious abstraction requires a baseline-delivered flow")
    return observable_signature(witness.path[-1])


def solve_b0_no_repair(scenario: Scenario) -> VerificationReport:
    return verify_scenario(scenario)


def solve_b1_downstream_only(scenario: Scenario) -> SynthesisResult:
    downstream = str(scenario.metadata.get("downstream_site_id", ""))
    if not downstream:
        raise ValueError("scenario metadata must define downstream_site_id for B1")
    return solve_exact_repair(scenario, allowed_site_ids={downstream}, mode="pruned")


def solve_b2_origin_oblivious(scenario: Scenario) -> OriginObliviousResult:
    """Conceptual quotient-state ablation with original publisher erased.

    Required/forbidden labels are projected onto the terminal local-policy
    observation. If both labels map to the same observation, the abstraction
    has a contradictory classification and cannot express a safe origin-specific
    repair. This remains a conceptual ablation, not an implementation of an
    external published system.
    """
    req = sorted({_terminal_signature(scenario, f) for f in scenario.required_flows})
    forb = sorted({_terminal_signature(scenario, f) for f in scenario.forbidden_flows})
    conflicts = sorted(set(req).intersection(forb))
    if conflicts:
        return OriginObliviousResult(
            status="unsat_abstract_conflict",
            required_signatures=req,
            forbidden_signatures=forb,
            conflicts=conflicts,
            synthesis=None,
        )

    synthesis = solve_exact_repair(scenario, mode="unpruned")
    return OriginObliviousResult(
        status=synthesis.status,
        required_signatures=req,
        forbidden_signatures=forb,
        conflicts=[],
        synthesis=synthesis,
    )


def solve_b3_greedy_first_block(scenario: Scenario) -> GreedyResult:
    """Greedy first-block baseline with a precomputed path-incidence bank.

    The frozen selection rule is unchanged: maximize newly blocked forbidden
    paths per unit cost, reject any candidate that would eliminate every path of
    a required flow, and use deterministic tie-breaking.  Candidate/path
    incidence is precomputed once, making the baseline practical on medium
    instances.  The final edit set is still materialized and independently
    re-verified by the canonical semantic oracle before SAT is accepted.
    """
    from .synthesize import candidate_blocks_path

    candidates = generate_candidates(scenario, mode="pruned")
    selected: list[CandidateEdit] = []
    remaining = list(candidates)
    iterations = 0

    required_groups: list[set[int]] = []
    required_path_list: list[tuple] = []
    for flow in scenario.required_flows:
        paths = enumerate_delivery_paths(scenario, flow)
        if not paths:
            return GreedyResult(
                status="unsat",
                candidates=candidates,
                selected=[],
                weighted_cost=None,
                edit_count=None,
                verification=None,
                iterations=0,
            )
        ids = set(range(len(required_path_list), len(required_path_list) + len(paths)))
        required_groups.append(ids)
        required_path_list.extend(paths)

    forbidden_path_list: list[tuple] = []
    for flow in scenario.forbidden_flows:
        forbidden_path_list.extend(enumerate_delivery_paths(scenario, flow))

    required_blocks: dict[str, set[int]] = {}
    forbidden_blocks: dict[str, set[int]] = {}
    for candidate in candidates:
        required_blocks[candidate.id] = {
            i for i, path in enumerate(required_path_list)
            if candidate_blocks_path(candidate, path)
        }
        forbidden_blocks[candidate.id] = {
            i for i, path in enumerate(forbidden_path_list)
            if candidate_blocks_path(candidate, path)
        }

    selected_required_blocks: set[int] = set()
    selected_forbidden_blocks: set[int] = set()
    all_forbidden = set(range(len(forbidden_path_list)))

    while selected_forbidden_blocks != all_forbidden:
        choices: list[tuple[float, int, int, str, CandidateEdit]] = []
        for candidate in remaining:
            trial_required = selected_required_blocks | required_blocks[candidate.id]
            if any(group <= trial_required for group in required_groups):
                continue
            gain = len(forbidden_blocks[candidate.id] - selected_forbidden_blocks)
            if gain <= 0:
                continue
            score = gain / candidate.cost
            choices.append((score, gain, -candidate.cost, candidate.id, candidate))

        if not choices:
            return GreedyResult(
                status="unsat",
                candidates=candidates,
                selected=selected,
                weighted_cost=None,
                edit_count=None,
                verification=None,
                iterations=iterations,
            )

        choices.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3]))
        chosen = choices[0][4]
        selected.append(chosen)
        selected_required_blocks |= required_blocks[chosen.id]
        selected_forbidden_blocks |= forbidden_blocks[chosen.id]
        remaining = [x for x in remaining if x.id != chosen.id]
        iterations += 1

    repaired = materialize_repair(scenario, selected)
    report = verify_scenario(repaired)
    if report.required_violations or report.forbidden_violations:
        raise AssertionError("B3 path-bank result failed independent semantic verification")
    return GreedyResult(
        status="sat",
        candidates=candidates,
        selected=selected,
        weighted_cost=sum(x.cost for x in selected),
        edit_count=len(selected),
        verification=report,
        iterations=iterations,
    )

def solve_b4_exact_unpruned(scenario: Scenario) -> SynthesisResult:
    return solve_exact_repair(scenario, mode="unpruned")
