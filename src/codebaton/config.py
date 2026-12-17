"""Load and validate the settings (.codebaton/config.yaml) and model tiers.

Neither file may hold secrets. API keys come from env vars or the OS keychain;
any key that looks like a credential is rejected at load time.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

Profile = Literal["overnight", "per_session", "strict"]
Tier = Literal["haiku", "sonnet", "opus"]
TIER_ORDER: tuple[Tier, ...] = ("haiku", "sonnet", "opus")

STATE_DIR = ".codebaton"

_SECRET_KEY = re.compile(r"(api[_-]?key|secret|token|password|passwd|credential)", re.IGNORECASE)


class ConfigError(ValueError):
    """Raised when a config file is missing, malformed or contains secrets."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UsageConfig(_Strict):
    """How to read a provider's usage. ``reader`` is a built-in name or ``module:Class``."""

    reader: str | None = None  # default chosen from the provider name
    path: str | None = None  # override log / cache location (tests, non-default installs)
    window_hours: float = 5.0  # how long a rate-limited provider stays exhausted
    # Both agents report a short (5 h) and a long (weekly) window. "max" uses whichever is
    # higher, since hitting either one blocks work.
    window: Literal["short", "long", "max"] = "max"
    # Manual fallback: how many runs fit in one window.
    manual_runs_per_window: int = 20


class ProviderConfig(_Strict):
    name: str
    cap_percent: float = Field(ge=0, le=100)
    adapter: str | None = None  # built-in name or module:Class; defaults to ``name``
    usage: UsageConfig = Field(default_factory=UsageConfig)
    timeout_seconds: int = 3600

    @property
    def adapter_name(self) -> str:
        return self.adapter or self.name


class OllamaConfig(_Strict):
    """Local models via Ollama. Interactive launcher only in v0 (no headless routing)."""

    enabled: bool = True
    model: str | None = None  # None = first installed model
    # agent: runs through Codex's agent (edits code; first reply takes ~1 min on a laptop
    #        because Codex sends ~47K tokens of instructions). chat: plain `ollama run`
    #        conversation, answers in seconds, cannot edit files.
    mode: Literal["agent", "chat"] = "agent"


class RouterConfig(_Strict):
    providers: list[ProviderConfig] = Field(min_length=1)
    profile: Profile = "per_session"
    executor: str = "local"
    # Bash commands an agent may run without asking under overnight/per_session.
    allowed_commands: list[str] = Field(
        default_factory=lambda: [
            "git status",
            "git diff",
            "git log",
            "ls",
            "pytest",
            "uv run",
            "ruff",
            "mypy",
        ]
    )
    # Deterministic gates run after a task (e.g. ["uv run pytest -q"]). Empty = no gates.
    gates: list[str] = Field(default_factory=list)
    git_checkpoint: bool = True
    # Model Claude Code starts on in interactive sessions, unless --model picks a tier.
    # "opusplan" = Opus while planning, Sonnet while writing code (a Claude Code alias).
    # "default" = whatever Claude Code would choose on its own.
    claude_model: str = "opusplan"
    # Extra permissions, off by default; users opt in per project. The strict profile and
    # an org policy's `deny` list override them.
    allow_web: bool = False  # Claude WebFetch/WebSearch; Codex live web search + network
    allow_push: bool = False  # let agents run `git push`
    allow_all_commands: bool = False  # Claude may run any shell command, not just the list
    # This many points before a threshold, the agent is asked once for a full handoff.
    warn_margin_percent: float = Field(default=5, ge=0, le=50)
    ollama: OllamaConfig | None = None

    @field_validator("providers")
    @classmethod
    def _unique_names(cls, v: list[ProviderConfig]) -> list[ProviderConfig]:
        names = [p.name for p in v]
        if len(names) != len(set(names)):
            raise ValueError("provider names must be unique")
        return v


class TierRule(_Strict):
    task_types: list[str] = Field(default_factory=list)


class ForceOpus(_Strict):
    paths: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class ProviderTier(_Strict):
    model: str
    reasoning_effort: str | None = None


