# OriginRepair-MQTT Stage 9.1 — C5C RSS Measurement Hotfix

## Why this hotfix exists

C5C v0.9.0 correctly completed all 40 exact scale scenarios and produced valid runtime, optimality, verification, and candidate-reduction evidence. However, its parent process sampled only the PID returned by `subprocess.Popen`. On Windows, `.venv\\Scripts\\python.exe` may act as a small virtual-environment redirector/launcher, so the reported ~4 MiB RSS values are not sufficiently trustworthy as the Python+Z3 solver working set.

## What changes

* The exact worker now samples **its own process RSS from inside the executing Python interpreter** every 10 ms using `psutil.Process(os.getpid())`.
* It records initial RSS, absolute peak RSS, peak-minus-initial delta, and sample count.
* The parent still records its launcher-PID RSS only as a diagnostic field; it no longer overwrites the authoritative worker RSS.
* C5C output is versioned to `results/c5c_scale_stress_v091` so v0.9.0 evidence remains untouched.
* The 40 scenarios, exact repair semantics, pruning, Z3 objective, timeout, and independent re-verification are unchanged.

## Run

```powershell
.\\RUN_ORIGINREPAIR_C5C.ps1
```

Expected regression count after this hotfix: **83 tests**.

Treat v0.9.1 as the authoritative C5C memory evidence. The v0.9.0 runtime/solver evidence remains useful, but its RSS columns should not be used in the manuscript.
