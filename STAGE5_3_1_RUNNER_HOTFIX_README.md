# OriginRepair-MQTT Stage 5.3.1 runner hotfix

This hotfix corrects only the C4A PowerShell runner output directory.

The Stage 5.3 package correctly patched the Mosquitto adapter but accidentally packaged an older runner that still targeted:

`results/c4a_mosquitto_handcases`

Stage 5.3.1 changes the authoritative retry destination to:

`results/c4a_mosquitto_handcases_v053`

No model, solver, verifier, Mosquitto adapter, test, or scenario semantics are changed.
Previous C4A directories are preserved and must not be deleted or overwritten.
