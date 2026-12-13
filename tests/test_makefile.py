"""`make smb` output, run against a copy of the Makefile and a test .env."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REPO


@pytest.fixture
def mk(tmp_path) -> Path:
    if shutil.which("make") is None:
        pytest.skip("SKIP: make is not available")
    shutil.copy(REPO / "Makefile", tmp_path / "Makefile")
    return tmp_path


def smb(d: Path, env: str) -> str:
    (d / ".env").write_text(env)
    return subprocess.run(["make", "-s", "smb"], cwd=d, check=True,
                          capture_output=True, text=True).stdout


def test_smb_says_samba_is_off_without_the_profile(mk):
    out = smb(mk, "SMB_PORT=4450\n")
    assert "Samba is off" in out and "smb://" not in out


def test_smb_shows_a_port_other_than_445(mk):
    assert re.search(r"smb://claude@\S+:4450/workspace", smb(mk, "COMPOSE_PROFILES=samba\nSMB_PORT=4450\n"))


def test_smb_leaves_out_port_445(mk):
    out = smb(mk, "COMPOSE_PROFILES=samba\nSMB_PORT=445\n")
    assert re.search(r"smb://claude@[^\s:/]+/workspace", out) and ":445" not in out


def test_smb_finds_samba_among_other_profiles(mk):
    out = smb(mk, "COMPOSE_PROFILES=other,samba\n")
    assert "Samba is off" not in out and re.search(r"smb://claude@[^\s:/]+/workspace", out)


def test_down_covers_the_samba_profile(mk):
    (mk / ".env").write_text("")
    out = subprocess.run(["make", "-n", "down"], cwd=mk, check=True,
                         capture_output=True, text=True).stdout
    assert "--profile '*' down" in out
    assert "--remove-orphans" in out


def dry(d: Path, *args: str) -> str:
    (d / ".env").write_text("")
    return subprocess.run(["make", "-n", *args], cwd=d, check=True,
                          capture_output=True, text=True).stdout


def test_role_defaults(mk):
    assert "exec code bash" in dry(mk, "shell")
    assert "exec other bash" in dry(mk, "shell", "ROLE=other")
    assert "run --rm code claude auth login" in dry(mk, "login")
    assert "run --rm other claude auth login" in dry(mk, "login", "ROLE=other")
    assert "docker compose restart code\n" in dry(mk, "restart")
    assert "docker compose restart other\n" in dry(mk, "restart", "ROLE=other")
    assert "exec code claude plugin list" in dry(mk, "plugins")
    assert "exec other claude plugin list" in dry(mk, "plugins", "ROLE=other")


def test_build_builds_the_base_first(mk):
    assert dry(mk, "build").splitlines() == [
        "docker compose --profile build-only build base", "docker compose build"]


def test_codex_login_builds_then_signs_in_with_a_device_code(mk):
    out = dry(mk, "codex-login")
    assert "run --rm code codex login --device-auth" in out
    assert out.index("--profile build-only build base") < out.index("codex login")
    assert "run --rm other codex login --device-auth" in dry(mk, "codex-login", "ROLE=other")


def test_login_builds_first(mk):
    out = dry(mk, "login")
    assert out.index("build") < out.index("claude auth login")


def test_rebuild_builds_base_first_and_code_without_pull(mk):
    out = dry(mk, "rebuild")
    base = out.index("--profile build-only build --pull --no-cache base")
    rest = out.index("grep -vx code")
    code = out.index("build --no-cache code")
    assert base < rest < code and "--pull --no-cache code" not in out


def test_help_lists_codex_login(mk):
    out = subprocess.run(["make", "-s", "help"], cwd=mk, check=True,
                         capture_output=True, text=True).stdout
    assert "codex-login" in out
