# OriginRepair-MQTT Stage 4 / C3 update

This update advances the frozen implementation plan from the C2 controlled hypothesis pilot to the C3 exact-solver correctness checkpoint.

It adds:

- six deterministic small exact benchmark families (60 cases total, seeds 42-51),
- multiple forbidden flows and multi-edit optimal repairs,
- alternate-path cases that require cutting two independent delivery paths,
- constrained-UNSAT cases with a relaxed SAT counterpart,
- wildcard and topic-rewrite cases,
- cyclic bridge stress cases,
- B0 no-repair and B3 greedy first-block baseline helpers,
- proposed-vs-B4-vs-exhaustive optimum/status parity checks,
- independent post-repair verification for every SAT exact result.

Run only:

```powershell
.\RUN_ORIGINREPAIR_C3.ps1
```

The runner first executes the complete test suite, then rechecks M1 and C2 under the current code, and finally runs C3. Evidence is written under `results/c3_solver_correctness` without deleting earlier result folders.

C3 is a correctness benchmark, not the large performance study. The instances are intentionally small enough for exhaustive enumeration of the complete B4 candidate set. Do not use its sub-millisecond/millisecond runtimes as manuscript scalability evidence.
