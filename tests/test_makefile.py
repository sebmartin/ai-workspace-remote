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
