# Stage 5.3 — Rewrite replay subscription hotfix

This patch fixes C4A repaired replay for bridge-prefix rewrite cases.

The prior adapter selected the subscriber filter from `explain_flow(...).final_topic`.
For a correctly repaired forbidden flow blocked before the bridge, the witness has no
final topic, so the adapter incorrectly fell back to the original pre-rewrite topic and
failed before making a broker observation.

The patched adapter projects the flow topic through bridge topology and prefix mappings
while deliberately ignoring ACL decisions only for subscriber setup. Authorization
prediction and replay security decisions remain unchanged.

The C4A runner writes to `results/c4a_mosquitto_handcases_v053` to preserve the partial
Stage 5.2 replay as diagnostic evidence.
