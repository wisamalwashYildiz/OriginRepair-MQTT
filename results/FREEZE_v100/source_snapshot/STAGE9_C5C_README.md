# OriginRepair-MQTT Stage 9 — C5C 250/500-publisher scale stress

C5C is the dedicated **scale-only** tier. C5A and C5B already execute the full B0–B4 + Proposed comparison and establish origin value, collateral-denial behavior, greedy quality, and exact optimum parity. C5C therefore spends the laptop budget on the two exact methods that matter for the scalability claim: OriginRepair-MQTT exact/pruned and B4 exact/unpruned.

Frozen C5C design:

- 40 deterministic-random cases = 4 scale profiles × seeds 42–51.
- 16 and 32 brokers.
- 250 and 500 publishers.
- Sparse and dense DAGs, exact/`+`/`#`/mixed filters, and a prefix-rewrite profile.
- 0%, 10%, 25%, and 50% origin-collision strata across the profiles.
- Explicit path-admission caps inherited from C5B: sparse ≤16 source-to-sink paths, dense ≤32. This prevents accidental exponential path explosion without truncating any admitted scenario.
- Proposed and B4 must return the same exact weighted cost and edit count on every scenario.
- Every SAT repair is independently re-verified by the canonical semantic oracle.
- Each exact method runs in a **fresh Python process**. Runtime is measured inside the worker; the parent process samples the worker's peak RSS. This avoids cross-method Python allocator carry-over in the memory measurements.
- 600-second per-method watchdog. A timeout is retained as evidence and fails C5C rather than being silently discarded.

Stage 9 also replaces repeated candidate/path scanning inside `synthesize.py` with an exact observation-incidence index. Candidate semantics, pruning rule, path-cut constraints, optimization objectives, and independent verification are unchanged. The full preflight regression suite must pass before C5C starts, and an explicit test compares the new blocker index against the original `candidate_blocks_path` oracle.

Run only:

```powershell
.\RUN_ORIGINREPAIR_C5C.ps1
```

Evidence is written to `results\c5c_scale_stress_v090` and is never overwritten. Durable partial method/scenario tables and per-worker logs are written throughout the run.
