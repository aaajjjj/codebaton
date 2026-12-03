from __future__ import annotations

from agent_router.core.budget import ProviderUsage
from agent_router.core.router import select_provider


def usage(name: str, percent: float, cap: float, exhausted: bool = False) -> ProviderUsage:
    return ProviderUsage(name, percent, cap, "fixed", "", exhausted)


def test_picks_first_provider_under_cap() -> None:
    usages = [usage("claude_code", 10, 70), usage("codex", 0, 50)]
    assert select_provider(usages, set()).name == "claude_code"  # type: ignore[union-attr]


def test_skips_provider_at_or_over_cap() -> None:
    usages = [usage("claude_code", 70, 70), usage("codex", 10, 50)]
    assert select_provider(usages, set()).name == "codex"  # type: ignore[union-attr]


def test_cap_zero_is_never_chosen() -> None:
    usages = [usage("claude_code", 0, 0), usage("codex", 0, 50)]
    assert select_provider(usages, set()).name == "codex"  # type: ignore[union-attr]


def test_exhausted_and_excluded_are_skipped() -> None:
    usages = [usage("claude_code", 0, 70, exhausted=True), usage("codex", 0, 50)]
    assert select_provider(usages, set()).name == "codex"  # type: ignore[union-attr]
    usages = [usage("claude_code", 0, 70), usage("codex", 0, 50)]
    assert select_provider(usages, {"claude_code"}).name == "codex"  # type: ignore[union-attr]


def test_none_when_all_over_cap() -> None:
    assert select_provider([usage("claude_code", 90, 70), usage("codex", 60, 50)], set()) is None
