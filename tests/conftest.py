import shutil
import sys
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
EXCLUDE = {".git", "stacks", "host.env", "secrets", ".aiwr", ".dev-work",
           "old-version", "__pycache__", ".pytest_cache"}


@pytest.fixture
def checkout(tmp_path) -> Path:
    dest = tmp_path / "checkout"
    shutil.copytree(REPO, dest, symlinks=True, ignore=shutil.ignore_patterns(*EXCLUDE))
    return dest


@pytest.fixture
def docker():
    try:
        ok = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    except FileNotFoundError:
        ok = False
    if not ok:
        pytest.skip("SKIP: Docker is not available")