class ModelRoutingConfig(_Strict):
    default_tier: Tier = "opus"
    tiers: dict[Tier, TierRule] = Field(default_factory=dict)
    force_opus_if: ForceOpus = Field(default_factory=ForceOpus)
    override_flag: str = "--model"
    classifier: Literal["rules_then_haiku", "rules_only"] = "rules_then_haiku"
    min_confidence_to_downgrade: float = Field(default=0.85, ge=0, le=1)
    # Phrases that identify a task type from plain English. Matched case-insensitively.
    task_type_keywords: dict[str, list[str]] = Field(default_factory=dict)
    # provider -> tier -> native model. Codex tier keys: light/medium/top.
    provider_tiers: dict[str, dict[str, ProviderTier]] = Field(default_factory=dict)


def _reject_secrets(node: Any, where: str) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and _SECRET_KEY.search(key):
                raise ConfigError(
                    f"{where}: key '{key}' looks like a secret. Put credentials in env vars "
                    "or the OS keychain, never in config files."
                )
            _reject_secrets(value, where)
    elif isinstance(node, list):
        for item in node:
            _reject_secrets(item, where)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"{path} not found. Run 'codebaton init' first.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    _reject_secrets(data, str(path))
    return data


def load_router_config(path: Path) -> RouterConfig:
    try:
        return RouterConfig.model_validate(_load_yaml(path))
    except ValueError as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"{path}: {exc}") from exc


def load_model_routing(path: Path) -> ModelRoutingConfig:
    if not path.exists():
        return default_model_routing()
    try:
        return ModelRoutingConfig.model_validate(_load_yaml(path))
    except ValueError as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"{path}: {exc}") from exc


def default_model_routing() -> ModelRoutingConfig:
    return ModelRoutingConfig.model_validate(
        {
            "default_tier": "opus",
            "tiers": {
                "haiku": {
                    "task_types": ["write_tests", "docs", "formatting", "file_search", "rename"]
                },
                "sonnet": {
                    # "question": general questions / explanations, labelled by the classifier.
                    "task_types": [
                        "small_feature",
                        "bug_fix_single_file",
                        "refactor_small",
                        "question",
                    ]
                },
                "opus": {
                    "task_types": [
                        "architecture",
                        "security",
                        "data_migration",
                        "multi_file_change",
                        "debugging_unknown",
                    ]
                },
            },
            "force_opus_if": {
                "paths": ["**/auth/**", "**/migrations/**"],
                "keywords": ["security", "auth", "migration", "delete", "production"],
            },
            "task_type_keywords": {
                "write_tests": [
                    "write tests",
                    "write test",
                    "add tests",
                    "add unit tests",
                    "add a test",
                    "unit tests for",
                ],
                "docs": ["docstring", "update the readme", "write docs", "documentation"],
                "formatting": ["format the code", "reformat", "fix formatting"],
                "file_search": ["find the file", "where is", "locate"],
                "rename": ["rename"],
            },
            "provider_tiers": {
                "claude_code": {
                    "haiku": {"model": "haiku"},
                    "sonnet": {"model": "sonnet"},
                    "opus": {"model": "opus"},
                },
            },
        }
    )


# -- organisation policy ----------------------------------------------------------------------

ORG_POLICY_ENV = "CODEBATON_POLICY"
ORG_POLICY_PATH = Path("/etc/codebaton/policy.yaml")
PROFILE_STRICTNESS: dict[str, int] = {"overnight": 0, "per_session": 1, "strict": 2}
DENY_SWITCHES = {"web": "allow_web", "push": "allow_push", "all_commands": "allow_all_commands"}


class OrgPolicy(_Strict):
    """Machine-wide rules an organisation deploys (e.g. via MDM); projects cannot loosen them.

    Read from ``$CODEBATON_POLICY`` if set, otherwise ``/etc/codebaton/policy.yaml``.
    """

    minimum_profile: Profile | None = None
    deny: list[Literal["web", "push", "all_commands"]] = Field(default_factory=list)
    allowed_agents: list[str] | None = None  # provider names from the config, plus "ollama"
    require_checkpoints: bool = False
    max_cap_percent: float | None = Field(default=None, gt=0, le=100)


