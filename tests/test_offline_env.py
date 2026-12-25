"""The lock behind the offline environment, and the check of its local wheels."""

import hashlib
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("offline_env", Path("scripts/offline_env.py"))
offline_env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(offline_env)


def test_every_lock_line_is_read_and_covers_the_direct_dependencies():
    text = offline_env.LOCK.read_text("utf-8")
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    names = {name.split("==")[0] for name in offline_env.locked(text).values()}
    assert len(names) == len(lines)
    assert {"mcp", "pydantic", "pytest", "ruff", "mypy", "setuptools", "wheel"} <= names


def test_a_changed_or_absent_wheel_is_missing(tmp_path):
    good = hashlib.sha256(b"good").hexdigest()
    lock = tmp_path / "x.lock"
    lock.write_text(f"a==1 --hash=sha256:{good}\n", encoding="utf-8")
    assert offline_env.missing(lock, tmp_path) == ["a==1"]
    (tmp_path / "a-1-py3-none-any.whl").write_bytes(b"bad")
    assert offline_env.missing(lock, tmp_path) == ["a==1"]
    (tmp_path / "a-1-py3-none-any.whl").write_bytes(b"good")
    assert offline_env.missing(lock, tmp_path) == []
