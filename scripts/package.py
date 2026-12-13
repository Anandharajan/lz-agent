"""Build the submission ZIP (cross-platform).

    python scripts/package.py --out dist

Includes source, fixtures, tests, docs, evidence and sample runs. Excludes virtual
environments, caches, build output, credentials and anything outside the project.
"""

from __future__ import annotations

import argparse
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE_TOP = {
    "README.md", "DEMO.md", "ACCEPTANCE_REPORT.md", "LICENSE", ".gitignore",
    "demo.py", "run_demo.ps1", "pyproject.toml",
    "requirements-dev.txt", "src", "tests", "tests_pytest", "examples", "evidence", "scripts",
    "docs", "policies", ".github", ".devcontainer", ".tflint.hcl", "aft", "deploy", "evals",
}
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv", "build", "dist",
                 ".git", ".idea", ".vscode"}
EXCLUDE_NAMES = {".env", ".coverage", "credentials.json", ".DS_Store", "real_inventory.csv", "onprem.csv"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".egg-info", ".pem", ".key"}


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if rel.parts[0] not in INCLUDE_TOP:
        return False
    if any(p in EXCLUDE_PARTS or p.endswith(".egg-info") for p in rel.parts):
        return False
    return path.name not in EXCLUDE_NAMES and path.suffix not in EXCLUDE_SUFFIXES


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--name", default="lz-agent-submission.zip")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / args.name
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and included(p))
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            zf.write(p, Path("lz-agent") / p.relative_to(ROOT))
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"{target}  files={len(files)}  sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
