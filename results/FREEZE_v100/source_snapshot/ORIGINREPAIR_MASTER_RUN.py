from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

from originrepair.evidence import environment_manifest, write_json

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def run(cmd: list[str]) -> None:
    print("\n>", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> int:
    RESULTS.mkdir(exist_ok=True)
    print("============================================================")
    print("OriginRepair-MQTT v0.3 — semantic freeze + M1 + C2 pilot")
    print("============================================================")
    print(f"Project: {ROOT}")
    print(f"Python : {sys.executable}")
    print(f"PYTHONHASHSEED={os.environ.get('PYTHONHASHSEED')}")

    if sys.version_info[:2] != (3, 12):
        print("WARNING: the frozen plan targets Python 3.12.x.")

    write_json(RESULTS / "environment.json", environment_manifest(ROOT))
    status = {
        "stage": "c2_hypothesis_pilot",
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "tests_passed": False,
        "stage1_microcase_passed": False,
        "m1_repair_passed": False,
        "c2_passed": False,
        "c2_frozen": False,
    }
    write_json(RESULTS / "master_status.json", status)

    try:
        run([sys.executable, "-m", "pytest", "-q"])
        status["tests_passed"] = True
        write_json(RESULTS / "master_status.json", status)

        run([sys.executable, "-m", "experiments.run_microcases", "--out", "results/microcases"])
        status["stage1_microcase_passed"] = True
        write_json(RESULTS / "master_status.json", status)

        run([sys.executable, "-m", "experiments.run_m1_repair", "--out", "results/m1_repair_v03"])
        status["m1_repair_passed"] = True
        write_json(RESULTS / "master_status.json", status)

        run([sys.executable, "-m", "experiments.run_c2_hypothesis", "--out", "results/c2_hypothesis"])
        status["c2_passed"] = True
        status["c2_frozen"] = True
        status["completed_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(RESULTS / "master_status.json", status)
    except subprocess.CalledProcessError as exc:
        status["completed_utc"] = datetime.now(timezone.utc).isoformat()
        status["failure_returncode"] = exc.returncode
        write_json(RESULTS / "master_status.json", status)
        print("\nMASTER RUN: FAIL — do not proceed to randomized benchmark generation.")
        return exc.returncode or 1

    print("\nC2: PASS / FROZEN")
    print("Next scientific step: Stage 4 randomized repairable/unrepairable benchmark generator and B0-B4 matrix.")
    print("Status file: results/master_status.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
