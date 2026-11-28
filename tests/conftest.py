import os
import secrets
import shutil
import socket
import sys
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
EXCLUDE = {".git", "stacks", "host.env", "secrets", ".aiwr", ".dev-work",
           "old-version", "__pycache__", ".pytest_cache", ".DS_Store", "._*"}

from aiwrlib.cli import main  # noqa: E402
from aiwrlib.layout import Checkout, Stack, load_stack  # noqa: E402


@pytest.fixture
def checkout(tmp_path) -> Path:
    dest = tmp_path / "checkout"
    shutil.copytree(REPO, dest, symlinks=True, ignore=shutil.ignore_patterns(*EXCLUDE))
    return dest


def snapshot(*paths) -> dict:
    """Mode, mtime and bytes of every file under each path."""
    out = {}
    for p in map(Path, paths):
        if p.is_dir():
            files = sorted(f for f in p.rglob("*") if f.is_file())
        elif p.is_file():
            files = [p]
        else:
            files = []
        for f in files:
            st = f.stat()
            out[f] = (st.st_mode, st.st_mtime_ns, f.read_bytes())
    return out


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def init_host_for_tests(checkout: Path) -> None:
    """Set up the host with a test login, a free port and a unique project."""
    rc = main(["init", "--set", "SMB_USER=aiwrtest", "--set", "SMB_BIND_IP=127.0.0.1",
               "--set", "TZ=UTC", "--set", f"SMB_PORT={free_port()}",
               "--set", f"SMB_PROJECT=aiwrtest-samba-{secrets.token_hex(3)}"],
              checkout=checkout)
    assert rc == 0


@pytest.fixture
def docker():
    try:
        ok = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    except FileNotFoundError:
        ok = False
    if not ok:
        pytest.skip("SKIP: Docker is not available")


def make_stack(checkout: Path, name: str, base: Path, **overrides: str) -> Stack:
    """Create a stack owned by the current user, with its root and backup under base/name."""
    values = {"AIWR_ROOT": str(base / name / "root"),
              "BACKUP_MOUNT": str(base / name / "backup"),
              "WORKSPACE_UID": str(os.getuid()), "WORKSPACE_GID": str(os.getgid()),
              "GIT_USER_NAME": "Test User", "GIT_USER_EMAIL": "test@example.com",
              **overrides}
    argv = ["init", name]
    for key, value in values.items():
        argv += ["--set", f"{key}={value}"]
    assert main(argv, checkout=checkout) == 0
    return load_stack(Checkout(checkout), name)
