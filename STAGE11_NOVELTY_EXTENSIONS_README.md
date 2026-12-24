# OriginRepair-MQTT Stage 11 — Post-Freeze Novelty Extensions v1.1

This update is deliberately **non-invasive** with respect to the final `FREEZE_v100` evidence. It adds new modules and tests but does not change the frozen semantic kernel, exact solver, benchmark generators, or authoritative experimental results.

## Added scientific/engineering contributions

1. **Origin-Repairability Frontier (ORF)** and **repairability slack**
   - `originrepair/frontier.py`
   - Finds the last aligned separable observation and the first aligned indistinguishable observation.
   - Reports which configured repair sites remain separable and how many are available before collapse.

2. **Machine-checkable repair evidence certificates**
   - `originrepair/certificates.py`
   - SAT certificate checker independently validates scenario hash, legal selected edits, objective totals, repaired-scenario hash, and post-repair specification without re-running optimization.
   - Structural-unseparability certificate independently checks the origin-indistinguishability condition for constrained downstream repair. It is intentionally not described as a generic SMT proof certificate.

3. **Concrete Mosquitto ACL repair patches**
   - `originrepair/repair_patch.py`
   - Converts selected frozen repair edits into before/after ACL files plus unified `.patch` files for the already-supported Mosquitto replay subset.
   - Fails closed if a scenario cannot be represented exactly by the existing Mosquitto adapter.

4. **Derived ORF evaluation over frozen evidence**
   - C2: 50 paired flows (40 collision + 10 separable controls).
   - C3: 120 paired flows.
   - C5B: all 540 frozen origin-collision pairs recovered by `(subscriber, source topic)` matching.
   - No frozen result is regenerated or modified.

5. **Ten deployable patch examples tied to real-broker evidence**
   - One C4B case per semantic variant.
   - Uses the exact selected repair IDs already recorded in `FREEZE_v100/evidence/c4b/repairs.csv`.
   - Each example is linked to the corresponding 4/4 model-to-Mosquitto agreement decisions already frozen in C4B.

## Run

Extract this update directly over the existing project root and allow new files to be added:

`<original-project-directory>`

Then run exactly:

```powershell
.\RUN_ORIGINREPAIR_NOVELTY_EXTENSIONS.ps1
```

The existing 89 tests plus 8 new extension tests should produce **97 passed** before the extension runner starts.

## New result directory

`results\novelty_extensions_v110`

The runner refuses to overwrite it. It contains:

- `summary.json`
- `checksums_sha256.txt`
- `origin_repairability_frontiers.csv`
- `origin_repairability_frontier_summary.json`
- `m1_extension\origin_repairability_frontier.json`
- `m1_extension\sat_repair_certificate.json`
- `m1_extension\sat_repair_certificate_check.json`
- `m1_extension\downstream_structural_unseparability_certificate.json`
- `m1_extension\downstream_structural_unseparability_certificate_check.json`
- `m1_extension\mosquitto_acl_patch\...`
- `mosquitto_patch_validation.csv`
- `mosquitto_acl_patches\<variant>__<case>\...` for 10 C4B semantic variants

## Expected scientific checkpoint

A successful run should report approximately:

- M1 ORF: `frontier_detected`, repairability slack `1`
- M1 SAT certificate check: PASS
- M1 structural downstream-UNSAT certificate check: PASS
- Frozen ORF analysis: `710` paired flows, `690` frontier detections, `20` no-collapse controls
- C5B collision ORF: `540/540`
- Concrete Mosquitto ACL patch examples: `10/10` variants
- Frozen real-broker support for those examples: `40/40` decisions
- `NOVELTY EXTENSIONS v1.1: PASS`

## Claim discipline

- ORF/slack results are **derived analyses over already frozen scenarios**, not a new independent deployment corpus.
- The structural UNSAT certificate verifies the paper's local-observation unseparability condition; it is **not** a generic proof certificate for arbitrary SMT instances.
- ACL patches apply only to the same Mosquitto replay subset already validated by OriginRepair-MQTT.
- `FREEZE_v100` remains the authoritative experimental freeze for v1.0. Stage 11 should be frozen separately only after its outputs are reviewed and accepted.
