from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .distinguish import DistinguishabilityWitness, analyze_pair
from .model import Flow, Scenario


@dataclass(frozen=True, slots=True)
class OriginRepairabilityFrontier:
    """Diagnostic boundary between locally separable and collapsed observations.

    The frontier is deliberately a diagnostic layer over the frozen semantic
    kernel.  It does not change reachability, authorization, synthesis, repair
    costs, or solver constraints.
    """

    required_flow: Flow
    forbidden_flow: Flow
    status: str
    repairability_slack: int
    separable_repair_sites: tuple[str, ...]
    indistinguishable_repair_sites: tuple[str, ...]
    last_separable_index: int | None
    first_indistinguishable_index: int | None
    last_separable_site: tuple[str, str, str] | None
    first_indistinguishable_site: tuple[str, str, str] | None
    witness: DistinguishabilityWitness

    @property
    def frontier_detected(self) -> bool:
        return self.status == "frontier_detected"

    def to_dict(self) -> dict[str, Any]:
        return {
            "required_flow": asdict(self.required_flow),
            "forbidden_flow": asdict(self.forbidden_flow),
            "status": self.status,
            "frontier_detected": self.frontier_detected,
            "repairability_slack": self.repairability_slack,
            "separable_repair_sites": list(self.separable_repair_sites),
            "indistinguishable_repair_sites": list(self.indistinguishable_repair_sites),
            "last_separable_index": self.last_separable_index,
            "first_indistinguishable_index": self.first_indistinguishable_index,
            "last_separable_site": None if self.last_separable_site is None else list(self.last_separable_site),
            "first_indistinguishable_site": (
                None if self.first_indistinguishable_site is None else list(self.first_indistinguishable_site)
            ),
            "distinguishability_witness": self.witness.to_dict(),
        }


def analyze_frontier(
    scenario: Scenario,
    required_flow: Flow,
    forbidden_flow: Flow,
) -> OriginRepairabilityFrontier:
    """Compute the Origin-Repairability Frontier (ORF) for one paired flow.

    ``repairability_slack`` is the number of configured repair sites on the
    paired canonical paths at which the two flows remain locally separable.
    A value of zero means no configured site can distinguish the pair under
    the current local-observation repair language.
    """

    witness = analyze_pair(scenario, required_flow, forbidden_flow)
    comparisons = list(witness.comparisons)

    distinguishable = [c for c in comparisons if c.distinguishable]
    last_separable = None
    first_indistinguishable = None

    if distinguishable:
        # A frontier exists at the first aligned observation that becomes
        # indistinguishable after at least one earlier distinguishable one.
        first_sep_index = min(c.index for c in distinguishable)
        collapse_candidates = [
            c for c in comparisons if c.index > first_sep_index and not c.distinguishable
        ]
        if collapse_candidates:
            first_indistinguishable = min(collapse_candidates, key=lambda c: c.index)
            earlier_sep = [
                c for c in comparisons
                if c.index < first_indistinguishable.index and c.distinguishable
            ]
            if earlier_sep:
                last_separable = max(earlier_sep, key=lambda c: c.index)
            status = "frontier_detected"
        else:
            last_separable = max(distinguishable, key=lambda c: c.index)
            status = "no_collapse_on_aligned_path"
    elif comparisons:
        first_indistinguishable = min(comparisons, key=lambda c: c.index)
        status = "already_indistinguishable"
    else:
        status = "no_aligned_observation"

    separable_sites = tuple(
        sorted(x.site_id for x in witness.site_assessments if x.classification == "separable")
    )
    collapsed_sites = tuple(
        sorted(
            x.site_id
            for x in witness.site_assessments
            if x.classification == "origin_indistinguishable"
        )
    )

    return OriginRepairabilityFrontier(
        required_flow=required_flow,
        forbidden_flow=forbidden_flow,
        status=status,
        repairability_slack=len(separable_sites),
        separable_repair_sites=separable_sites,
        indistinguishable_repair_sites=collapsed_sites,
        last_separable_index=None if last_separable is None else last_separable.index,
        first_indistinguishable_index=(
            None if first_indistinguishable is None else first_indistinguishable.index
        ),
        last_separable_site=None if last_separable is None else last_separable.site,
        first_indistinguishable_site=(
            None if first_indistinguishable is None else first_indistinguishable.site
        ),
        witness=witness,
    )


def structural_unseparability_at_sites(
    frontier: OriginRepairabilityFrontier,
    allowed_site_ids: Iterable[str],
) -> tuple[bool, tuple[str, ...]]:
    """Check the local-observation condition for structural unseparability.

    This checks a sufficient condition used by the paper's proposition: every
    permitted repair site that lies on the paired canonical delivery paths is
    origin-indistinguishable, and at least one such permitted site exists.
    """

    allowed = {str(x) for x in allowed_site_ids}
    assessments = {
        x.site_id: x.classification
        for x in frontier.witness.site_assessments
        if x.site_id in allowed
    }
    if not assessments:
        return False, tuple()
    violating = tuple(sorted(k for k, v in assessments.items() if v != "origin_indistinguishable"))
    return not violating, violating
