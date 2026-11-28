import json
import re

import pytest

from aiwrlib.compose import compose_env, stack_compose_argv
from aiwrlib.layout import Checkout, load_stack
from aiwrlib.lifecycle import backup_now, login, plugins, run_verb, shell, smb_info
from aiwrlib.samba import samba_argv
from aiwrlib.ui import AiwrError
from conftest import init_host_for_tests, make_stack


def recorder(calls, rc=0):
    def runner(argv, env):
        calls.append(argv)
        return rc
    return runner


def test_stack_compose_argv(checkout, tmp_path):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    co = Checkout(checkout)
    sd = checkout / "stacks/a"
    assert stack_compose_argv(co, a) == [
        "docker", "compose", "-p", "a", "--project-directory", str(checkout),
        "--env-file", str(sd / "stack.env"), "--env-file", str(checkout / "host.env"),
        "-f", str(checkout / "compose/stack.yml"),
        "-f", str(sd / "roles/chat/compose.yml"), "-f", str(sd / "roles/code/compose.yml")]


def test_shell_environment_does_not_override_stack_env(checkout, tmp_path, monkeypatch):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    for k in ["AIWR_ROOT", "WORKSPACE_PATH", "TZ", "SMB_USER"]:
        monkeypatch.setenv(k, "/elsewhere")
    env = compose_env(Checkout(checkout), a)
    assert not {"AIWR_ROOT", "WORKSPACE_PATH", "TZ", "SMB_USER"} & env.keys()
    assert env["STACK_NAME"] == "a" and env["AIWR_STACK_DIR"] == str(checkout / "stacks/a")
    assert env["AIWR_CHECKOUT"] == str(checkout)


def test_missing_host_env_is_reported(checkout, tmp_path):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    (checkout / "host.env").unlink()
    with pytest.raises(AiwrError, match="host.env is missing"):
        compose_env(Checkout(checkout), a)


def _setup(checkout, tmp_path, *names):
    init_host_for_tests(checkout)
    for n in names:
        make_stack(checkout, n, tmp_path)
    co = Checkout(checkout)
    return co, stack_compose_argv(co, load_stack(co, names[0]))


