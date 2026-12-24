# OriginRepair-MQTT Stage 7 — C5A Medium Main Benchmark

This stage starts the manuscript-oriented synthetic evaluation after C4B established
real Mosquitto semantic fidelity.

## Design

- 100 deterministic scenarios: 5 workload profiles × 2 semantic classes × seeds 42–51.
- Profiles cover 2/4/8/16 brokers, 10/25/50/100 publishers, exact/wildcard/rewrite
  semantics, and a 16-broker two-path DAG stress profile.
- Classes:
  - `collision`: required and forbidden origins collapse to the same bridge-local
    observation. B1 should be UNSAT and B2 should report an origin-erased conflict.
  - `separable`: downstream topic repair is feasible but costs 5× the local ACL
    alternative and deliberately blocks metadata-declared benign background traffic.
- Methods: B0, B1, B2, B3, B4, and OriginRepair-MQTT exact/pruned.
- Every SAT repair is independently re-verified by the canonical semantic verifier.
- B3 uses the same frozen greedy rule but now evaluates a precomputed path bank, then
  independently re-verifies the final result. This is an implementation optimization,
  not a baseline-definition change.

## Evidence

The runner writes:

- `scenarios_manifest.csv`
- `method_results.csv`
- `scenario_results.csv`
- `summary_tables.csv`
- `statistics.json`
- `summary.json`
- `environment.json`
- canonical scenario JSON files
- `checksums_sha256.txt`

Runtime comparisons are paired by scenario. The runner records wall time and an observed
process RSS peak. RSS is a sampled process-level diagnostic, not a hardware-independent
formal memory bound.

## Run

```powershell
.\RUN_ORIGINREPAIR_C5A.ps1
```

Do not delete or overwrite prior result directories.
