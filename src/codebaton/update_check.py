""" "A new release is available" notice, like pip's.

At most once a day, codebaton asks PyPI for the latest version (a public, anonymous request:
no project or usage data is sent) and caches the answer in ``~/.codebaton``. When a newer
release exists it prints what changed and the exact upgrade command for how codebaton was
installed. Like gh, the lookup runs in the background while the command works and the notice is
printed at the end. Every failure is silent, and it never runs for editable (source)
installs, in CI, or when ``CODEBATON_NO_UPDATE_CHECK`` is set.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
import threading
import time
import urllib.request
from importlib import metadata
from pathlib import Path

from codebaton.core.usage_cache import router_home

PACKAGE = "codebaton"
PYPI_URL = f"https://pypi.org/pypi/{PACKAGE}/json"
RELEASES_URL = "https://github.com/aaajjjj/codebaton/releases/tag/v{version}"
CACHE_FILE = "update_check.json"
CHECK_EVERY = 24 * 3600  # seconds
RETRY_AFTER = 3600  # an unfinished lookup (command ended first) is retried after an hour
TIMEOUT = 1.5  # seconds; offline must not slow codebaton down noticeably
DISABLE_ENV = "CODEBATON_NO_UPDATE_CHECK"


def parse_version(text: str) -> tuple[int, ...] | None:
    """'0.2.0' -> (0, 2, 0). Pre-releases and odd strings return None (never suggested)."""
    parts = text.strip().split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def installed_version() -> str | None:
    try:
        return metadata.version(PACKAGE)
    except metadata.PackageNotFoundError:
        return None


def is_editable_install() -> bool:
    """A source checkout (pip/uv install --editable): it follows the code, not PyPI."""
    try:
        text = metadata.distribution(PACKAGE).read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return False
    if not text:
        return False
    try:
        return bool(json.loads(text).get("dir_info", {}).get("editable"))
    except ValueError:
        return False


def upgrade_argv(
    version: str | None = None, prefix: str | None = None, executable: str | None = None
) -> list[str]:
    """The command that upgrades codebaton (or installs ``version``) the way it was installed."""
    normalized = (prefix or sys.prefix).replace("\\", "/")
    spec = f"{PACKAGE}=={version}" if version else PACKAGE
    if "/pipx/venvs/" in normalized:
        return ["pipx", "install", "--force", spec] if version else ["pipx", "upgrade", PACKAGE]
    if "/uv/tools/" in normalized:
        if version:
            return ["uv", "tool", "install", "--force", spec]
        return ["uv", "tool", "upgrade", PACKAGE]
    pip = [executable or sys.executable, "-m", "pip", "install"]
    return [*pip, spec] if version else [*pip, "--upgrade", PACKAGE]


def upgrade_command(
    version: str | None = None, prefix: str | None = None, executable: str | None = None
) -> str:
    """``upgrade_argv`` as one line to show the user."""
    return shlex.join(upgrade_argv(version, prefix, executable))


def _cache_path() -> Path:
    return router_home() / CACHE_FILE


def _write_cache(path: Path, checked_at: float, latest: str | None) -> None:
    """Atomic write (temp file + rename), so an interrupted write never leaves a broken file."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")  # per process
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"checked_at": checked_at, "latest": latest}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)  # never leave per-process temp files behind
    _remove_stale_temp_files(path)


def _remove_stale_temp_files(path: Path, older_than: float = 60.0) -> None:
    """Temp files left by a process that ended mid-write (the lookup thread is a daemon)."""
    cutoff = time.time() - older_than
    for leftover in path.parent.glob(f"{path.name}.*.tmp"):
        try:
            if leftover.stat().st_mtime < cutoff:
                leftover.unlink()
        except OSError:
            pass


def latest_version(now: float | None = None, fetch: object = None) -> str | None:
    """Latest version on PyPI, from the daily cache when it is fresh."""
    now = time.time() if now is None else now
    path = _cache_path()
    previous: str | None = None
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        previous = str(cached["latest"]) if cached.get("latest") else None
        if now - float(cached["checked_at"]) < CHECK_EVERY:
            return previous
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # Record the attempt first, as fresh for only RETRY_AFTER: if the command ends before PyPI
    # answers (the lookup runs in a background thread), later commands retry in an hour
    # rather than on every run, and a slow network doesn't silence the notice for a day.
    # A failed lookup keeps the previous answer; notice() compares versions, so a stale one
    # can never suggest a downgrade.
    _write_cache(path, now - CHECK_EVERY + RETRY_AFTER, previous)
    latest = fetch() if callable(fetch) else _fetch_latest()
    if latest:
        _write_cache(path, now, latest)  # a real answer: good for a day
    # else: keep the hour-long placeholder, so a failed lookup is retried in an hour
    return latest or previous


def _fetch_latest() -> str | None:
    request = urllib.request.Request(
        PYPI_URL, headers={"User-Agent": f"{PACKAGE}/{installed_version() or '?'}"}
    )
    try:
        # PYPI_URL is a fixed https address, so the scheme warning does not apply.
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            data = json.load(response)
        version = data["info"]["version"]
        return version if isinstance(version, str) else None
    except Exception:  # offline, slow, blocked or odd response: just skip the notice
        return None


def notice(current: str | None, latest: str | None) -> list[str]:
    """Lines to print when ``latest`` is newer than ``current``; empty otherwise."""
    if not current or not latest:
        return []
    have, newest = parse_version(current), parse_version(latest)
    if have is None or newest is None or newest <= have:
        return []
    return [
        f"A new release of {PACKAGE} is available: {current} → {latest}",
        f"To update, run: {PACKAGE} update   (or: {upgrade_command()})",
        f"What's new: {RELEASES_URL.format(version=latest)}",
    ]


def check() -> list[str]:
    """Notice lines for the user, or [] (disabled, up to date, offline, source install)."""
    if os.environ.get(DISABLE_ENV) or os.environ.get("CI") or is_editable_install():
        return []
    return notice(installed_version(), latest_version())


class BackgroundCheck:
    """Run ``check`` in a background thread; collect its lines when the command ends."""

    def __init__(self) -> None:
        self._lines: list[str] = []
        self._thread = threading.Thread(target=self._run, name="codebaton-update", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self._lines = check()
        except Exception:  # never let the notice break a command
            self._lines = []

    def lines(self, wait: float = 0.5) -> list[str]:
        """Notice lines, waiting at most ``wait`` seconds more for a slow lookup."""
        self._thread.join(wait)
        return [] if self._thread.is_alive() else list(self._lines)
