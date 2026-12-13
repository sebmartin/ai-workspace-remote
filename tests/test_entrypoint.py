"""The Claude entrypoint, run for real in the image it ships in.

Each test starts a container with a role folder, a home and a workspace from
tmp_path, and a command in place of remote-control that prints what the test
needs to see. CLAUDE_PLUGINS is empty, so no plugin is installed.
"""
import json
import os
import re
import secrets
import subprocess
from pathlib import Path

import pytest

from conftest import REPO

IMAGE = "aiwrtest-claude"

# The first Codex release with `codex login --device-auth`.
OLD_CODEX = "0.44.0"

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


# Prefix for a test command that needs the npm registry: prints OFFLINE and
# exits 0 when it cannot be reached, so the test can skip instead of fail.
ONLINE_OR_SKIP = (
    "curl -fsS -o /dev/null https://registry.npmjs.org/ || { echo OFFLINE; exit 0; }; "
)


def skip_if_offline(r: subprocess.CompletedProcess) -> None:
    if "OFFLINE" in r.stdout:
        pytest.skip("SKIP: the npm registry is not reachable")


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
            cmd=PROBE, user=None, network=None) -> subprocess.CompletedProcess:
        full = prefix + name
        if full not in created:
            env = {"WORKSPACE_UID": str(os.getuid()), "WORKSPACE_GID": str(os.getgid()),
                   "CLAUDE_CONFIG_DIR": "/config", "CLAUDE_PLUGINS": "", **env}
            argv = ["docker", "create", "--name", full]
            if user:
                argv += ["--user", user]
            if network:
                argv += ["--network", network]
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


@pytest.fixture
def root_only_token(image):
    """A named volume holding github_token, owned by root with mode 0600.

    A compose file secret is a bind mount that keeps the host file's owner and
    mode, but Docker Desktop's file sharing ignores host modes, so a bind
    mount cannot show an unreadable secret there. A volume enforces the mode
    on any host."""
    vol = f"aiwrtest-entry-tok-{secrets.token_hex(3)}"
    subprocess.run(["docker", "run", "--rm", "-v", f"{vol}:/s", "--entrypoint", "sh", image,
                    "-c", "printf 'ghp_test\\n' > /s/github_token && chmod 600 /s/github_token"],
                   check=True, capture_output=True)
    yield vol
    subprocess.run(["docker", "volume", "rm", "-f", vol], capture_output=True)


def test_token_reaches_session_when_uid_differs(start, dirs, root_only_token):
    role, home = dirs
    home.chmod(0o777)
    # The first check proves the session's uid cannot read the file itself,
    # so the token can only have come from the read done as root.
    r = start("c5", role, home, env={"WORKSPACE_UID": "4242", "WORKSPACE_GID": "4242"},
              extra_mounts=[f"{root_only_token}:/run/secrets:ro"],
              cmd='! cat /run/secrets/github_token 2>/dev/null'
                  ' && test "$GH_TOKEN" = ghp_test && echo HAVE')
    assert "HAVE" in r.stdout, r.stdout + r.stderr


def test_no_token_path(start, dirs):
    role, home = dirs
    r = start("c7", role, home, cmd="test -z \"${GH_TOKEN:-}\" && echo NONE")
    assert "github: no token" in r.stdout
    assert "NONE" in r.stdout


def test_a_start_that_is_not_root_stops(start, dirs):
    # As when a role Dockerfile ends on `USER claude`.
    role, home = dirs
    role.joinpath("CLAUDE.md").write_text("role instructions\n")
    role.joinpath("settings.json").write_text('{"permissions":{"deny":["Write"]}}')
    r = start("c10", role, home, user="claude", cmd="echo RAN")
    assert r.returncode != 0
    assert "not root, so it could not apply" in r.stdout
    assert "RAN" not in r.stdout


# Answers every request with an error after saving its body, so Claude sends
# the request it would send to the API and then gives up.
FAKE_API = r"""
import http.server, itertools
n = itertools.count()
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        with open(f"/api/req-{next(n)}.json", "wb") as f:
            f.write(body)
        msg = b'{"type":"error","error":{"type":"invalid_request_error","message":"fake"}}'
        self.send_response(400)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(msg)))
        self.end_headers()
        self.wfile.write(msg)
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", 8765), H).serve_forever()
"""


