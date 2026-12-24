import pytest

from originrepair.model import Bridge
from originrepair.mqtt_semantics import SemanticError, bridge_eligible, bridge_map


def test_identity_mapping():
    b = Bridge("b", "A", "B", "bridge", "plant/#")
    assert bridge_eligible(b, "plant/x")
    assert bridge_map(b, "plant/x") == "plant/x"


def test_prefix_mapping_outgoing():
    b = Bridge("b", "A", "B", "bridge", "#", "local/", "remote/")
    assert bridge_eligible(b, "local/a/b")
    assert bridge_map(b, "local/a/b") == "remote/a/b"


def test_nonmatching_bridge_is_rejected():
    b = Bridge("b", "A", "B", "bridge", "x/#")
    assert not bridge_eligible(b, "y/z")
    with pytest.raises(SemanticError):
        bridge_map(b, "y/z")
