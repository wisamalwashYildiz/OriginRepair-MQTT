"""Bounded retained-state overlay for linear, single-topic replay scenarios.

Origins are model-side provenance, not MQTT payload-authenticated identities.
The route is supplied by the static verifier; a source-denied publication
has no effects. A source-only restart removes that broker's volatile state.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class Retained:
    origin: str
    marker: str

class RetainedState:
    def __init__(self):
        self.entries: dict[tuple[str, str], Retained] = {}

    def apply(self, route, origin, marker, allowed):
        """None marker is an authorized empty retained PUBLISH (clear)."""
        if not allowed:
            return
        if not route or len(set(route)) != len(route):
            raise ValueError("route must contain distinct broker/topic keys")
        for key in route:
            if marker is None:
                self.entries.pop(key, None)
            else:
                self.entries[key] = Retained(origin, marker)

    def restart(self, broker):
        self.entries = {k: v for k, v in self.entries.items() if k[0] != broker}

    def get(self, broker, topic):
        return self.entries.get((broker, topic))

    def snapshot(self):
        return [{"broker": b, "topic": t, "origin": value.origin,
                 "marker": value.marker}
                for (b, t), value in sorted(self.entries.items())]
