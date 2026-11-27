import subprocess
from pathlib import Path

from aiwrlib.cli import main

REPO = Path(__file__).resolve().parent.parent


def test_help_runs_through_uv():
    r = subprocess.run([str(REPO / "aiwr"), "--help"], capture_output=True, text=True)
    assert r.returncode == 0
    for verb in ["init", "add-role", "up", "down", "restart", "build", "logs", "ps",
                 "login", "shell", "plugins", "backup-now", "smb", "check"]:
        assert verb in r.stdout


def test_error_is_printed_and_returns_1(checkout, capsys):
    assert main(["up", "nosuchstack"], checkout=checkout) == 1
    assert "nosuchstack" in capsys.readouterr().err


def test_hint_is_printed_in_red(checkout, capsys):
    main(["up", "nosuchstack"], checkout=checkout)
    assert "\033[31mRun ./aiwr init nosuchstack.\033[0m" in capsys.readouterr().err
