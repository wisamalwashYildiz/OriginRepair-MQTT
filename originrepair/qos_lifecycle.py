"""Bounded single-publication lifecycle abstraction, independent of broker I/O.

Static reachability is supplied by the origin-sensitive verifier.
No policy updates, no downstream faults, at most one reconnect/retry.
ACK loss is a sender-side abstraction, not packet capture or full MQTT FSM.
"""
from dataclasses import dataclass

MODES = ("q1_ack_loss", "q2_rec_loss", "q2_comp_loss")


@dataclass(frozen=True)
class Outcome:
    states: tuple[str, ...]
    delivery_min: int
    delivery_max: int
    reconnects: int
    terminal_rejection: bool


def lifecycle(mode: str, reachable: bool, negative_rec: bool = False) -> Outcome:
    if mode not in MODES:
        raise ValueError("unknown mode")
    if negative_rec and (mode == "q1_ack_loss" or reachable):
        raise ValueError("negative PUBREC incompatible with this trace")
    if mode == "q1_ack_loss":
        return Outcome(("PUBLISH", "WAIT_PUBACK", "ACK_DISCARDED", "RESUME",
                        "DUP_PUBLISH", "PUBACK", "DONE"),
                       int(reachable), 2 * int(reachable), 1, False)
    if negative_rec and mode == "q2_comp_loss":
        return Outcome(("PUBLISH", "NEGATIVE_PUBREC", "REJECTED"), 0, 0, 0, True)
    if mode == "q2_rec_loss":
        states = ("PUBLISH", "WAIT_PUBREC", "REC_DISCARDED", "RESUME", "DUP_PUBLISH")
        states += (("NEGATIVE_PUBREC", "REJECTED") if negative_rec else
                   ("PUBREC", "PUBREL", "PUBCOMP", "DONE"))
    else:
        states = ("PUBLISH", "PUBREC", "PUBREL", "WAIT_PUBCOMP", "COMP_DISCARDED",
                  "RESUME", "REPEAT_PUBREL", "PUBCOMP", "DONE")
    return Outcome(states, int(reachable), int(reachable), 1, negative_rec)


def expected_packet_events(mode, negative_rec=False):
    """Finite accepted event words for the controlled sender trajectories."""
    prefix = ("CONNECT", "CONNACK", "SESSION_PRESENT", "PUBLISH")
    resume = ("CONNECT", "CONNACK", "SESSION_PRESENT")
    if mode == "q1_ack_loss":
        word = prefix + ("PUBACK", "DISCARD_PUBACK") + resume + ("DUP_PUBLISH", "PUBACK")
    elif mode == "q2_rec_loss":
        word = prefix + ("PUBREC", "DISCARD_PUBREC") + resume + ("DUP_PUBLISH", "PUBREC")
        if not negative_rec:
            word += ("PUBREL", "PUBCOMP")
    elif mode == "q2_comp_loss":
        word = prefix + ("PUBREC",)
        if not negative_rec:
            word += ("PUBREL", "PUBCOMP", "DISCARD_PUBCOMP") + resume + ("REPEAT_PUBREL", "PUBCOMP")
    else:
        raise ValueError("unknown mode")
    return word + ("TERMINAL", "DISCONNECT")


def validate_trace(mode, trace, negative_rec=False):
    return tuple(e["event"] for e in trace) == expected_packet_events(mode, negative_rec)