def org_policy_paths() -> list[Path]:
    """Policy files that apply, machine-wide first.

    The file under /etc always applies when it exists, so a user cannot escape it by setting
    CODEBATON_POLICY. That variable can only add a second policy, and the two are combined
    by keeping the stricter value of each rule.
    """
    paths = [ORG_POLICY_PATH] if ORG_POLICY_PATH.exists() else []
    env = os.environ.get(ORG_POLICY_ENV)
    if env and Path(env) != ORG_POLICY_PATH:
        paths.append(Path(env))  # set explicitly: it must exist (a missing file is an error)
    return paths


def _read_policy(path: Path) -> OrgPolicy:
    try:
        return OrgPolicy.model_validate(_load_yaml(path))
    except ValueError as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"{path}: {exc}") from exc


def merge_org_policies(a: OrgPolicy, b: OrgPolicy) -> OrgPolicy:
    """Combine two policies, keeping the stricter value of every rule."""
    profiles = [p for p in (a.minimum_profile, b.minimum_profile) if p]
    caps = [c for c in (a.max_cap_percent, b.max_cap_percent) if c is not None]
    if a.allowed_agents is None or b.allowed_agents is None:
        agents = a.allowed_agents if b.allowed_agents is None else b.allowed_agents
    else:
        agents = [x for x in a.allowed_agents if x in b.allowed_agents]
    return OrgPolicy(
        minimum_profile=max(profiles, key=PROFILE_STRICTNESS.__getitem__) if profiles else None,
        deny=list(dict.fromkeys([*a.deny, *b.deny])),
        allowed_agents=agents,
        require_checkpoints=a.require_checkpoints or b.require_checkpoints,
        max_cap_percent=min(caps) if caps else None,
    )


def load_org_policy() -> tuple[OrgPolicy, str] | None:
    """The combined policy and a label naming its files, or None when no policy applies."""
    paths = org_policy_paths()
    if not paths:
        return None
    policy = _read_policy(paths[0])
    for path in paths[1:]:
        policy = merge_org_policies(policy, _read_policy(path))
    return policy, " + ".join(str(p) for p in paths)


def apply_org_policy(config: RouterConfig, policy: OrgPolicy) -> tuple[RouterConfig, list[str]]:
    """Return the config with the policy enforced, plus a note for each rule that changed it."""
    data = config.model_dump()
    notes: list[str] = []
    minimum = policy.minimum_profile
    if minimum and PROFILE_STRICTNESS[config.profile] < PROFILE_STRICTNESS[minimum]:
        data["profile"] = minimum
        notes.append(f"profile raised to {minimum}")
    for item in policy.deny:
        key = DENY_SWITCHES[item]
        if data[key]:
            data[key] = False
            notes.append(f"{item} denied")
    if policy.require_checkpoints and not data["git_checkpoint"]:
        data["git_checkpoint"] = True
        notes.append("checkpoints required")
    if policy.allowed_agents is not None:
        allowed = set(policy.allowed_agents)
        kept = [p for p in data["providers"] if p["name"] in allowed]
        removed = [p["name"] for p in data["providers"] if p["name"] not in allowed]
        if not kept:
            raise ConfigError(
                "The organisation policy allows none of the agents in the config "
                f"(allowed: {', '.join(sorted(allowed))})."
            )
        data["providers"] = kept
        if removed:
            notes.append(f"not allowed: {', '.join(removed)}")
        if data["ollama"] and data["ollama"]["enabled"] and "ollama" not in allowed:
            data["ollama"]["enabled"] = False
            notes.append("not allowed: ollama")
    if policy.max_cap_percent is not None:
        for provider in data["providers"]:
            if provider["cap_percent"] > policy.max_cap_percent:
                provider["cap_percent"] = policy.max_cap_percent
                notes.append(f"{provider['name']} threshold capped at {policy.max_cap_percent:g}%")
    return RouterConfig.model_validate(data), notes
