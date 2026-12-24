# OriginRepair-MQTT

Exact and preservation-safe access-control repair under publisher-origin loss in bridged MQTT-based IoT systems.

OriginRepair-MQTT models origin-sensitive delivery paths, diagnoses origin-repairability frontiers, synthesizes deny-only ACL repairs with lexicographic exact optimization, independently verifies required and forbidden flows, and supports a guarded Mosquitto translation subset.

**Release candidate v2.0.0 — not an approved public release yet.** The repository separates current implementation, historical execution snapshots, experimental records, and figure-generation sources.

## Start here

- `originrepair/`: current implementation (28 Python modules).
- `tests/`: regression tests; 221 passed on the private staged Windows environment.
- `experiments/`: experimental campaign drivers.
- `results/`: selected historical scenario, method, repair, and observation records.
- `historical_sources/`: recovered historical execution source sets for C5D/C4C and C5E.
- `validation/`: standalone validation scripts and input records.
- `figures/`: seven paper figures, original filenames, Python plotting scripts, and data.
- `provenance/`: release integrity and historical manifest context.
- [Reproduction instructions](docs/reproduction.md)
- [Evidence and scope](docs/evidence.md)

## Verify and test

Use Python 3.12; the measured environment used Python 3.12.10. Install the pinned dependencies in a fresh virtual environment:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\verify_release.py
.\.venv\Scripts\python.exe -m pytest
```

The recorded regression count is evidence of the private staged source, not a claim that this public candidate has already been independently tested on a clean installation.

## Scope and safety

Broker replay uses synthetic local credentials and local test brokers only. Never deploy these credentials or test broker configurations in a real network. Raw broker passwords, configurations, process logs, downloaded patch archives and private machine paths are omitted from this release candidate. Historical data are not altered except explicitly documented path redactions. Original historical checksum manifests describe the full private evidence and cannot be used as complete manifests of this curated subset.

License and permanent citation metadata await author approval before publication.
