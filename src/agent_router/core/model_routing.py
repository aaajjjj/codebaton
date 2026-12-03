"""Model tier routing within a provider. Rule: when in doubt, go up a tier, never down.

Order of precedence:
1. ``--model`` override pins the tier; nothing else applies.
2. ``force_opus_if`` (paths or keywords) forces opus.
3. Rules: an explicit task type, or task-type phrases found in the task text.
4. Classifier (Haiku), only when rules are inconclusive. Below
   ``min_confidence_to_downgrade`` the default tier is used, and the classifier alone
   never picks haiku (it is capped at sonnet).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_router.config import TIER_ORDER, ModelRoutingConfig, Tier
from agent_router.plugins.base import Executor
from agent_router.plugins.providers._common import tail

CODEX_TIER_KEYS: dict[Tier, str] = {"haiku": "light", "sonnet": "medium", "opus": "top"}

# (task text, known task types) -> (task type or None, confidence 0..1)
Classifier = Callable[[str, list[str]], tuple[str | None, float]]


@dataclass(frozen=True)
class TierDecision:
    tier: Tier
    reason: str
    task_type: str | None = None
    confidence: float | None = None
    # override | force | rule | classifier | default: lets callers tell a real rule match
    # from "nothing matched, used the default".
    source: str = "default"


def next_tier(tier: Tier) -> Tier | None:
    idx = TIER_ORDER.index(tier)
    return TIER_ORDER[idx + 1] if idx + 1 < len(TIER_ORDER) else None


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


_PATH_TOKEN = re.compile(r"[\w.\-]*(?:/[\w.\-*]+)+/?|[\w\-]+\.(?:py|ts|js|go|rs|java|sql|yaml|yml)")


def paths_in(text: str) -> list[str]:
    return [m.group(0).strip("./") or m.group(0) for m in _PATH_TOKEN.finditer(text)]


def _tier_for_type(cfg: ModelRoutingConfig, task_type: str) -> Tier | None:
    found: Tier | None = None
    for tier in TIER_ORDER:  # ascending, so the highest matching tier wins
        rule = cfg.tiers.get(tier)
        if rule and task_type in rule.task_types:
            found = tier
    return found


def _known_types(cfg: ModelRoutingConfig) -> list[str]:
    return sorted({t for rule in cfg.tiers.values() for t in rule.task_types})


def decide_tier(
    task: str,
    cfg: ModelRoutingConfig,
    *,
    override: str | None = None,
    task_type: str | None = None,
    paths: list[str] | None = None,
    classifier: Classifier | None = None,
) -> TierDecision:
    if override:
        if override not in TIER_ORDER:
            raise ValueError(f"--model must be one of {', '.join(TIER_ORDER)}")
        return TierDecision(
            override, f"pinned by {cfg.override_flag} {override}", source="override"
        )

    lowered = task.lower()
    touched = [*(paths or []), *paths_in(task)]
    for pattern in cfg.force_opus_if.paths:
        rx = glob_to_regex(pattern)
        for p in touched:
            if rx.match(p.lstrip("./")):
                return TierDecision(
                    "opus", f"force_opus_if path '{pattern}' matched '{p}'", source="force"
                )
    for kw in cfg.force_opus_if.keywords:
        if re.search(rf"\b{re.escape(kw.lower())}", lowered):
            return TierDecision("opus", f"force_opus_if keyword '{kw}'", source="force")

    if task_type:
        tier = _tier_for_type(cfg, task_type)
        if tier is None:
            return TierDecision(
                cfg.default_tier, f"unknown task type '{task_type}': default", task_type
            )
        return TierDecision(tier, f"task type '{task_type}' (explicit)", task_type, source="rule")

    matched: list[tuple[Tier, str]] = []
    for ttype, phrases in cfg.task_type_keywords.items():
        if any(phrase.lower() in lowered for phrase in phrases):
            tier = _tier_for_type(cfg, ttype)
            if tier:
                matched.append((tier, ttype))
    if matched:
        tier, ttype = max(matched, key=lambda m: TIER_ORDER.index(m[0]))
        return TierDecision(
            tier, f"rule: task text matches task type '{ttype}'", ttype, source="rule"
        )

    if cfg.classifier != "rules_then_haiku" or classifier is None:
        return TierDecision(cfg.default_tier, "no rule matched: default tier")

    try:
        ctype, confidence = classifier(task, _known_types(cfg))
    except Exception as exc:  # classifier failure must not downgrade
        return TierDecision(cfg.default_tier, f"classifier failed ({exc}): default tier")
    ctier = _tier_for_type(cfg, ctype) if ctype else None
    if ctier is None or confidence < cfg.min_confidence_to_downgrade:
        return TierDecision(
            cfg.default_tier,
            f"classifier inconclusive (type={ctype}, confidence={confidence:.2f}): default tier",
            ctype,
            confidence,
        )
    if ctier == "haiku":
        ctier = "sonnet"
        reason = f"classifier: '{ctype}' ({confidence:.2f}); capped at sonnet (haiku is rules-only)"
    else:
        reason = f"classifier: '{ctype}' ({confidence:.2f})"
    if TIER_ORDER.index(ctier) > TIER_ORDER.index(cfg.default_tier):
        ctier = cfg.default_tier
    return TierDecision(ctier, reason, ctype, confidence, source="classifier")


def native_model(cfg: ModelRoutingConfig, provider: str, tier: Tier) -> tuple[str, str | None]:
    """Map a tier to (provider-native model, reasoning effort). Empty model = CLI default."""
    table = cfg.provider_tiers.get(provider, {})
    entry = table.get(tier) or table.get(CODEX_TIER_KEYS[tier])
    if entry is not None:
        return entry.model, entry.reasoning_effort
    if provider == "claude_code":
        return tier, None  # claude accepts the aliases haiku / sonnet / opus
    return "", None


class HaikuClassifier:
    """Ask Claude Haiku (via the official CLI, no tools) to label the task type."""

    def __init__(self, executor: Executor, cwd: Path) -> None:
        self.executor = executor
        self.cwd = cwd

    def __call__(self, task: str, task_types: list[str]) -> tuple[str | None, float]:
        prompt = (
            "Classify this coding task into exactly one task type. Reply with only JSON: "
            '{"task_type": "<one of the list or null>", "confidence": <0..1>}.\n'
            f"Task types: {', '.join(task_types)}\nTask: {task}"
        )
        argv = [
            "claude",
            "-p",
            "--output-format",
            "json",
            "--model",
            "haiku",
            "--permission-mode",
            "dontAsk",
        ]
        result = self.executor.run(argv, self.cwd, 120, stdin=prompt)
        if result.returncode != 0:
            raise RuntimeError(f"classifier exited {result.returncode}: {tail(result.stderr, 200)}")
        text = str(json.loads(result.stdout).get("result", ""))
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise RuntimeError("classifier returned no JSON")
        data = json.loads(match.group(0))
        ttype = data.get("task_type")
        return (ttype if ttype in task_types else None), float(data.get("confidence", 0))
