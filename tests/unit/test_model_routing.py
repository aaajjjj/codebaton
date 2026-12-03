from __future__ import annotations

import pytest

from agent_router.config import ModelRoutingConfig, default_model_routing
from agent_router.core.model_routing import decide_tier, glob_to_regex, native_model, next_tier


@pytest.fixture
def cfg() -> ModelRoutingConfig:
    return default_model_routing()


def fixed(task_type: str | None, confidence: float):  # type: ignore[no-untyped-def]
    return lambda task, types: (task_type, confidence)


# --- the brief's "Done when" cases ---------------------------------------------------------


def test_test_writing_task_routes_to_haiku(cfg: ModelRoutingConfig) -> None:
    assert decide_tier("Write tests for the date parser", cfg).tier == "haiku"


def test_auth_path_routes_to_opus(cfg: ModelRoutingConfig) -> None:
    d = decide_tier("Write tests for src/app/auth/login.py", cfg)
    assert d.tier == "opus" and "force_opus_if" in d.reason


def test_ambiguous_task_routes_to_opus(cfg: ModelRoutingConfig) -> None:
    d = decide_tier("Make the thing better", cfg, classifier=fixed(None, 0.2))
    assert d.tier == "opus"


def test_model_flag_overrides_all_rules(cfg: ModelRoutingConfig) -> None:
    assert (
        decide_tier("fix the auth migration in production", cfg, override="haiku").tier == "haiku"
    )
    assert decide_tier("Write tests", cfg, override="opus").tier == "opus"


# --- rules --------------------------------------------------------------------------------


def test_force_opus_keyword_beats_task_type(cfg: ModelRoutingConfig) -> None:
    assert decide_tier("write tests for the delete endpoint", cfg).tier == "opus"
    assert (
        decide_tier("Write tests", cfg, task_type="write_tests", paths=["db/migrations/1.sql"]).tier
        == "opus"
    )


def test_explicit_task_type(cfg: ModelRoutingConfig) -> None:
    assert decide_tier("do it", cfg, task_type="bug_fix_single_file").tier == "sonnet"
    assert decide_tier("do it", cfg, task_type="made_up").tier == "opus"


def test_invalid_override_rejected(cfg: ModelRoutingConfig) -> None:
    with pytest.raises(ValueError):
        decide_tier("x", cfg, override="gpt")


# --- classifier ---------------------------------------------------------------------------


def test_confident_classifier_can_downgrade_to_sonnet(cfg: ModelRoutingConfig) -> None:
    d = decide_tier("tweak the parser", cfg, classifier=fixed("small_feature", 0.9))
    assert d.tier == "sonnet" and d.confidence == 0.9


def test_low_confidence_stays_on_default(cfg: ModelRoutingConfig) -> None:
    assert decide_tier("tweak", cfg, classifier=fixed("small_feature", 0.84)).tier == "opus"


def test_classifier_alone_never_picks_haiku(cfg: ModelRoutingConfig) -> None:
    d = decide_tier("tidy up", cfg, classifier=fixed("formatting", 0.99))
    assert d.tier == "sonnet" and "capped" in d.reason


def test_classifier_failure_goes_to_default(cfg: ModelRoutingConfig) -> None:
    def boom(task: str, types: list[str]) -> tuple[str | None, float]:
        raise RuntimeError("down")

    assert decide_tier("tweak", cfg, classifier=boom).tier == "opus"


def test_rules_only_mode_skips_classifier(cfg: ModelRoutingConfig) -> None:
    cfg = cfg.model_copy(update={"classifier": "rules_only"})
    assert decide_tier("tweak", cfg, classifier=fixed("small_feature", 1.0)).tier == "opus"


# --- helpers ------------------------------------------------------------------------------


def test_glob_to_regex() -> None:
    rx = glob_to_regex("**/auth/**")
    assert rx.match("auth/x.py") and rx.match("src/auth/deep/x.py")
    assert not rx.match("src/author/x.py")
    assert glob_to_regex("src/*.py").match("src/a.py")
    assert not glob_to_regex("src/*.py").match("src/a/b.py")


def test_next_tier() -> None:
    assert next_tier("haiku") == "sonnet" and next_tier("sonnet") == "opus"
    assert next_tier("opus") is None


def test_native_model_mapping(cfg: ModelRoutingConfig) -> None:
    assert native_model(cfg, "claude_code", "sonnet") == ("sonnet", None)
    cfg = ModelRoutingConfig.model_validate(
        {
            "provider_tiers": {
                "codex": {
                    "light": {"model": "m-small", "reasoning_effort": "low"},
                    "top": {"model": "m-big", "reasoning_effort": "high"},
                }
            }
        }
    )
    assert native_model(cfg, "codex", "haiku") == ("m-small", "low")
    assert native_model(cfg, "codex", "opus") == ("m-big", "high")
    assert native_model(cfg, "codex", "sonnet") == ("", None)  # unmapped: CLI default


def test_plain_question_can_go_to_sonnet_via_classifier(cfg: ModelRoutingConfig) -> None:
    d = decide_tier("In one sentence: what is git?", cfg, classifier=fixed("question", 0.95))
    assert d.tier == "sonnet"
    # ...but anything security-related still forces opus.
    assert decide_tier("what is our auth flow?", cfg, classifier=fixed("question", 0.99)).tier == (
        "opus"
    )
