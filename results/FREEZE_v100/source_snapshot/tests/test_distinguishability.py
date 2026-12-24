from pathlib import Path

from originrepair.distinguish import analyze_pair
from originrepair.model import load_scenario

ROOT = Path(__file__).resolve().parents[1]


def test_m1_localizes_origin_collapse_and_sites():
    s = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    w = analyze_pair(s, s.required_flows[0], s.forbidden_flows[0])
    assert w.has_origin_collapse
    assert w.first_distinguishable_index == 0
    assert w.first_collapse_index == 1

    sites = {x.site_id: x for x in w.site_assessments}
    assert sites["B1.publisher_acl"].classification == "separable"
    assert sites["B2.bridge_acl"].classification == "origin_indistinguishable"
