from __future__ import annotations

from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Iterable

from .model import Scenario
from .mosquitto_adapter import render_acl_file, validate_replay_subset
from .synthesize import CandidateEdit, materialize_repair


def _sha256_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_mosquitto_acl_patch_bundle(
    scenario: Scenario,
    edits: Iterable[CandidateEdit],
    out_dir: str | Path,
) -> dict[str, Any]:
    """Compile selected abstract ACL-deny edits into concrete Mosquitto ACL diffs.

    This function is intentionally limited to the already validated Mosquitto
    replay subset.  It fails closed rather than approximating unsupported ACL
    semantics.
    """

    selected = sorted(list(edits), key=lambda x: x.id)
    if not selected:
        raise ValueError("patch bundle requires at least one selected repair edit")

    # Validate both source and repaired scenarios against the exact mapping used
    # by the real-broker replay harness.
    validate_replay_subset(scenario)
    repaired = materialize_repair(scenario, selected)
    validate_replay_subset(repaired)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)

    affected = sorted({x.broker for x in selected})
    files: list[dict[str, Any]] = []

    for broker in affected:
        before = render_acl_file(scenario, broker)
        after = render_acl_file(repaired, broker)
        patch = "".join(
            unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"{broker}/acl.before.txt",
                tofile=f"{broker}/acl.after.txt",
            )
        )

        before_path = out / f"{broker}_acl_before.txt"
        after_path = out / f"{broker}_acl_after.txt"
        patch_path = out / f"{broker}_acl.patch"
        before_path.write_text(before, encoding="utf-8")
        after_path.write_text(after, encoding="utf-8")
        patch_path.write_text(patch, encoding="utf-8")

        files.extend(
            [
                {"path": before_path.name, "sha256": _sha256_file(before_path)},
                {"path": after_path.name, "sha256": _sha256_file(after_path)},
                {"path": patch_path.name, "sha256": _sha256_file(patch_path)},
            ]
        )

    manifest = {
        "schema_version": "originrepair-mosquitto-acl-patch-v1.1",
        "scenario_hash_before": scenario.stable_hash(),
        "scenario_hash_after": repaired.stable_hash(),
        "affected_brokers": affected,
        "selected_edits": [x.to_dict() for x in selected],
        "files": files,
        "deployment_scope": (
            "Concrete Mosquitto ACL text for the frozen replay subset. The patch is not claimed to cover arbitrary "
            "broker plugins, payload-dependent rules, or unsupported MQTT authorization features."
        ),
    }
    payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    manifest_path = out / "repair_manifest.json"
    manifest_path.write_text(payload, encoding="utf-8")

    return {
        "out_dir": str(out),
        "manifest_path": str(manifest_path),
        "manifest_sha256": _sha256_text(payload),
        "manifest": manifest,
    }


def verify_patch_bundle(bundle_dir: str | Path) -> dict[str, Any]:
    bundle = Path(bundle_dir)
    manifest_path = bundle / "repair_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    checks: list[dict[str, Any]] = []
    for row in manifest.get("files", []):
        path = bundle / row["path"]
        actual = _sha256_file(path) if path.is_file() else None
        checks.append(
            {
                "path": row["path"],
                "exists": path.is_file(),
                "expected_sha256": row["sha256"],
                "actual_sha256": actual,
                "match": actual == row["sha256"],
            }
        )
    return {"passed": bool(checks) and all(x["match"] for x in checks), "checks": checks}
