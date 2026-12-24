# OriginRepair-MQTT Stage 5.2 — Paho Callback API v2 hotfix

This hotfix fixes the first real-broker C4A attempt on Windows with paho-mqtt 2.1.0.

Observed failure:

`TypeError: int() argument must be a string, a bytes-like object or a real number, not 'ReasonCode'`

Cause: Callback API VERSION2 passes Paho `ReasonCode` objects. The adapter incorrectly called `int(reason_code)` in connect/subscription callbacks.

Fix:
- use `ReasonCode.is_failure` when available;
- retain a numeric fallback only for compatibility;
- apply the fix to subscriber CONNECT, SUBACK, and publisher CONNECT callbacks;
- add regression tests using a ReasonCode-like object that deliberately rejects `int()`;
- C4A retry writes to `results/c4a_mosquitto_handcases_v052`, preserving the failed partial first attempt.

No model, verifier, repair, Z3, or Mosquitto configuration semantics are changed.
