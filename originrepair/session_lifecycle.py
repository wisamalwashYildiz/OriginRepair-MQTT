"""Bounded offline QoS-1 subscriber queue abstraction.
One subscribed session, fixed subscription and destination ACL, no overflow,
expiry during the offline interval, or downstream restart.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class QueuedMessage:
    origin: str
    marker: str

class OfflineSession:
    def __init__(self, persistent: bool):
        self.persistent = persistent
        self.offline = True
        self.queue: list[QueuedMessage] = []

    def publish(self, origin: str, marker: str, reachable: bool):
        if not self.offline:
            raise ValueError("this abstraction only queues offline")
        if self.persistent and reachable:
            self.queue.append(QueuedMessage(origin, marker))

    def resume(self, reset: bool = False):
        if not self.offline:
            raise ValueError("session already resumed")
        present = self.persistent and not reset
        delivered = tuple(self.queue) if present else ()
        self.queue.clear()
        self.offline = False
        return present, delivered