def test_claude_applies_the_managed_files(start, dirs, tmp_path):
    # Checks the Claude version the image installs, offline: the managed
    # CLAUDE.md reaches the prompt, and a deny rule in the role's settings
    # takes the tool away. The second start, without the role's files, is the
    # control showing the tool is otherwise there.
    role, home = dirs
    api = tmp_path / "api"
    api.mkdir()
    api.chmod(0o777)
    api.joinpath("fakeapi.py").write_text(FAKE_API)
    role.joinpath("CLAUDE.md").write_text("AIWRTEST_MANAGED_MARKER\n")
    role.joinpath("settings.json").write_text('{"permissions":{"deny":["Write"]}}')
    env = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:8765", "ANTHROPIC_API_KEY": "sk-ant-aiwrtest",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    cmd = ("python3 /api/fakeapi.py & sleep 1; rm -f /api/req-*.json;"
           " timeout 120 claude -p hi </dev/null; true")

    def requests():
        reqs = [json.loads(f.read_bytes()) for f in sorted(api.glob("req-*.json"))]
        assert reqs, "claude sent no request"
        return reqs, [{t["name"] for t in r.get("tools", [])} for r in reqs]

    r = start("c11", role, home, env=env, extra_mounts=[f"{api}:/api"], cmd=cmd)
    reqs, tools = requests()
    assert all("AIWRTEST_MANAGED_MARKER" in json.dumps(q) for q in reqs), r.stdout + r.stderr
    assert all("Read" in t and "Write" not in t for t in tools), tools

    role.joinpath("CLAUDE.md").unlink()
    role.joinpath("settings.json").unlink()
    start("c11", role, home)
    reqs, tools = requests()
    assert not any("AIWRTEST_MANAGED_MARKER" in json.dumps(q) for q in reqs)
    assert all("Write" in t for t in tools), tools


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


def test_home_settings_that_is_not_an_object_is_left_alone(start, dirs):
    role, home = dirs
    settings = home / "settings.json"
    settings.write_text("[]\n")
    r = start("c12", role, home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "could not read" in r.stdout
    assert settings.read_bytes() == b"[]\n"


def test_node_npm_npx_and_nvm_need_no_login_shell(start, dirs):
    # sh -c is neither a login nor an interactive shell, like docker exec.
    role, home = dirs
    r = start("n1", role, home, cmd=
        'node --version; npm --version >/dev/null && echo NPM;'
        ' npx --version >/dev/null && echo NPX;'
        ' bash -c \'. "$NVM_DIR/nvm.sh" && nvm --version\' >/dev/null && echo NVM')
    lines = r.stdout.splitlines()
    assert any(l.startswith("v24.") for l in lines), r.stdout + r.stderr
    assert {"NPM", "NPX", "NVM"} <= set(lines)


def test_npm_global_install_works_when_uid_differs(start, dirs):
    role, home = dirs
    home.chmod(0o777)
    r = start("n2", role, home, env={"WORKSPACE_UID": "4242", "WORKSPACE_GID": "4242"},
              cmd=ONLINE_OR_SKIP + 'npm install -g --no-fund --no-audit is-number && echo INSTALLED')
    skip_if_offline(r)
    assert "INSTALLED" in r.stdout, r.stdout + r.stderr


def test_codex_runs_with_its_home_in_config(start, dirs):
    role, home = dirs
    r = start("x1", role, home, env={"CODEX_HOME": "/config/codex"},
              cmd='echo "home=$CODEX_HOME"; codex --version; codex login --help')
    assert r.returncode == 0, r.stdout + r.stderr
    assert "home=/config/codex" in r.stdout and "codex-cli " in r.stdout
    assert "--device-auth" in r.stdout
    assert (home / "codex").is_dir() and (home / "codex").stat().st_uid == os.getuid()


def test_codex_updates_on_a_restart(start, dirs):
    # Not a recreate and not a rebuild: the same container, started again.
    role, home = dirs
    home.chmod(0o777)
    cmd = ONLINE_OR_SKIP + (
        f'[ -e /config/old ] || {{ npm install -g --no-fund --no-audit @openai/codex@{OLD_CODEX}'
        ' >/dev/null 2>&1 && touch /config/old; }; '
        'echo "have=$(codex --version)"; echo "latest=$(npm view @openai/codex version)"')
    env = {"CODEX_HOME": "/config/codex", "WORKSPACE_UID": "4242", "WORKSPACE_GID": "4242"}
    first = start("x2", role, home, env=env, cmd=cmd)
    skip_if_offline(first)
    assert f"have=codex-cli {OLD_CODEX}" in first.stdout, first.stdout + first.stderr
    second = start("x2", role, home)
    latest = re.search(r"^latest=(\S+)$", second.stdout, re.M).group(1)
    assert f"have=codex-cli {latest}" in second.stdout, second.stdout + second.stderr
    assert "WARNING: could not update codex" not in second.stdout


def test_codex_update_failure_does_not_stop_the_start(start, dirs):
    role, home = dirs
    r = start("x3", role, home, network="none", cmd="codex --version && echo RAN")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "WARNING: could not update codex" in r.stdout and "RAN" in r.stdout
