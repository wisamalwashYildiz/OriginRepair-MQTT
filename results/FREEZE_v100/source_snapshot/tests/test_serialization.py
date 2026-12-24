from pathlib import Path

from originrepair.model import load_scenario, scenario_from_dict

ROOT = Path(__file__).resolve().parents[1]


def test_canonical_round_trip_hash():
    s1 = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    s2 = scenario_from_dict(s1.canonical_dict())
    assert s1.stable_hash() == s2.stable_hash()
