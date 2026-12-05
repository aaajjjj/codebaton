from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from codebaton.cli import app
from codebaton.config import (
    ConfigError,
    OllamaConfig,
    OrgPolicy,
    ProviderConfig,
    RouterConfig,
    apply_org_policy,
    load_org_policy,
)


def permissive() -> RouterConfig:
    return RouterConfig(
        providers=[
            ProviderConfig(name="claude_code", cap_percent=90),
            ProviderConfig(name="codex", cap_percent=50),
        ],
        profile="overnight",
        allow_web=True,
        allow_push=True,
        allow_all_commands=True,
        git_checkpoint=False,
        ollama=OllamaConfig(),
    )


def test_policy_tightens_and_reports_every_change() -> None:
    policy = OrgPolicy(
        minimum_profile="per_session",
        deny=["push", "all_commands"],
        allowed_agents=["claude_code"],
        require_checkpoints=True,
        max_cap_percent=80,
    )
    config, notes = apply_org_policy(permissive(), policy)
    assert config.profile == "per_session"
    assert not config.allow_push and not config.allow_all_commands and config.allow_web
    assert [p.name for p in config.providers] == ["claude_code"]
    assert config.providers[0].cap_percent == 80
    assert config.git_checkpoint and config.ollama is not None and not config.ollama.enabled
    assert notes == [
        "profile raised to per_session",
        "push denied",
        "all_commands denied",
        "checkpoints required",
        "not allowed: codex",
        "not allowed: ollama",
        "claude_code threshold capped at 80%",
    ]


def test_policy_never_loosens() -> None:
    strict = permissive().model_copy(update={"profile": "strict"})
    config, notes = apply_org_policy(strict, OrgPolicy(minimum_profile="overnight"))
    assert config.profile == "strict" and notes == []


def test_policy_allowing_no_configured_agent_is_an_error() -> None:
    with pytest.raises(ConfigError, match="allows none"):
        apply_org_policy(permissive(), OrgPolicy(allowed_agents=["gemini"]))


def test_policy_file_from_env_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    policy = tmp_path / "policy.yaml"
    policy.write_text("deny: [push]\nmax_cap_percent: 40\n", encoding="utf-8")
    monkeypatch.setenv("CODEBATON_POLICY", str(policy))
    found = load_org_policy()
    assert found is not None and found[0].deny == ["push"]
    result = CliRunner().invoke(app, ["watch", "--json", "--repo", str(tmp_path)])
    assert result.exit_code == 0
    assert "threshold capped at 40%" in result.output  # notice printed (stderr is mixed in)


def test_policy_file_rejects_unknown_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    policy = tmp_path / "policy.yaml"
    policy.write_text("allow_everything: true\n", encoding="utf-8")
    monkeypatch.setenv("CODEBATON_POLICY", str(policy))
    with pytest.raises(ConfigError):
        load_org_policy()


def test_env_policy_cannot_escape_machine_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import codebaton.config as cfg

    machine = tmp_path / "machine.yaml"
    machine.write_text("deny: [push]\nmax_cap_percent: 40\nallowed_agents: [claude_code]\n")
    mine = tmp_path / "mine.yaml"
    mine.write_text("max_cap_percent: 90\nminimum_profile: strict\n")
    monkeypatch.setattr(cfg, "ORG_POLICY_PATH", machine)
    monkeypatch.setenv("CODEBATON_POLICY", str(mine))
    found = load_org_policy()
    assert found is not None
    policy, label = found
    assert policy.deny == ["push"] and policy.max_cap_percent == 40  # machine rules kept
    assert policy.allowed_agents == ["claude_code"]
    assert policy.minimum_profile == "strict"  # the extra file can still tighten
    assert str(machine) in label and str(mine) in label
