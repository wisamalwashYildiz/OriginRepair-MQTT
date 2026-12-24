from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .model import Flow, PathStep, Scenario
from .verify import explain_flow


def operation_for_step(step: PathStep) -> str:
    if step.kind in {"publish", "bridge_publish"}:
        return "publish"
    if step.kind in {"bridge_read", "deliver"}:
        return "subscribe"
    return step.kind


def observable_signature(step: PathStep) -> tuple[str, str, str, str]:
    """Security-relevant values visible to the local authorization engine."""
    return (
        step.broker,
        step.visible_principal,
        operation_for_step(step),
        step.topic,
    )


def site_signature(step: PathStep) -> tuple[str, str, str]:
    """Stable logical decision-site identity for path alignment."""
    return (step.kind, step.broker, step.bridge_id or "")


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


@dataclass(frozen=True, slots=True)
class ObservationComparison:
    index: int
    site: tuple[str, str, str]
    required_observation: tuple[str, str, str, str]
    forbidden_observation: tuple[str, str, str, str]
    distinguishable: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SiteAssessment:
    site_id: str
    broker: str
    step_kinds: tuple[str, ...]
    classification: str
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DistinguishabilityWitness:
    required_flow: Flow
    forbidden_flow: Flow
    comparisons: tuple[ObservationComparison, ...]
    first_distinguishable_index: int | None
    first_collapse_index: int | None
    site_assessments: tuple[SiteAssessment, ...]

    @property
    def has_origin_collapse(self) -> bool:
        return self.first_distinguishable_index is not None and self.first_collapse_index is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "required_flow": asdict(self.required_flow),
            "forbidden_flow": asdict(self.forbidden_flow),
            "has_origin_collapse": self.has_origin_collapse,
            "first_distinguishable_index": self.first_distinguishable_index,
            "first_collapse_index": self.first_collapse_index,
            "comparisons": [x.to_dict() for x in self.comparisons],
            "site_assessments": [x.to_dict() for x in self.site_assessments],
        }


def analyze_pair(
    scenario: Scenario,
    required_flow: Flow,
    forbidden_flow: Flow,
) -> DistinguishabilityWitness:
    """Compare local authorization observations for a required/forbidden pair.

    The routine is deliberately diagnostic rather than a security oracle. The
    independent verifier remains authoritative for delivery reachability.
    """
    required = explain_flow(scenario, required_flow)
    forbidden = explain_flow(scenario, forbidden_flow)
    if not required.delivered or not forbidden.delivered:
        raise ValueError("Distinguishability analysis requires both paired flows to be delivered")

    comparisons: list[ObservationComparison] = []
    for idx, (rstep, fstep) in enumerate(zip(required.path, forbidden.path, strict=False)):
        if site_signature(rstep) != site_signature(fstep):
            continue
        robs = observable_signature(rstep)
        fobs = observable_signature(fstep)
        comparisons.append(
            ObservationComparison(
                index=idx,
                site=site_signature(rstep),
                required_observation=robs,
                forbidden_observation=fobs,
                distinguishable=robs != fobs,
            )
        )

    first_dist = next((x.index for x in comparisons if x.distinguishable), None)
    first_collapse = None
    if first_dist is not None:
        first_collapse = next(
            (x.index for x in comparisons if x.index > first_dist and not x.distinguishable),
            None,
        )

    assessments: list[SiteAssessment] = []
    for site in scenario.repair_sites:
        site_id = str(site.get("id", "<unnamed>"))
        broker = str(site.get("broker", ""))
        allowed_kinds = _site_step_kinds(site)

        relevant = [
            x
            for x in comparisons
            if x.site[1] == broker and x.site[0] in allowed_kinds
        ]
        if not relevant:
            classification = "not_on_paired_canonical_path"
            explanation = "The paired canonical delivery paths do not expose an aligned decision at this site."
        elif any(x.distinguishable for x in relevant):
            classification = "separable"
            explanation = (
                "At least one allowed local decision observes different principal/topic values for the paired flows."
            )
        else:
            classification = "origin_indistinguishable"
            explanation = (
                "All aligned local observations available to this repair site are identical for the required and forbidden flows."
            )

        assessments.append(
            SiteAssessment(
                site_id=site_id,
                broker=broker,
                step_kinds=tuple(sorted(allowed_kinds)),
                classification=classification,
                explanation=explanation,
            )
        )

    return DistinguishabilityWitness(
        required_flow=required_flow,
        forbidden_flow=forbidden_flow,
        comparisons=tuple(comparisons),
        first_distinguishable_index=first_dist,
        first_collapse_index=first_collapse,
        site_assessments=tuple(assessments),
    )
