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


def dry(d: Path, *args: str) -> str:
    (d / ".env").write_text("")
    return subprocess.run(["make", "-n", *args], cwd=d, check=True,
                          capture_output=True, text=True).stdout


def test_role_defaults(mk):
    assert "exec -u claude chat bash" in dry(mk, "shell")
    assert "exec -u claude code bash" in dry(mk, "shell", "ROLE=code")
    assert "run --rm code claude auth login" in dry(mk, "login")
    assert "run --rm chat claude auth login" in dry(mk, "login", "ROLE=chat")


def test_exec_targets_that_run_claude_use_the_claude_user(mk):
    assert "exec -u claude $role claude plugin list --json" in dry(mk, "plugins")
    out = dry(mk, "backup-now")
    assert "exec backup /opt/aiwr/commit.sh" in out and "-u claude" not in out


def test_login_builds_first(mk):
    out = dry(mk, "login")
    assert out.index("build") < out.index("claude auth login")


def test_restart_covers_both_roles(mk):
    assert "restart chat code" in dry(mk, "restart")


def test_rebuild_builds_code_separately_without_pull(mk):
    out = dry(mk, "rebuild")
    assert "grep -vx code" in out
    assert "build --no-cache code" in out and "--pull --no-cache code" not in out
