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


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    home: Path,
    lines: object = None,
) -> tuple[object, str]:
    from codebaton import cli

    started: list[int] = []

    class Done:
        def __init__(self) -> None:
            started.append(1)

        def lines(self, wait: float = 0.5) -> list[str]:
            if callable(lines):
                return lines()  # type: ignore[no-any-return]
            return ["A new release of codebaton is available"]

    monkeypatch.setenv("CODEBATON_HOME", str(home))
    monkeypatch.chdir(home)
    monkeypatch.setattr(cli.sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(update_check, "BackgroundCheck", Done)
    monkeypatch.setattr(cli.sys, "argv", ["codebaton", *argv])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    err = capsys.readouterr().err
    return exit_info.value.code, err + ("" if started else "<no lookup>")


def test_main_prints_notice_after_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, err = _run_main(monkeypatch, capsys, ["report", "--since", "1d", "--json"], tmp_path)
    assert code in (None, 0)
    assert "A new release of codebaton is available" in err.rstrip().splitlines()[-1]


def test_main_skips_notice_after_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, err = _run_main(monkeypatch, capsys, ["no-such-command"], tmp_path)
    assert code == 2 and "new release" not in err  # the exit code still propagates

    def broken() -> list[str]:
        raise RuntimeError("boom")

    code, err = _run_main(
        monkeypatch, capsys, ["report", "--since", "1d", "--json"], tmp_path, lines=broken
    )
    assert code in (None, 0) and "boom" not in err


def test_no_lookup_for_update_help_and_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for argv in (["--version"], ["--help"], ["help"], ["status", "--help"]):
        code, err = _run_main(monkeypatch, capsys, argv, tmp_path)
        assert code in (None, 0) and err.endswith("<no lookup>"), argv
    from codebaton import cli

    monkeypatch.setattr(cli.sys.stderr, "isatty", lambda: True)
    assert not cli._wants_update_notice(["codebaton", "update"])
    assert not cli._wants_update_notice(["codebaton", "--some-option", "update", "0.2.0"])
    assert not cli._wants_update_notice(["codebaton", "report", "-h"])
    assert cli._wants_update_notice(["codebaton", "status"])
    assert cli._wants_update_notice(["codebaton", "use", "claude", "help"])  # task text
    monkeypatch.setattr(cli.sys.stderr, "isatty", lambda: False)
    assert not cli._wants_update_notice(["codebaton", "status"])


def test_attempt_is_cached_even_if_lookup_never_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path))

    def interrupted() -> str:
        raise KeyboardInterrupt  # stands in for the process ending mid-lookup

    with pytest.raises(KeyboardInterrupt):
        latest_version(now=1000.0, fetch=interrupted)
    calls: list[int] = []
    assert latest_version(now=1000.0 + 60, fetch=lambda: calls.append(1) or "0.2.0") is None
    assert calls == []  # no new request within the hour
    assert latest_version(now=1000.0 + 3700, fetch=lambda: calls.append(1) or "0.2.0") == "0.2.0"
    assert calls == [1]  # retried after an hour, not a day
    assert not list(tmp_path.glob("*.tmp"))


def test_notice_skipped_when_the_command_exits_non_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Like an agent session that exits 1: accepted in D-054, the next command shows it."""
    from codebaton import cli

    def agent_exits_1() -> None:
        raise SystemExit(1)

    monkeypatch.setattr(cli, "app", agent_exits_1)
    code, err = _run_main(monkeypatch, capsys, ["use", "claude"], tmp_path)
    assert code == 1 and "new release" not in err


def test_failed_lookup_keeps_previous_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path))
    assert latest_version(now=1000.0, fetch=lambda: "0.2.0") == "0.2.0"
    day_later = 1000.0 + 25 * 3600
    assert latest_version(now=day_later, fetch=lambda: None) == "0.2.0"  # offline


def test_cache_write_failure_leaves_no_temp_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path))

    def refuse(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(update_check.os, "replace", refuse)
    assert latest_version(now=1000.0, fetch=lambda: "0.2.0") == "0.2.0"  # still answers
    assert not list(tmp_path.glob("*.tmp"))


def test_app_has_no_global_options_with_values() -> None:
    """_wants_update_notice takes the first non-option argument as the command, which is
    only right while every option before the command is a flag. Fails if one is added."""
    from typer.main import get_command

    from codebaton.cli import app

    group = get_command(app)
    valued = [
        p.name
        for p in group.params
        if p.param_type_name == "option" and not getattr(p, "is_flag", False)
    ]
    assert valued == []


def test_stale_temp_files_from_killed_writes_are_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path))
    old = tmp_path / "update_check.json.12345.tmp"  # a process killed between write and rename
    fresh = tmp_path / "update_check.json.67890.tmp"  # another process writing right now
    old.write_text("{}")
    fresh.write_text("{}")
    os.utime(old, (0, 0))
    latest_version(now=1000.0, fetch=lambda: "0.2.0")
    assert not old.exists() and fresh.exists()


def test_failed_first_lookup_is_retried_after_an_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path))
    assert latest_version(now=1000.0, fetch=lambda: None) is None  # offline on first run
    calls: list[int] = []
    assert latest_version(now=1000.0 + 3700, fetch=lambda: calls.append(1) or "0.2.0") == "0.2.0"
    assert calls == [1]  # not silenced for a day


def test_repo_option_before_update_is_a_usage_error_without_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--repo` belongs to each command, so `codebaton --repo x update` never runs `update`."""
    code, err = _run_main(monkeypatch, capsys, ["--repo", "x", "update"], tmp_path)
    assert code == 2 and "new release" not in err
