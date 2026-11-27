import subprocess

import pytest

from conftest import REPO


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True,
                          text=True, check=True).stdout


def test_nothing_private_is_tracked():
    files = git("ls-files").splitlines()
    assert any(f.startswith("templates/roles/code/") for f in files)
    assert not [f for f in files if f.startswith("stacks/") or f == "host.env"
                or "secrets/" in f or f.startswith(".aiwr/")]
    for gone in ["Makefile", "docker-compose.yml", ".env.example", "scripts/init.sh"]:
        assert gone not in files


@pytest.mark.parametrize("path", ["stacks/x/stack.env", "stacks/x/secrets/github_token_code",
                                  "host.env", "secrets/smb_password",
                                  ".aiwr/samba/smb.conf"])
def test_private_paths_are_ignored(path):
    assert subprocess.run(["git", "check-ignore", "-q", path], cwd=REPO).returncode == 0
