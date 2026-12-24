from __future__ import annotations

import argparse
import json
from pathlib import Path

from originrepair.model import load_scenario
from originrepair.verify import verify_scenario


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="scenarios/m1_origin_collision.yaml")
    parser.add_argument("--out", default="results/microcases")
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    report = verify_scenario(scenario)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "m1_verification.json"
    path.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True), encoding="utf-8")

    print("=== OriginRepair-MQTT M1 vulnerable microcase ===")
    print(f"scenario_hash: {report.scenario_hash}")
    print(f"required delivered: {sum(x.delivered for x in report.required)}/{len(report.required)}")
    print(f"forbidden delivered: {sum(x.delivered for x in report.forbidden)}/{len(report.forbidden)}")
    print("Expected at this stage: required=1/1 and forbidden=1/1 (the vulnerability is present).")
    print(f"evidence: {path}")

    # Stage 1 pilot passes only if the scenario exhibits the intended vulnerability.
    ok = (
        len(report.required) == 1
        and report.required[0].delivered
        and len(report.forbidden) == 1
        and report.forbidden[0].delivered
    )
    print(f"M1 vulnerable-state pilot: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
