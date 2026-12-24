from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from importlib import metadata

PACKAGE_NAMES = [
    "z3-solver",
    "networkx",
    "paho-mqtt",
    "PyYAML",
    "pandas",
    "numpy",
    "scipy",
    "statsmodels",
    "matplotlib",
    "pytest",
    "psutil",
]


def _version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def environment_manifest(project_root: Path) -> dict:
    try:
        git_commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=project_root, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        git_commit = None

    return {
        "python": sys.version,
        "python_executable": sys.executable,
        "pythonhashseed": os.environ.get("PYTHONHASHSEED"),
        "platform": platform.platform(),
        "processor": platform.processor(),
        "machine": platform.machine(),
        "git_commit": git_commit,
        "packages": {name: _version(name) for name in PACKAGE_NAMES},
    }


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
