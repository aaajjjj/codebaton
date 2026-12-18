"""pip-style update notice: version compare, upgrade command, daily cache, opt-outs."""

from __future__ import annotations

from pathlib import Path

import pytest

from codebaton import update_check
from codebaton.update_check import latest_version, notice, parse_version, upgrade_command


def test_parse_version_ignores_prereleases() -> None:
    assert parse_version("0.2.0") == (0, 2, 0)
    assert parse_version("0.10.1") > parse_version("0.9.9")  # type: ignore[operator]
    assert parse_version("0.3.0rc1") is None and parse_version("") is None


def test_notice_only_when_newer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_check.sys, "prefix", "/Users/me/.local/pipx/venvs/codebaton")
    lines = notice("0.1.0", "0.2.0")
    assert lines[0] == "A new release of codebaton is available: 0.1.0 → 0.2.0"
    assert lines[1] == "To update, run: codebaton update   (or: pipx upgrade codebaton)"
    assert lines[2].endswith("/releases/tag/v0.2.0")
    assert notice("0.2.0", "0.2.0") == [] and notice("0.3.0", "0.2.0") == []
    assert notice("0.1.0", None) == [] and notice("0.1.0", "1.0.0b1") == []


def test_upgrade_command_matches_install_method() -> None:
    uv, pipx, venv, py = (
        "/h/.local/share/uv/tools/codebaton",
        "/h/.local/pipx/venvs/codebaton",
        "/proj/venv",
        "/proj/venv/bin/python",
    )
    assert upgrade_command(None, uv, py) == "uv tool upgrade codebaton"
    assert upgrade_command(None, pipx, py) == "pipx upgrade codebaton"
    assert upgrade_command(None, venv, py) == (
        "/proj/venv/bin/python -m pip install --upgrade codebaton"
    )


def test_upgrade_command_pins_a_version() -> None:
    py = "/proj/venv/bin/python"
    assert upgrade_command("0.1.0", "/h/.local/share/uv/tools/codebaton", py) == (
        "uv tool install --force codebaton==0.1.0"
    )
    assert upgrade_command("0.1.0", "/h/.local/pipx/venvs/codebaton", py) == (
        "pipx install --force codebaton==0.1.0"
    )
    assert upgrade_command("0.1.0", "/proj/venv", py) == (
        "/proj/venv/bin/python -m pip install codebaton==0.1.0"
    )


def test_pypi_is_asked_at_most_once_a_day(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path))
    calls: list[int] = []

    def fetch() -> str:
        calls.append(1)
        return "0.2.0"

    assert latest_version(now=1000.0, fetch=fetch) == "0.2.0"
    assert latest_version(now=1000.0 + 3600, fetch=fetch) == "0.2.0"  # cached
    assert len(calls) == 1
    assert latest_version(now=1000.0 + 25 * 3600, fetch=fetch) == "0.2.0"
    assert len(calls) == 2


def test_check_is_silent_when_disabled_or_editable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_check, "latest_version", lambda: "99.0.0")
    monkeypatch.setattr(update_check, "installed_version", lambda: "0.1.0")
    monkeypatch.setattr(update_check, "is_editable_install", lambda: False)
    monkeypatch.delenv("CODEBATON_NO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("CI", raising=False)
    assert update_check.check()[0].endswith("0.1.0 → 99.0.0")
    monkeypatch.setenv("CODEBATON_NO_UPDATE_CHECK", "1")
    assert update_check.check() == []
    monkeypatch.delenv("CODEBATON_NO_UPDATE_CHECK")
    monkeypatch.setattr(update_check, "is_editable_install", lambda: True)
    assert update_check.check() == []


def test_update_command(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from codebaton.cli import app

    monkeypatch.setattr(update_check, "installed_version", lambda: "0.1.0")
    monkeypatch.setattr(update_check, "is_editable_install", lambda: False)
    monkeypatch.setattr(update_check.sys, "prefix", "/h/.local/pipx/venvs/codebaton")
    runner = CliRunner()
    result = runner.invoke(app, ["update", "0.2.0", "--dry-run"])
    assert result.exit_code == 0
    assert "0.1.0 -> 0.2.0: pipx install --force codebaton==0.2.0" in result.output
    assert runner.invoke(app, ["update", "latest-ish"]).exit_code == 2
    monkeypatch.setattr(update_check, "is_editable_install", lambda: True)
    assert "git pull" in runner.invoke(app, ["update"]).output


def test_background_check_returns_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_check, "check", lambda: ["new release"])
    assert update_check.BackgroundCheck().lines(wait=2) == ["new release"]


def test_background_check_gives_up_when_slow(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    release = threading.Event()

    def slow() -> list[str]:
        release.wait(5)
        return ["too late"]

    monkeypatch.setattr(update_check, "check", slow)
    assert update_check.BackgroundCheck().lines(wait=0.05) == []
    release.set()


def test_notice_shown_after_commands_but_not_update(monkeypatch: pytest.MonkeyPatch) -> None:
    from codebaton import cli

    monkeypatch.setattr(cli.sys.stderr, "isatty", lambda: True)
    assert cli._wants_update_notice(["codebaton", "status"])
    assert cli._wants_update_notice(["codebaton"])
    assert not cli._wants_update_notice(["codebaton", "update"])
    monkeypatch.setattr(cli.sys.stderr, "isatty", lambda: False)
    assert not cli._wants_update_notice(["codebaton", "status"])
