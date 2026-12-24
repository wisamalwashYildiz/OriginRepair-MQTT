from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Literal

Role = Literal["publisher", "subscriber", "both"]
Decision = Literal["allow", "deny"]
Operation = Literal["publish", "subscribe", "both"]


@dataclass(frozen=True, slots=True)
class Broker:
    id: str
    default_decision: Decision = "deny"


@dataclass(frozen=True, slots=True)
class Client:
    id: str
    home_broker: str
    role: Role
    domain: str = "default"


@dataclass(frozen=True, slots=True)
class Bridge:
    id: str
    src: str
    dst: str
    visible_identity: str
    topic_filter: str
    local_prefix: str = ""
    remote_prefix: str = ""
    cost: int = 1


@dataclass(frozen=True, slots=True)
class ACLRule:
    id: str
    broker: str
    principal: str
    operation: Operation
    topic_filter: str
    decision: Decision


@dataclass(frozen=True, slots=True)
class Subscription:
    client: str
    broker: str
    topic_filter: str


@dataclass(frozen=True, slots=True)
class Flow:
    origin: str
    subscriber: str
    logical_topic_class: str

    @property
    def topic(self) -> str:
        return self.logical_topic_class

    def key(self) -> tuple[str, str, str]:
        return (self.origin, self.subscriber, self.logical_topic_class)


@dataclass(frozen=True, slots=True)
class RepairEdit:
    kind: str
    site: str
    principal: str | None = None
    operation: Operation | None = None
    topic_filter: str | None = None
    decision: Decision | None = None
    cost: int = 1


@dataclass(frozen=True, slots=True)
class PathStep:
    kind: str
    broker: str
    visible_principal: str
    topic: str
    decision: str
    rule_id: str | None = None
    bridge_id: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class DeliveryWitness:
    flow: Flow
    delivered: bool
    path: tuple[PathStep, ...] = ()
    final_topic: str | None = None


@dataclass(slots=True)
class Scenario:
    brokers: list[Broker]
    clients: list[Client]
    bridges: list[Bridge]
    acls: list[ACLRule]
    subscriptions: list[Subscription]
    required_flows: list[Flow]
    forbidden_flows: list[Flow]
    repair_sites: list[dict[str, Any]] = field(default_factory=list)
    repair_costs: dict[str, int] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def broker_map(self) -> dict[str, Broker]:
        return {x.id: x for x in self.brokers}

    def client_map(self) -> dict[str, Client]:
        return {x.id: x for x in self.clients}

    def canonical_dict(self) -> dict[str, Any]:
        # Sort set-like collections by stable identifiers/keys so hashes do not
        # depend on source-file ordering.
        return {
            "brokers": [asdict(x) for x in sorted(self.brokers, key=lambda x: x.id)],
            "clients": [asdict(x) for x in sorted(self.clients, key=lambda x: x.id)],
            "bridges": [asdict(x) for x in sorted(self.bridges, key=lambda x: x.id)],
            "acls": [asdict(x) for x in sorted(self.acls, key=lambda x: x.id)],
            "subscriptions": [
                asdict(x)
                for x in sorted(self.subscriptions, key=lambda x: (x.broker, x.client, x.topic_filter))
            ],
            "required_flows": [
                asdict(x)
                for x in sorted(self.required_flows, key=lambda x: x.key())
            ],
            "forbidden_flows": [
                asdict(x)
                for x in sorted(self.forbidden_flows, key=lambda x: x.key())
            ],
            "repair_sites": self.repair_sites,
            "repair_costs": self.repair_costs,
            "metadata": self.metadata,
        }

    def stable_hash(self) -> str:
        payload = json.dumps(
            self.canonical_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return sha256(payload).hexdigest()


def scenario_from_dict(raw: dict[str, Any]) -> Scenario:
    return Scenario(
        brokers=[Broker(**x) for x in raw.get("brokers", [])],
        clients=[Client(**x) for x in raw.get("clients", [])],
        bridges=[Bridge(**x) for x in raw.get("bridges", [])],
        acls=[ACLRule(**x) for x in raw.get("acls", [])],
        subscriptions=[Subscription(**x) for x in raw.get("subscriptions", [])],
        required_flows=[Flow(**x) for x in raw.get("required_flows", [])],
        forbidden_flows=[Flow(**x) for x in raw.get("forbidden_flows", [])],
        repair_sites=raw.get("repair_sites", []),
        repair_costs=raw.get("repair_costs", {}),
        metadata=raw.get("metadata", {}),
    )


def load_scenario(path: str | Path) -> Scenario:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        raw = json.loads(text)
    elif path.suffix.lower() in {".yaml", ".yml"}:
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover - setup installs PyYAML
            raise RuntimeError("PyYAML is required to load YAML scenarios") from exc
        raw = yaml.safe_load(text)
    else:
        raise ValueError(f"Unsupported scenario format: {path.suffix}")
    if not isinstance(raw, dict):
        raise ValueError("Scenario root must be an object/mapping")
    return scenario_from_dict(raw)
