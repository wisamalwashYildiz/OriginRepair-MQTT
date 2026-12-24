# OriginRepair-MQTT v0.3 — C2 Hypothesis Pilot

This update advances the frozen implementation plan from the single M1 witness to the C2 controlled hypothesis pilot.

## Scientific hardening in v0.3

The proposed `pruned` solver now performs a **sound preservation-infeasibility pruning step**. A deny candidate is removed only when it blocks every baseline path of at least one required flow. Because the current repair language is deny-only, no later selected edit can restore that required flow. In origin-collision cases this is the operational form of the local-observation collision: the same downstream visible predicate would block both required and forbidden traffic.

This is deliberately stronger than merely generating candidates from forbidden paths. B4 remains the exact no-pruning comparator and must return the same optimum.

## C2 design

`experiments/run_c2_hypothesis.py` creates 50 deterministic cases:

- 40 positive origin-collision cases: seeds 42–51 across four variants (`exact_2broker`, `rewrite_2broker`, `multihop`, `wildcard`).
- 10 negative/separable controls: downstream topic observations remain distinct.

Each case records a stable scenario hash, baseline reachability, origin-collapse witness, B1 downstream-only result, B2 origin-erased conceptual ablation, proposed exact repair, B4 exact/no-pruning parity, exhaustive tiny-instance parity, and independent post-repair verification.

B2 is explicitly a **conceptual ablation**, not a reproduction of an external paper: it projects the protected endpoint onto terminal local observations with the original publisher erased. Conflicting required/forbidden labels on the same projected observation are reported as `unsat_abstract_conflict`.

## Run

From the project root with the existing `.venv`:

```powershell
.\RUN_ORIGINREPAIR_C2.ps1
```

The runner first executes all tests, reruns M1 under v0.3 semantics, then executes C2. Evidence is written under `results/c2_hypothesis/` without overwriting the original Stage-1 evidence.

Expected test count for this update: **38**.
