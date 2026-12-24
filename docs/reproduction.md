# Reproduction instructions

Run experiments in a disposable copy of the repository, not the directory holding historical results. Some campaign drivers write to fixed `results/` paths. Preserve your reference copy and validate hashes before running anything.

## Current implementation regression

From the repository root, use Python 3.12 with the pinned `requirements.txt`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Main experiments

The CLI entry points below are present in the source. Use a **new** output directory in a disposable working copy.

| Campaign | Entry point |
|---|---|
| M1 | `python -m experiments.run_m1_repair --out reproduced/m1` |
| C2 | `python -m experiments.run_c2_hypothesis --out reproduced/c2` |
| C3 | `python -m experiments.run_c3_solver_correctness --out reproduced/c3` |
| C4A | `python -m experiments.run_c4a_mosquitto_handcases --out reproduced/c4a` |
| C4B | `python -m experiments.run_c4b_mosquitto_generated --out reproduced/c4b` |
| C5A | `python -m experiments.run_c5a_main_benchmark --out reproduced/c5a` |
| C5B | `python -m experiments.run_c5b_heterogeneous --out reproduced/c5b` |
| C5C | `python -m experiments.run_c5c_scale --out reproduced/c5c` |
| ORF/slack | `python -m experiments.run_novelty_extensions --freeze results/FREEZE_v100 --out reproduced/novelty` |

For broker replay, install Mosquitto and use a local test environment (December campaigns used Mosquitto 2.1.2). Consult the driver arguments and the original stage READMEs. Historical freeze reproduction requires complete experiment outputs; do not run the final-freeze script against the curated subset and claim full archived checksum parity.

## Additional campaigns

The structural, adversarial, and MQTT lifecycle drivers are in `experiments/run_r1c1_*.py`, `run_r1c2*.py`, and `run_r1c4_*.py`. These are the retained historical campaign identifiers. Drivers that write fixed result paths must be run only in a separate disposable workspace. Historical validation scripts in `validation/` may also write to fixed paths and may require the exact original revision hashes. Do not run integration or patch installers against the current code.

C5D/C4C and C5E use their own exact historical execution source sets in `historical_sources/C5D_C4C` and `historical_sources/C5E`. From each respective source root in a disposable copy, with the appropriate Python environment:

```powershell
python -m experiments.run_r1c3 --tier all --reps 3 --out reproduced/c5d_c4c
python -m experiments.run_r1c5 --out reproduced/c5e
```

The second command is run only in the C5E root. Its recorded additional solver dependencies include OR-Tools 9.14.6206 and python-sat 1.9.dev4; the full installed distribution record is in the C5E design JSON. These are not required to run the active implementation regression. Historical source hashes were checked against 22 C5D/C4C entries and 24 C5E entries.

## Figure reproduction

Use a separate environment with `figures/requirements.txt`; plotting pins intentionally differ from the solver environment. Run from the repository root:

```powershell
py -3.12 -m venv .venv-figures
.\.venv-figures\Scripts\python.exe -m pip install -r figures\requirements.txt
.\.venv-figures\Scripts\python.exe figures\regenerate.py --out reproduced\figures
```

Reference validation previously achieved byte-identical PNG outputs for all seven figures in the original plotting environment. Font and rendering version differences can affect pixel equality. The scripts do not overwrite the references. The empirical CSVs are included; conceptual figures 1 and 2 are programmatically drawn.

## Important interpretation

Historical timing and memory are machine-specific measurements, not expected exact byte-for-byte outputs on another machine. Reproducing semantic decisions, solver objectives and recorded-data figures are distinct tasks. No full experimental rerun is claimed by the release integrity check.
