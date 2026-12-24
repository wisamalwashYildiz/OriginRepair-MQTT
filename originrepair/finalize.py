from __future__ import annotations

import csv
import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class ChecksumAudit:
    manifest: str
    entries: int
    verified: int
    missing: tuple[str, ...]
    mismatched: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.missing and not self.mismatched and self.entries == self.verified

    def to_dict(self) -> dict:
        return {
            "manifest": self.manifest,
            "entries": self.entries,
            "verified": self.verified,
            "missing": list(self.missing),
            "mismatched": list(self.mismatched),
            "ok": self.ok,
        }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_checksum_manifest(text: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise ValueError(f"invalid checksum line: {raw!r}")
        digest, rel = parts
        digest = digest.strip().lower()
        rel = rel.strip().replace("\\", "/")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"invalid SHA-256 digest: {digest!r}")
        rows.append((digest, rel))
    return rows


def verify_checksum_manifest(directory: Path) -> ChecksumAudit | None:
    manifest = directory / "checksums_sha256.txt"
    if not manifest.is_file():
        return None
    entries = parse_checksum_manifest(manifest.read_text(encoding="utf-8"))
    missing: list[str] = []
    mismatched: list[str] = []
    verified = 0
    for expected, rel in entries:
        target = directory / Path(rel)
        if not target.is_file():
            missing.append(rel)
            continue
        actual = sha256_file(target)
        if actual != expected:
            mismatched.append(rel)
            continue
        verified += 1
    return ChecksumAudit(
        manifest=str(manifest),
        entries=len(entries),
        verified=verified,
        missing=tuple(missing),
        mismatched=tuple(mismatched),
    )


def choose_existing(root: Path, candidates: Iterable[str], *, required: bool = True) -> Path | None:
    for rel in candidates:
        path = root / rel
        if path.exists():
            return path
    if required:
        raise FileNotFoundError("none of the expected paths exist: " + ", ".join(str(root / x) for x in candidates))
    return None


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def write_csv(path: Path, rows: list[dict], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows and fieldnames is None:
        path.write_text("", encoding="utf-8")
        return
    fields = fieldnames or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def copy_tree_filtered(src: Path, dst: Path) -> None:
    def ignore(_dir: str, names: list[str]) -> set[str]:
        return {
            n for n in names
            if n in {"__pycache__", ".pytest_cache", ".idea", ".git", ".venv"}
            or n.endswith(".pyc")
        }
    shutil.copytree(src, dst, ignore=ignore)


def snapshot_source(project_root: Path, dst: Path) -> list[str]:
    dst.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for dirname in ("originrepair", "experiments", "tests", "scenarios"):
        src = project_root / dirname
        if src.is_dir():
            copy_tree_filtered(src, dst / dirname)
            copied.append(dirname + "/")
    for name in (
        "requirements.txt",
        "pytest.ini",
        "README.md",
        ".gitignore",
        "ORIGINREPAIR_MASTER_RUN.py",
        "SETUP_ORIGINREPAIR.ps1",
    ):
        src = project_root / name
        if src.is_file():
            shutil.copy2(src, dst / name)
            copied.append(name)
    for pattern in ("RUN_ORIGINREPAIR_*.ps1", "STAGE*_README.md", "STAGE*.md"):
        for src in sorted(project_root.glob(pattern)):
            if src.is_file() and src.name not in copied:
                shutil.copy2(src, dst / src.name)
                copied.append(src.name)
    return copied


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def compare_c5c_semantics(v090: Path, v091: Path) -> dict:
    result = {
        "v090_present": v090.is_dir(),
        "v091_present": v091.is_dir(),
        "scenario_files_equal": None,
        "scenario_count": 0,
        "method_rows_compared": 0,
        "semantic_columns_equal": None,
        "semantic_columns": [
            "scenario_hash",
            "status",
            "weighted_cost",
            "edit_count",
            "candidate_count",
            "generated_candidate_count",
            "pruned_candidate_count",
            "z3_constraints",
            "z3_variables",
        ],
        "passed": None,
    }
    if not v090.is_dir() or not v091.is_dir():
        return result

    s90 = sorted((v090 / "scenarios").glob("*.json"))
    s91 = sorted((v091 / "scenarios").glob("*.json"))
    same_scenarios = len(s90) == len(s91) and all(a.name == b.name and a.read_bytes() == b.read_bytes() for a, b in zip(s90, s91))
    result["scenario_count"] = len(s90)
    result["scenario_files_equal"] = same_scenarios

    r90 = _read_csv_rows(v090 / "method_results.csv")
    r91 = _read_csv_rows(v091 / "method_results.csv")
    key = lambda r: (r.get("index", ""), r.get("method", ""))
    d90 = {key(r): r for r in r90}
    d91 = {key(r): r for r in r91}
    columns = result["semantic_columns"]
    same_rows = d90.keys() == d91.keys()
    same_values = same_rows and all(
        all(str(d90[k].get(c, "")) == str(d91[k].get(c, "")) for c in columns)
        for k in d90
    )
    result["method_rows_compared"] = len(d90) if same_rows else 0
    result["semantic_columns_equal"] = same_values
    result["passed"] = bool(same_scenarios and same_values)
    return result


def write_checksums(root: Path, out_file: Path) -> int:
    rows: list[str] = []
    out_resolved = out_file.resolve()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.resolve() == out_resolved:
            continue
        rows.append(f"{sha256_file(path)}  {path.relative_to(root).as_posix()}")
    out_file.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return len(rows)
