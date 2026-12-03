"""Discover the Codex models available to this account, for ``agent-router init``.

The Codex CLI caches the account's model list in ``~/.codex/models_cache.json``
(``models[].slug``, ``visibility``, ``priority``, ``supported_reasoning_levels[].effort``).
That file does not say which model is "smallest", so the tier -> model mapping is the
user's choice (decision D-018), checked against what the account actually has. A chosen
model the account lacks falls back to the highest-priority listed model (go up, never
down). The result is written to model_routing.yaml, where the user can edit it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CACHE = Path.home() / ".codex" / "models_cache.json"

# Codex tier keys mirror Claude's: top = opus, medium = sonnet, light = haiku.
PREFERRED_CODEX_MODELS: dict[str, str] = {
    "top": "gpt-6.2-astra",  # complex coding, architecture, difficult debugging
    "medium": "gpt-6.2-sol",  # everyday coding, features, refactoring
    "light": "gpt-6-luna",  # small edits, repetitive tasks, cheap automation
}
TIER_EFFORT: dict[str, str] = {"light": "low", "medium": "medium", "top": "high"}


@dataclass(frozen=True)
class CodexModels:
    slugs: list[str]  # visible models, highest priority first
    efforts: dict[str, list[str]]


def discover_codex_models(cache: Path = DEFAULT_CACHE) -> CodexModels | None:
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return None
    visible = [
        m
        for m in models
        if isinstance(m, dict) and m.get("slug") and m.get("visibility", "list") == "list"
    ]
    visible.sort(key=lambda m: m.get("priority", 1_000))
    if not visible:
        return None
    efforts = {
        m["slug"]: [
            lvl["effort"]
            for lvl in m.get("supported_reasoning_levels", [])
            if isinstance(lvl, dict) and "effort" in lvl
        ]
        for m in visible
    }
    return CodexModels([m["slug"] for m in visible], efforts)


def codex_tiers(models: CodexModels | None) -> dict[str, dict[str, str]]:
    if models is None:
        # Empty model = let the Codex CLI use its own configured default.
        return {
            "light": {"model": "", "reasoning_effort": "low"},
            "medium": {"model": "", "reasoning_effort": "medium"},
            "top": {"model": "", "reasoning_effort": "high"},
        }
    fallback = models.slugs[0]
    tiers: dict[str, dict[str, str]] = {}
    for tier, effort_wanted in TIER_EFFORT.items():
        preferred = PREFERRED_CODEX_MODELS[tier]
        # Use the chosen model only if this account actually has it; otherwise go up to the
        # highest-priority model rather than guessing a smaller one.
        model = preferred if preferred in models.slugs else fallback
        supported = models.efforts.get(model) or ["low", "medium", "high"]
        effort = effort_wanted if effort_wanted in supported else supported[-1]
        tiers[tier] = {"model": model, "reasoning_effort": effort}
    return tiers
