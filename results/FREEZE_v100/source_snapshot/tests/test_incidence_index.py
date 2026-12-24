from originrepair.heterogeneous_benchmark import make_heterogeneous_case
from originrepair.synthesize import (
    _blocker_index,
    _path_bank,
    candidate_blocks_path,
    generate_candidates,
)


def test_incidence_index_matches_bruteforce_candidate_path_semantics():
    # A nontrivial wildcard/DAG case catches accidental divergence between the
    # optimized C5C incidence index and the frozen candidate_blocks_path oracle.
    s = make_heterogeneous_case(42, "h5_b8_p50_dense_hash_c50_weighted")
    candidates = generate_candidates(s, mode="unpruned")
    bank, _ = _path_bank(s)
    indexed = _blocker_index(candidates, bank)
    for flow in list(s.required_flows[:2]) + list(s.forbidden_flows[:2]):
        for path, ids in zip(bank[flow.key()], indexed[flow.key()]):
            brute = {c.id for c in candidates if candidate_blocks_path(c, path)}
            assert ids == brute
