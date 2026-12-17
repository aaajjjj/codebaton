from __future__ import annotations

import json
from pathlib import Path

import pytest

from codebaton.config import ConfigError, load_model_routing, load_router_config
from codebaton.core.audit import AuditLog
from codebaton.discovery import codex_tiers, discover_codex_models

EXAMPLE = Path(__file__).parents[2] / "examples" / "config.example.yaml"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "router.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_example_config_is_valid() -> None:
    cfg = load_router_config(EXAMPLE)
    assert [p.name for p in cfg.providers] == ["claude_code", "codex"]
    assert cfg.providers[0].cap_percent == 50 and cfg.profile == "per_session"
    assert not cfg.allow_web and not cfg.allow_push and cfg.ollama is not None
    assert cfg.claude_model == "opusplan"


def test_rejects_secret_keys(tmp_path: Path) -> None:
    path = write(tmp_path, "providers:\n  - name: codex\n    cap_percent: 5\n    api_key: x\n")
    with pytest.raises(ConfigError, match="looks like a secret"):
        load_router_config(path)


def test_usage_window_setting(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "providers:\n  - name: claude_code\n    cap_percent: 5\n    usage:\n      window: long\n",
    )
    assert load_router_config(path).providers[0].usage.window == "long"
    old = write(tmp_path, "providers:\n  - {name: a, cap_percent: 5, usage: {token_budget: 1}}\n")
    with pytest.raises(ConfigError):  # token budgets were replaced by real percentages
        load_router_config(old)


@pytest.mark.parametrize(
    "text",
    [
        "providers: []\n",
        "providers:\n  - {name: a, cap_percent: 101}\n",
        "providers:\n  - {name: a, cap_percent: 1}\n  - {name: a, cap_percent: 1}\n",
        "providers:\n  - {name: a, cap_percent: 1}\nprofile: yolo\n",
        "providers:\n  - {name: a, cap_percent: 1, typo: 1}\n",
        "- not a mapping\n",
    ],
)
def test_invalid_configs(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError):
        load_router_config(write(tmp_path, text))


def test_missing_router_yaml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="codebaton init"):
        load_router_config(tmp_path / "router.yaml")


def test_missing_model_routing_uses_defaults(tmp_path: Path) -> None:
    assert load_model_routing(tmp_path / "model_routing.yaml").default_tier == "opus"


def test_audit_redacts_secrets(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    log.record("x", detail="key sk-abcdefghijklmnopqrstuvwxyz used", argv=["ghp_" + "a" * 30])
    entry = log.read()[0]
    assert "sk-" not in json.dumps(entry) and "ghp_" not in json.dumps(entry)
    assert entry["event"] == "x"


def _cache(tmp_path: Path, models: list[dict[str, object]]) -> Path:
    cache = tmp_path / "models_cache.json"
    cache.write_text(json.dumps({"models": models}), encoding="utf-8")
    return cache


def test_discovery_maps_tiers_to_chosen_models(tmp_path: Path) -> None:
    levels = [{"effort": e} for e in ("low", "medium", "high")]
    cache = _cache(
        tmp_path,
        [
            {"slug": "hidden", "visibility": "hide", "priority": 0},
            {
                "slug": "gpt-6.2-sol",
                "visibility": "list",
                "priority": 1,
                "supported_reasoning_levels": levels,
            },
            {
                "slug": "gpt-6.2-astra",
                "visibility": "list",
                "priority": 2,
                "supported_reasoning_levels": levels,
            },
            {
                "slug": "gpt-6-luna",
                "visibility": "list",
                "priority": 8,
                "supported_reasoning_levels": levels,
            },
        ],
    )
    models = discover_codex_models(cache)
    assert models is not None and models.slugs == ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-6-luna"]
    assert codex_tiers(models) == {
        "light": {"model": "gpt-6-luna", "reasoning_effort": "low"},
        "medium": {"model": "gpt-6.2-sol", "reasoning_effort": "medium"},
        "top": {"model": "gpt-6.2-astra", "reasoning_effort": "high"},
    }


def test_discovery_missing_model_goes_up_not_down(tmp_path: Path) -> None:
    cache = _cache(
        tmp_path,
        [
            {
                "slug": "only-model",
                "visibility": "list",
                "priority": 1,
                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}],
            }
        ],
    )
    tiers = codex_tiers(discover_codex_models(cache))
    assert {t["model"] for t in tiers.values()} == {"only-model"}
    assert tiers["top"]["reasoning_effort"] == "medium"  # "high" unsupported -> best available


def test_discovery_without_cache(tmp_path: Path) -> None:
    assert discover_codex_models(tmp_path / "missing.json") is None
    assert codex_tiers(None)["top"]["model"] == ""
