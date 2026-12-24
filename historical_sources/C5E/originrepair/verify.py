from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .model import DeliveryWitness, Flow, Scenario
from .mqtt_semantics import delivery_path


@dataclass(slots=True)
class VerificationReport:
    scenario_hash: str
    required: list[DeliveryWitness]
    forbidden: list[DeliveryWitness]

    @property
    def required_violations(self) -> list[DeliveryWitness]:
        return [x for x in self.required if not x.delivered]

    @property
    def forbidden_violations(self) -> list[DeliveryWitness]:
        return [x for x in self.forbidden if x.delivered]

    @property
    def specification_holds(self) -> bool:
        return not self.required_violations and not self.forbidden_violations

    def to_dict(self) -> dict[str, Any]:
        def pack(w: DeliveryWitness) -> dict[str, Any]:
            return {
                "flow": asdict(w.flow),
                "delivered": w.delivered,
                "final_topic": w.final_topic,
                "path": [asdict(step) for step in w.path],
            }

        return {
            "scenario_hash": self.scenario_hash,
            "specification_holds": self.specification_holds,
            "required_violations": len(self.required_violations),
            "forbidden_violations": len(self.forbidden_violations),
            "required": [pack(x) for x in self.required],
            "forbidden": [pack(x) for x in self.forbidden],
        }


def explain_flow(scenario: Scenario, flow: Flow) -> DeliveryWitness:
    path = delivery_path(scenario, flow)
    if path is None:
        return DeliveryWitness(flow=flow, delivered=False, path=(), final_topic=None)
    return DeliveryWitness(
        flow=flow,
        delivered=True,
        path=path,
        final_topic=path[-1].topic if path else flow.topic,
    )


def verify_scenario(scenario: Scenario) -> VerificationReport:
    required = [explain_flow(scenario, f) for f in scenario.required_flows]
    forbidden = [explain_flow(scenario, f) for f in scenario.forbidden_flows]
    return VerificationReport(
        scenario_hash=scenario.stable_hash(),
        required=required,
        forbidden=forbidden,
    )
