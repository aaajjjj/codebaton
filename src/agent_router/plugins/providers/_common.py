"""Helpers shared by provider adapters."""

from __future__ import annotations

import re

from agent_router.plugins.base import ExecResult, RunStatus

# Phrases the official CLIs print when a subscription window or API rate limit is hit.
# Matching is deliberately broad: a false positive only causes a failover, which is safe.
RATE_LIMIT_PATTERNS = re.compile(
    r"(rate[ _-]?limit|usage limit|limit reached|too many requests|\b429\b|"
    r"quota exceeded|out of credits|rate_limit_reached)",
    re.IGNORECASE,
)


def classify(result: ExecResult, *, rate_limited_hint: bool = False) -> RunStatus:
    if rate_limited_hint:
        return RunStatus.RATE_LIMITED
    if result.returncode == 0 and not result.timed_out:
        return RunStatus.OK
    if RATE_LIMIT_PATTERNS.search(result.stdout) or RATE_LIMIT_PATTERNS.search(result.stderr):
        return RunStatus.RATE_LIMITED
    return RunStatus.ERROR


def tail(text: str, limit: int = 2000) -> str:
    return text if len(text) <= limit else "..." + text[-limit:]
