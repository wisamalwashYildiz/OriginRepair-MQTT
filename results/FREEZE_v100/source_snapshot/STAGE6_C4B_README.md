# OriginRepair-MQTT Stage 6 — C4B generated real-Mosquitto replay

This update starts the proposal's >=100-scenario real-broker replay subset after C4A passed 20/20 hand-case decisions.

## Frozen C4B corpus

- 100 deterministic scenarios (seeds 42–51 x 10 structural variants)
- 200 fresh Mosquitto deployments (baseline + repaired)
- 400 flow decisions (one required + one forbidden per deployment)
- 2–4 brokers
- exact topic filters, `+`, `#`, prefix rewriting, multi-hop bridges
- origin-collision cases and topic-separable negative controls
- collision cases use the origin-aware exact repair
- separable controls use downstream-only exact repair

Variant distribution is exactly 10 cases each:

1. collision_exact_2broker
2. collision_exact_3broker
3. collision_exact_4broker
4. collision_plus_2broker
5. collision_hash_3broker
6. collision_rewrite_2broker
7. separable_plain_2broker
8. separable_plain_3broker
9. separable_rewrite_2broker
10. separable_wildcard_3broker

Broker-count distribution: 50 two-broker, 40 three-broker, 10 four-broker scenarios.

## Safety / evidence rules

Every fresh deployment tests its required flow first. If required traffic does not traverse, the run aborts instead of interpreting absent forbidden traffic as a successful security block.

The output directory is never overwritten. Progress tables are written after every completed scenario so a later infrastructure failure leaves auditable partial evidence.

With 400 decisions, the proposal's >=99.9% agreement threshold permits no mismatch: 399/400 is only 99.75%. Therefore C4B PASS requires 400/400 agreement, 200/200 required deliveries, 100/100 vulnerable baseline forbidden deliveries, and 100/100 blocked repaired forbidden deliveries.

## Run

```powershell
.\RUN_ORIGINREPAIR_C4B.ps1
```

The full regression suite should report **64 passed** before real replay begins. The run prints elapsed time and ETA after every scenario.

Final evidence is written to:

`results/c4b_mosquitto_generated_v060/`
