"""The Claude entrypoint, run for real in the image it ships in.

Each test starts a container with a role folder, a home and a workspace from
tmp_path, and a command in place of remote-control that prints what the test
needs to see. CLAUDE_PLUGINS is empty, so no plugin is installed.
"""
import json
import os
import secrets
import subprocess
from pathlib import Path

import pytest

from conftest import REPO

IMAGE = "aiwrtest-claude"

# Runs as the claude user, after the entrypoint has dropped root.
PROBE = r"""
for f in /etc/claude-code/* /etc/claude-code/managed-settings.d/*; do
  [ -f "$f" ] && stat -c '%n %U %a' "$f"
done
for f in /etc/claude-code /etc/claude-code/managed-settings.d \
         /etc/claude-code/* /etc/claude-code/managed-settings.d/*; do
  [ -e "$f" ] && [ -w "$f" ] && echo "writable $f"
done
true
"""


@pytest.fixture(scope="module")
def image():
    try:
        ok = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    except FileNotFoundError:
        ok = False
    if not ok:
        pytest.skip("SKIP: Docker is not available")
    subprocess.run(["docker", "build", "-q", "-t", IMAGE, str(REPO / "claude")],
                   check=True, capture_output=True)
    return IMAGE


@pytest.fixture
def dirs(tmp_path):
    role, home, ws = (tmp_path / n for n in ("role", "home", "ws"))
    for d in (role, home, ws):
        d.mkdir()
    return role, home


@pytest.fixture
def start(image, tmp_path):
    """start(name, role, home, ...) creates the container on its first call
    and starts it again, unchanged, on every later call with that name."""
    prefix = f"aiwrtest-entry-{secrets.token_hex(3)}-"
    created = set()

    def run(name, role, home, workdir="/workspace", env={}, extra_mounts=[],
            cmd=PROBE) -> subprocess.CompletedProcess:
        full = prefix + name
        if full not in created:
            env = {"WORKSPACE_UID": str(os.getuid()), "WORKSPACE_GID": str(os.getgid()),
                   "CLAUDE_CONFIG_DIR": "/config", "CLAUDE_PLUGINS": "", **env}
            argv = ["docker", "create", "--name", full]
            for k, v in env.items():
                argv += ["-e", f"{k}={v}"]
            argv += ["-v", f"{role}:/role:ro", "-v", f"{home}:/config",
                     "-v", f"{tmp_path / 'ws'}:/workspace"]
            for m in extra_mounts:
                argv += ["-v", m]
            argv += ["-w", workdir, image, "sh", "-c", cmd]
            subprocess.run(argv, check=True, capture_output=True)
            created.add(full)
        return subprocess.run(["docker", "start", "-a", full],
                              capture_output=True, text=True, timeout=600)

    yield run
    for full in created:
        subprocess.run(["docker", "rm", "-f", full], capture_output=True)


def test_managed_files_are_root_owned_and_cleared(start, dirs):
    role, home = dirs
    role.joinpath("CLAUDE.md").write_text("role instructions\n")
    role.joinpath("settings.json").write_text(
        '{"permissions":{"additionalDirectories":["/workspace"]}}')
    out = start("c1", role, home).stdout
    assert "/etc/claude-code/CLAUDE.md root 644" in out
    assert "/etc/claude-code/managed-settings.d/50-role.json root 644" in out
    assert "writable" not in out

    role.joinpath("CLAUDE.md").unlink()
    role.joinpath("settings.json").unlink()
    out = start("c1", role, home).stdout
    assert "/etc/claude-code/CLAUDE.md" not in out
    assert "50-role.json" not in out


def test_home_files_are_kept(start, dirs):
    role, home = dirs
    home.joinpath("CLAUDE.md").write_text("mine\n")
    home.joinpath(".credentials.json").write_text('{"t":1}')
    home.joinpath("settings.json").write_text('{"theme": "dark"}\n')
    before = {f: home.joinpath(f).read_bytes() for f in ["CLAUDE.md", ".credentials.json"]}
    start("c2", role, home)
    assert {f: home.joinpath(f).read_bytes() for f in before} == before
    assert json.loads(home.joinpath("settings.json").read_text()) == {
        "theme": "dark", "autoMemoryEnabled": False}


def test_auto_memory_already_set_is_untouched(start, dirs):
    role, home = dirs
    settings = home / "settings.json"
    settings.write_text('{"autoMemoryEnabled": true}\n')
    start("c6", role, home)
    assert settings.read_bytes() == b'{"autoMemoryEnabled": true}\n'


def test_first_run_answers_use_the_working_directory(start, dirs, tmp_path):
    role, home = dirs
    src = tmp_path / "src"
    src.mkdir()
    r = start("c3", role, home, workdir="/src", extra_mounts=[f"{src}:/src"])
    assert r.returncode == 0, r.stdout + r.stderr
    cfg = home / ".claude.json"
    d = json.loads(cfg.read_text())
    assert d["hasCompletedOnboarding"] and d["hasUsedRemoteControl"] and d["remoteDialogSeen"]
    assert d["projects"]["/src"]["hasTrustDialogAccepted"] is True
    assert oct(cfg.stat().st_mode & 0o777) == "0o600"

    # Not userID, which Claude itself replaces on start.
    cfg.write_text(json.dumps({**d, "aiwrtestKey": "x"}))
    start("c3", role, home)
    d = json.loads(cfg.read_text())
    assert d["aiwrtestKey"] == "x"
    assert d["projects"]["/src"]["hasTrustDialogAccepted"] is True


def test_invalid_role_settings_stops_start(start, dirs):
    role, home = dirs
    role.joinpath("settings.json").write_text("{not json")
    r = start("c4", role, home)
    assert r.returncode != 0
    assert "/role/settings.json is not valid JSON" in r.stdout + r.stderr


def test_token_reaches_session_when_uid_differs(start, dirs, tmp_path):
    role, home = dirs
    tok = tmp_path / "tok"
    tok.write_text("ghp_test\n")
    tok.chmod(0o600)
    home.chmod(0o777)
    r = start("c5", role, home, env={"WORKSPACE_UID": "4242", "WORKSPACE_GID": "4242"},
              extra_mounts=[f"{tok}:/run/secrets/github_token:ro"],
              cmd='test "$GH_TOKEN" = ghp_test && echo HAVE')
    assert "HAVE" in r.stdout, r.stdout + r.stderr


def test_no_token_path(start, dirs):
    role, home = dirs
    r = start("c7", role, home, cmd="test -z \"${GH_TOKEN:-}\" && echo NONE")
    assert "github: no token" in r.stdout
    assert "NONE" in r.stdout


def test_workspace_default_is_seeded_in_the_home(start, dirs):
    role, home = dirs
    env = {"AI_WORKSPACE_CONFIG_DIR": "/config/ai-workspace"}
    r = start("c8", role, home, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    cfg = home / "ai-workspace" / "config.json"
    assert json.loads(cfg.read_text()) == {"default_workspace": "/workspace"}


def test_workspace_default_set_by_the_user_survives(start, dirs):
    role, home = dirs
    cfg = home / "ai-workspace" / "config.json"
    cfg.parent.mkdir()
    cfg.write_text('{"default_workspace": "/elsewhere"}\n')
    start("c9", role, home, env={"AI_WORKSPACE_CONFIG_DIR": "/config/ai-workspace"})
    assert cfg.read_bytes() == b'{"default_workspace": "/elsewhere"}\n'
