from __future__ import annotations

import hashlib
import json
from pathlib import Path

from originrepair.finalize import (
    choose_existing,
    compare_c5c_semantics,
    parse_checksum_manifest,
    verify_checksum_manifest,
    write_checksums,
)


def test_parse_checksum_manifest_accepts_standard_format():
    digest = "a" * 64
    assert parse_checksum_manifest(f"{digest}  nested/file.txt\n") == [(digest, "nested/file.txt")]


def test_checksum_manifest_roundtrip(tmp_path: Path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "b.txt").write_text("beta", encoding="utf-8")
    count = write_checksums(tmp_path, tmp_path / "checksums_sha256.txt")
    audit = verify_checksum_manifest(tmp_path)
    assert count == 2
    assert audit is not None and audit.ok and audit.verified == 2


def test_checksum_manifest_detects_mutation(tmp_path: Path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    write_checksums(tmp_path, tmp_path / "checksums_sha256.txt")
    (tmp_path / "a.txt").write_text("changed", encoding="utf-8")
    audit = verify_checksum_manifest(tmp_path)
    assert audit is not None and not audit.ok and audit.mismatched == ("a.txt",)


def test_choose_existing_uses_precedence(tmp_path: Path):
    (tmp_path / "old").mkdir()
    (tmp_path / "new").mkdir()
    assert choose_existing(tmp_path, ["new", "old"]) == tmp_path / "new"


def _make_c5c_dir(root: Path, runtime_value: str) -> Path:
    (root / "scenarios").mkdir(parents=True)
    (root / "scenarios" / "001_case.json").write_text('{"x":1}\n', encoding="utf-8")
    header = "index,method,scenario_hash,status,weighted_cost,edit_count,candidate_count,generated_candidate_count,pruned_candidate_count,z3_constraints,z3_variables,solver_runtime_ms\n"
    row = f"1,Proposed,h,sat,1,1,2,3,1,4,2,{runtime_value}\n"
    (root / "method_results.csv").write_text(header + row, encoding="utf-8")
    return root


def test_c5c_semantic_parity_ignores_runtime_only_change(tmp_path: Path):
    a = _make_c5c_dir(tmp_path / "v090", "10.0")
    b = _make_c5c_dir(tmp_path / "v091", "12.0")
    result = compare_c5c_semantics(a, b)
    assert result["passed"] is True
    assert result["scenario_files_equal"] is True
    assert result["method_rows_compared"] == 1


def test_c5c_semantic_parity_detects_solution_change(tmp_path: Path):
    a = _make_c5c_dir(tmp_path / "v090", "10.0")
    b = _make_c5c_dir(tmp_path / "v091", "12.0")
    text = (b / "method_results.csv").read_text(encoding="utf-8").replace(",1,1,2,3,1,4,2,12.0", ",2,1,2,3,1,4,2,12.0")
    (b / "method_results.csv").write_text(text, encoding="utf-8")
    result = compare_c5c_semantics(a, b)
    assert result["passed"] is False
