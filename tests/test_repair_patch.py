from pathlib import Path

from originrepair.model import load_scenario
from originrepair.repair_patch import build_mosquitto_acl_patch_bundle, verify_patch_bundle
from originrepair.synthesize import solve_exact_repair

ROOT = Path(__file__).resolve().parents[1]


def test_m1_concrete_mosquitto_acl_patch_contains_selected_deny(tmp_path):
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(scenario, mode="pruned")
    bundle_dir = tmp_path / "patch"
    build_mosquitto_acl_patch_bundle(scenario, result.selected, bundle_dir)
    after = (bundle_dir / "B1_acl_after.txt").read_text(encoding="utf-8")
    patch = (bundle_dir / "B1_acl.patch").read_text(encoding="utf-8")
    assert "user pub_bad" in after
    assert "topic deny plant/temperature" in after
    assert "+topic deny plant/temperature" in patch


def test_patch_bundle_checksums_verify(tmp_path):
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    result = solve_exact_repair(scenario, mode="pruned")
    bundle_dir = tmp_path / "patch"
    build_mosquitto_acl_patch_bundle(scenario, result.selected, bundle_dir)
    checked = verify_patch_bundle(bundle_dir)
    assert checked["passed"] is True
    assert len(checked["checks"]) == 3
