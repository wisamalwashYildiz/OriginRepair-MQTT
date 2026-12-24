from pathlib import Path

from originrepair.frontier import analyze_frontier, structural_unseparability_at_sites
from originrepair.generate import make_separable_control
from originrepair.model import load_scenario

ROOT = Path(__file__).resolve().parents[1]


def test_m1_origin_repairability_frontier_and_slack():
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    frontier = analyze_frontier(scenario, scenario.required_flows[0], scenario.forbidden_flows[0])
    assert frontier.status == "frontier_detected"
    assert frontier.last_separable_index == 0
    assert frontier.first_indistinguishable_index == 1
    assert frontier.repairability_slack == 1
    assert frontier.separable_repair_sites == ("B1.publisher_acl",)
    assert frontier.indistinguishable_repair_sites == ("B2.bridge_acl",)


def test_separable_control_has_no_origin_collapse_frontier():
    scenario = make_separable_control(142)
    frontier = analyze_frontier(scenario, scenario.required_flows[0], scenario.forbidden_flows[0])
    assert frontier.status == "no_collapse_on_aligned_path"
    assert frontier.repairability_slack == 2
    assert frontier.indistinguishable_repair_sites == ()


def test_structural_unseparability_is_site_scoped():
    scenario = load_scenario(ROOT / "scenarios" / "m1_origin_collision.yaml")
    frontier = analyze_frontier(scenario, scenario.required_flows[0], scenario.forbidden_flows[0])
    downstream, violations = structural_unseparability_at_sites(frontier, ["B2.bridge_acl"])
    upstream, upstream_violations = structural_unseparability_at_sites(frontier, ["B1.publisher_acl"])
    assert downstream is True
    assert violations == ()
    assert upstream is False
    assert upstream_violations == ("B1.publisher_acl",)
