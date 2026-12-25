"""Build this project's Python environment without the internet.

``vendor/wheels`` holds a copy of every package in
``packaging/requirements/requirements-dev-windows.lock`` (Windows, Python 3.12). The
wheels are not in git: keep a copy of the folder with the backups.

    python scripts/offline_env.py check            # every locked wheel is there, hash right
    python scripts/offline_env.py create .venv-new # a new environment from the copies only
    python scripts/offline_env.py download         # fetch the locked wheels again (online)
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "packaging" / "requirements" / "requirements-dev-windows.lock"
WHEELS = ROOT / "vendor" / "wheels"


def locked(text: str) -> dict[str, str]:
    """``{sha256: "name==version"}`` of a lock with one hash per package."""
    rows = re.findall(r"^(\S+==\S+) --hash=sha256:([0-9a-f]{64})$", text, re.M)
    return {digest: name for name, digest in rows}


def missing(lock: Path = LOCK, wheels: Path = WHEELS) -> list[str]:
    """The locked packages without a wheel of the right hash."""
    have = {hashlib.sha256(p.read_bytes()).hexdigest() for p in wheels.glob("*.whl")}
    return sorted(name for digest, name in locked(lock.read_text("utf-8")).items()
                  if digest not in have)  # fmt: skip


def pip(python: Path | str, *args: str) -> None:
    subprocess.run(
        [str(python), "-m", "pip", "--disable-pip-version-check", *args], check=True, cwd=ROOT
    )


def create(target: Path) -> None:
    if target.exists():
        raise SystemExit(f"{target} exists already: choose a new folder")
    subprocess.run([sys.executable, "-m", "venv", str(target)], check=True)
    python = target / "Scripts" / "python.exe"
    pip(python, "install", "-q", "--no-index", "--find-links", str(WHEELS),
        "--require-hashes", "-r", str(LOCK))  # fmt: skip
    pip(python, "install", "-q", "--no-index", "--no-deps", "--no-build-isolation", "-e", ".")
    pip(python, "check")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("check", "create", "download"))
    parser.add_argument("target", nargs="?", type=Path, help="create: the new folder")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) or sys.platform != "win32":
        raise SystemExit("The local wheels are for Windows Python 3.12")
    if args.command == "download":
        WHEELS.mkdir(parents=True, exist_ok=True)
        pip(sys.executable, "download", "--no-deps", "--only-binary=:all:", "--require-hashes",
            "-d", str(WHEELS), "-r", str(LOCK))  # fmt: skip
    if gone := missing():
        raise SystemExit("No wheel with the locked hash in vendor/wheels: " + ", ".join(gone))
    if args.command == "create":
        if args.target is None:
            parser.error("create needs the new folder")
        create(args.target.resolve())
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
