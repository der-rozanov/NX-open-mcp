"""NXonaut's own version, and an optional notice when a newer release is on GitHub.

This fork asks nobody by default. Only with ``NXONAUT_UPDATE_REPO=<owner>/<repository>``
the sidecar asks GitHub for the latest release at most once a day, in the background,
and writes the answer to ``<workspace>/.nx-mcp/update-check.json``; the NX panel reads
that file and shows a line while a newer version exists. The request is one anonymous
GET of the public releases API: nothing about the user, NX or the parts is sent.
``nx_get_status`` gives the same line as ``workspace.update``.
``NXONAUT_UPDATE_CHECK=off`` turns it off. Never stops the server: errors are ignored.
"""

from __future__ import annotations

import importlib.metadata
import json
import logging
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

logger = logging.getLogger("nx_mcp")

REPO_ENV = "NXONAUT_UPDATE_REPO"
CHECK_FILE = "update-check.json"
CHECK_EVERY_SECONDS = 24 * 3600
SWITCH_ENV = "NXONAUT_UPDATE_CHECK"


def repo(variable: str = REPO_ENV) -> str | None:
    """The ``<owner>/<repository>`` in an environment variable, or None: ask nobody."""
    name = os.environ.get(variable, "").strip()
    return name if re.fullmatch(r"[\w.-]+/[\w.-]+", name) else None


def installed_version() -> str | None:
    """The NXonaut version of this installation: the extension's manifest.json (bundle
    root, or packaging/claude-desktop in a source checkout), else the package version."""
    root = Path(__file__).resolve().parents[3]
    for manifest in (
        root / "manifest.json",
        root / "packaging" / "claude-desktop" / "manifest.json",
    ):
        try:
            version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(version, str) and version:
            return version
    try:  # a plain pip install has no manifest
        return importlib.metadata.version("nx-mcp") or None
    except importlib.metadata.PackageNotFoundError:
        return None


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:4])


def newer(latest: str | None, installed: str | None) -> bool:
    """Whether release ``latest`` (``v0.2.2`` or ``0.2.2``) is newer than ``installed``."""
    if not latest or not installed:
        return False
    try:
        return _key(latest) > _key(installed)
    except ValueError:
        return False


def _file(workspace: Path) -> Path:
    return Path(workspace) / ".nx-mcp" / CHECK_FILE


def read(workspace: Path) -> dict:
    try:
        data = json.loads(_file(workspace).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def notice(workspace: Path) -> str | None:
    """The panel's update line, or None while this installation is the newest."""
    source = repo()
    if source is None:  # an answer cached before the check was turned off does not count
        return None
    installed = installed_version()
    latest = read(workspace).get("latest")
    if not newer(latest, installed):
        return None
    shown = str(latest).lstrip("v")
    page = f"https://github.com/{source}/releases/latest"
    return f"⬆  NXonaut {shown} is available (you have {installed}): {page}"


def _fetch(timeout: float = 10.0) -> str | None:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo()}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "NXonaut"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URL
        tag = json.loads(response.read().decode("utf-8")).get("tag_name")
    return tag if isinstance(tag, str) else None


def check(workspace: Path, *, fetch=_fetch, now: float | None = None) -> dict:
    """Ask GitHub once a day (cached in the workspace); the cached answer otherwise."""
    if repo() is None:
        return {}
    if os.environ.get(SWITCH_ENV, "").strip().lower() in ("0", "off", "false", "no"):
        return {}
    now = time.time() if now is None else now
    cached = read(workspace)
    last = cached.get("checked_at")
    if isinstance(last, (int, float)) and now - last < CHECK_EVERY_SECONDS:
        return cached
    try:
        latest = fetch()
    except Exception as error:  # offline, proxy, rate limit: try again tomorrow
        logger.info("Update check skipped: %s", error)
        latest = cached.get("latest")
    data = {"checked_at": now, "latest": latest, "installed": installed_version()}
    try:
        target = _file(workspace)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return data


def start(workspace: Path) -> None:
    """Run :func:`check` in a background thread (never delays the server)."""
    threading.Thread(target=check, args=(workspace,), name="nxonaut-update", daemon=True).start()
