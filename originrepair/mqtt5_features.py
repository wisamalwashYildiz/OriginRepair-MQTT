"""Bounded observation predicates for selected MQTT 5 feature traces.

These predicates compose static origin reachability with feature-specific
conditions; they are not a complete MQTT 5 protocol model.
"""
def multiplicity(reachable, copies=1):
    if copies < 0:
        raise ValueError("negative multiplicity")
    return copies if reachable else 0

def shared_count(reachable, members):
    if members < 1:
        raise ValueError("no shared subscription members")
    return multiplicity(reachable)

def no_local(reachable, same_client, enabled):
    return bool(reachable and not (same_client and enabled))

def retained_at_subscribe(mode, existing_subscription):
    if mode not in (0,1,2):
        raise ValueError("invalid retain handling")
    return mode == 0 or (mode == 1 and not existing_subscription)

def live_retain_flag(original_retain, retain_as_published):
    return bool(original_retain and retain_as_published)

def surviving_queue(records, elapsed, session_present=True):
    return tuple(marker for marker, expiry, admitted in records
                 if session_present and admitted and (expiry is None or elapsed < expiry))