def test_up_builds_base_then_starts(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    assert run_verb(co, "up", "a", [], recorder(calls)) == 0
    assert [c[len(base):] for c in calls[:2]] == [
        ["--profile", "build-only", "build", "claude-base"],
        ["up", "-d", "--build", "--remove-orphans"]]
    assert calls[2] == samba_argv(co) + ["up", "-d", "--build", "--remove-orphans"]
    assert len(calls) == 3


def test_up_backup_only_skips_base(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    run_verb(co, "up", "a", ["backup"], recorder(calls))
    assert [c[len(base):] for c in calls[:1]] == [["up", "-d", "--build", "backup"]]
    assert calls[1] == samba_argv(co) + ["up", "-d", "--build", "--remove-orphans"]
    assert len(calls) == 2


def test_up_role_builds_base_and_names_the_role(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    run_verb(co, "up", "a", ["chat"], recorder(calls))
    assert [c[len(base):] for c in calls[:2]] == [
        ["--profile", "build-only", "build", "claude-base"],
        ["up", "-d", "--build", "chat"]]
    assert len(calls) == 3 and calls[2][:3] == ["docker", "compose", "-p"] and calls[2][3] != "a"


def test_failed_base_build_stops_up(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a")
    calls = []
    assert run_verb(co, "up", "a", [], recorder(calls, rc=3)) == 3
    assert len(calls) == 1


def test_build_is_fresh(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    run_verb(co, "build", "a", [], recorder(calls))
    assert [c[len(base):] for c in calls] == [
        ["--profile", "build-only", "build", "--pull", "--no-cache", "claude-base"],
        ["build", "--no-cache"]]


def test_down_one_stack_touches_only_it(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a", "b")
    calls = []
    run_verb(co, "down", "a", [], recorder(calls))
    assert len(calls) == 1
    assert calls[0][:4] == ["docker", "compose", "-p", "a"] and calls[0][len(base):] == ["down"]


def test_no_stack_loops_over_all_and_returns_worst(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a", "b")
    calls = []
    rcs = iter([0, 2])
    run_verb(co, "ps", None, [], lambda argv, env: (calls.append(argv), next(rcs))[1])
    assert [c[3] for c in calls] == ["a", "b"]
    rcs = iter([0, 2])
    assert run_verb(co, "ps", None, [], lambda argv, env: next(rcs)) == 2


def test_logs_follows_only_a_named_stack(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    run_verb(co, "logs", "a", [], recorder(calls))
    run_verb(co, "logs", None, [], recorder(calls))
    assert calls[0][len(base):] == ["logs", "--tail=100", "-f"]
    assert calls[1][len(base):] == ["logs", "--tail=100"]


def test_unknown_service_is_refused(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a")
    calls = []
    with pytest.raises(AiwrError) as e:
        run_verb(co, "restart", "a", ["nope"], recorder(calls))
    assert all(w in e.value.hint for w in ("chat", "code", "backup")) and not calls


def test_up_refuses_src_mount_containing_checkout(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a")
    env_file = checkout / "stacks/a/stack.env"
    lines = [f"SRC_MOUNT={checkout.parent}" if l.startswith("SRC_MOUNT=") else l
             for l in env_file.read_text().splitlines()]
    env_file.write_text("\n".join(lines) + "\n")
    calls = []
    with pytest.raises(AiwrError, match="contains this checkout"):
        run_verb(co, "up", "a", [], recorder(calls))
    assert not calls


def test_login_builds_then_runs_auth(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    assert login(co, "a", "chat", recorder(calls)) == 0
    assert [c[len(base):] for c in calls] == [
        ["--profile", "build-only", "build", "claude-base"],
        ["build", "chat"],
        ["run", "--rm", "--no-deps", "chat", "claude", "auth", "login"]]


def test_login_refuses_backup(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a")
    calls = []
    with pytest.raises(AiwrError):
        login(co, "a", "backup", recorder(calls))
    assert not calls


def test_login_refuses_src_mount_containing_checkout(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a")
    env_file = checkout / "stacks/a/stack.env"
    lines = [f"SRC_MOUNT={checkout.parent}" if l.startswith("SRC_MOUNT=") else l
             for l in env_file.read_text().splitlines()]
    env_file.write_text("\n".join(lines) + "\n")
    calls = []
    with pytest.raises(AiwrError, match="contains this checkout"):
        login(co, "a", "code", recorder(calls))
    assert not calls


def test_shell_and_backup_now(checkout, tmp_path):
    co, base = _setup(checkout, tmp_path, "a")
    calls = []
    assert shell(co, "a", "code", recorder(calls)) == 0
    assert calls[0][len(base):] == ["exec", "code", "bash"]
    calls.clear()
    assert backup_now(co, "a", recorder(calls)) == 0
    assert [c[len(base):] for c in calls] == [
        ["exec", "backup", "/opt/aiwr/commit.sh"],
        ["exec", "backup", "/opt/aiwr/transcripts.sh"]]


def test_backup_now_runs_second_job_after_a_failure(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a")
    calls, rcs = [], iter([3, 1])
    rc = backup_now(co, "a", lambda argv, env: (calls.append(argv), next(rcs))[1])
    assert rc == 3 and len(calls) == 2


def test_smb_info_lists_each_share(checkout, tmp_path):
    co, _ = _setup(checkout, tmp_path, "a", "b")
    out = smb_info(co)
    assert re.search(r"smb://\S+/a\b", out) and re.search(r"smb://\S+/b\b", out)
    assert "aiwrtest" in out and (checkout / "secrets/smb_password").read_text() in out


def _fake_docker(tmp_path, monkeypatch, stdout, rc=0):
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    out = tmp_path / "out.txt"
    out.write_text(stdout)
    exe = bindir / "docker"
    exe.write_text(f"#!/bin/sh\ncat '{out}'\nexit {rc}\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")


def test_plugins_prints_id_version_enabled(checkout, tmp_path, monkeypatch, capsys):
    co, _ = _setup(checkout, tmp_path, "a")
    _fake_docker(tmp_path, monkeypatch,
                 '[{"id": "x@m", "version": "1", "enabled": true, "extra": 2}]')
    capsys.readouterr()
    assert plugins(co, "a", "chat") == 0
    assert json.loads(capsys.readouterr().out) == [
        {"id": "x@m", "version": "1", "enabled": True}]


@pytest.mark.parametrize("out", ['{"plugins": []}', '["x@m"]', "not json"])
def test_plugins_reports_unexpected_output(checkout, tmp_path, monkeypatch, out):
    co, _ = _setup(checkout, tmp_path, "a")
    _fake_docker(tmp_path, monkeypatch, out)
    with pytest.raises(AiwrError):
        plugins(co, "a", "chat")
