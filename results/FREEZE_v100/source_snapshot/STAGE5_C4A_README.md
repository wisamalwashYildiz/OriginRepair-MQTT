# OriginRepair-MQTT Stage 5 / C4A

This update adds the first real-broker checkpoint. It intentionally runs a small, auditable hand-case suite before the planned >=100 generated replay decisions.

## Scientific purpose

C4A validates that the frozen Python semantics agree with real local Eclipse Mosquitto for the supported subset: exact topics, `+`/`#` filters, directed bridges, local/remote prefix rewrites, multi-hop forwarding, source-side repair, and a topic-distinguishable downstream repair.

Every deployment is fresh. Required traffic is replayed first and must arrive before any missing forbidden message is accepted as a security block. This prevents broker/bridge startup failure from being misreported as an authorization decision.

## Run

If Mosquitto is not installed:

```powershell
.\INSTALL_MOSQUITTO_WINDOWS.ps1
```

Then:

```powershell
.\RUN_ORIGINREPAIR_C4A.ps1
```

Expected result: all tests pass, 10 fresh Mosquitto deployments are created, 20/20 predicted delivery decisions agree with observation, baseline forbidden traffic is observed in all 5 vulnerable cases, and repaired forbidden traffic is blocked in all 5 repaired cases.

Evidence is written to `results/c4a_mosquitto_handcases/` and the runner refuses to overwrite an existing authoritative replay directory.
