# OriginRepair-MQTT Stage 8 — C5B heterogeneous randomized benchmark

C5B strengthens the medium-scale evidence before the 250/500-publisher scale study.

Why this stage exists: C5A was a valid controlled scaling experiment, but its ten seeds changed topic names/order while retaining the same graph shape and candidate counts within each profile/class. C5B therefore makes each seed change the actual DAG, subscriber allocation, colliding origin pairs, and topic-filter mix.

Frozen design:

- 80 deterministic-random scenarios = 8 strata x seeds 42–51.
- 4, 8, and 16 brokers; 25, 50, and 100 publishers.
- Random sparse/dense DAGs with an explicit 2–32 source-to-sink path admission bound.
- 0%, 10%, 25%, and 50% collision strata (rate is the fraction of forbidden origins deliberately paired with a required origin on the same subscriber/topic observation).
- Exact, `+`, `#`, mixed subscription filters, and selected prefix-rewrite strata.
- Uniform and operationally weighted repair-cost strata.
- B0–B4 plus OriginRepair-MQTT exact/pruned.
- Every SAT repair is independently re-verified.
- Proposed and B4 must match exact weighted cost and edit count on every scenario.
- Zero-collision controls preserve benign background traffic so collateral denial can be measured.

Stage 8 also implements the already-planned third exact-solver tie-break: after minimum weighted cost and minimum edit count, prefer earlier predeclared repair sites. All generators list the source-local publisher ACL before downstream bridge ACLs, so uniform-cost ties are deterministic and upstream/locality-preferred.

Run only:

```powershell
.\RUN_ORIGINREPAIR_C5B.ps1
```

Evidence is written to `results\c5b_heterogeneous_main_v080` and is never overwritten.
