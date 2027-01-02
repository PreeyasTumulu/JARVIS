from __future__ import annotations

import shutil
import socket
import sys
from pathlib import Path

import pytest
from rich.console import Console

from jarvis.cli import build_parser, main
from jarvis.config import ConfigError, Settings
from jarvis.server.serve import run_serve
from tests.conftest import REPO


def test_parser_knows_the_commands() -> None:
    parser = build_parser()
    assert parser.parse_args(["chat", "--speak"]).speak is True
    assert parser.parse_args(["ask", "open notepad"]).text == "open notepad"
    assert parser.parse_args(["audit", "--last", "5"]).last == 5


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert "jarvis" in capsys.readouterr().out


def test_audit_without_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert main(["audit"]) == 0
    assert "No audit log yet" in capsys.readouterr().out


def from_the_start_menu(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> tuple[int, list[tuple[str, Path | None]]]:
    """Run it without a console: how it ended, and what its windows said."""
    said: list[tuple[str, Path | None]] = []
    monkeypatch.setattr(
        "jarvis.platform.trouble.show", lambda text, file=None: said.append((text, file))
    )
    with monkeypatch.context() as gone:
        gone.setattr(sys, "stdout", None)
        gone.setattr(sys, "stderr", None)
        return main([command]), said


@pytest.fixture
def typo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copy(REPO / "config" / "jarvis.toml", tmp_path)
    mine = tmp_path / "local.toml"
    mine.write_text("[voice]\nwake_wrod_enabled = true\n", "utf-8")
    monkeypatch.setenv("JARVIS_CONFIG_DIR", str(tmp_path))
    return mine


@pytest.mark.parametrize("command", ["serve", "open"])
def test_without_a_console_a_window_says_what_is_wrong(
    monkeypatch: pytest.MonkeyPatch, typo: Path, command: str
) -> None:
    code, ((text, file),) = from_the_start_menu(monkeypatch, command)
    assert code == 2
    assert "Jarvis could not start." in text
    assert "[voice] wake_wrod_enabled: there is no such setting." in text
    assert file == typo


def test_a_program_that_runs_jarvis_never_gets_a_window(
    monkeypatch: pytest.MonkeyPatch, typo: Path
) -> None:
    assert from_the_start_menu(monkeypatch, "claude-hook") == (2, [])


def test_with_a_console_it_is_printed(typo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["serve"]) == 2
    assert "there is no such setting" in capsys.readouterr().out


def test_an_end_nobody_expected_is_told_too(monkeypatch: pytest.MonkeyPatch) -> None:
    def breaks(*_: object) -> int:
        raise OSError("database is locked")

    monkeypatch.setattr("jarvis.cli._run", breaks)
    told = ("Jarvis had to stop.\n\ndatabase is locked\n\nThe log has more.", None)
    assert from_the_start_menu(monkeypatch, "serve") == (1, [told])


def test_another_program_on_the_port_is_named(settings: Settings) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        port = other.getsockname()[1]
        with pytest.raises(ConfigError, match=f"Another program uses port {port}"):
            run_serve(settings, Console(), port=port, voice=False, wake=False, verbose=False)
