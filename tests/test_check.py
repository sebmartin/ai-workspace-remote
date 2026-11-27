import shutil

from aiwrlib.check import SHELL_SCRIPTS, run_check
from aiwrlib.compose import stack_compose_argv
from aiwrlib.layout import Checkout, load_stack
from aiwrlib.samba import samba_argv
from conftest import init_host_for_tests, make_stack


def recorder(calls=None, returncode=0, fail_on=None):
    calls = [] if calls is None else calls

    def runner(argv, env):
        calls.append((argv, dict(env)))
        return 1 if fail_on and fail_on(argv) else returncode
    runner.calls = calls
    return runner


def test_check_without_docker_prints_skip(checkout, monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which",
                        lambda n: None if n in ("docker", "shellcheck") else "/usr/bin/" + n)
    runner = recorder()
    rc = run_check(Checkout(checkout), runner=runner)
    out = capsys.readouterr().out
    assert rc == 0 and "SKIP" in out and "Docker is not available" in out
    assert len(runner.calls) == 1
    argv, env = runner.calls[-1]
    assert argv == ["uv", "run", "--with", "pytest", "pytest", "-q", str(checkout / "tests")]
    assert env["AIWR_IN_CHECK"] == "1"


def test_check_without_host_env_skips_samba(checkout, monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n)
    assert run_check(Checkout(checkout), runner=recorder()) == 0
    assert "SKIP Samba: no host.env, run ./aiwr init" in capsys.readouterr().out


def test_check_validates_each_stack_and_samba(checkout, tmp_path, monkeypatch, capsys):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    b = make_stack(checkout, "b", tmp_path)
    co = Checkout(checkout)
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n)
    runner = recorder()
    assert run_check(co, runner=runner) == 0
    argvs = [c[0] for c in runner.calls]
    for s in (load_stack(co, "a"), load_stack(co, "b")):
        assert stack_compose_argv(co, s) + ["config", "-q"] in argvs
    assert samba_argv(co) + ["config", "-q"] in argvs
    shellchecks = [x for x in argvs if x[:2] == ["shellcheck", "-x"]]
    assert len(shellchecks) == 1
    assert str(checkout / "claude/entrypoint.sh") in shellchecks[0]
    assert any(p.endswith(".sh") and "backup/scripts/" in p for p in shellchecks[0])
    assert "FAIL" not in capsys.readouterr().out
    assert SHELL_SCRIPTS[0] == "claude/entrypoint.sh"


def test_check_fails_when_a_compose_config_fails(checkout, tmp_path, monkeypatch, capsys):
    init_host_for_tests(checkout)
    make_stack(checkout, "a", tmp_path)
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n)
    runner = recorder(fail_on=lambda argv: argv[-2:] == ["config", "-q"])
    assert run_check(Checkout(checkout), runner=runner) == 1
    assert "FAIL" in capsys.readouterr().out
    # The remaining steps still run.
    assert runner.calls[-1][0][:4] == ["uv", "run", "--with", "pytest"]


def test_check_uses_shellcheck_image_when_not_installed(checkout, monkeypatch):
    monkeypatch.setattr(shutil, "which",
                        lambda n: None if n == "shellcheck" else "/usr/bin/" + n)
    runner = recorder()
    assert run_check(Checkout(checkout), runner=runner) == 0
    argv = next(c[0] for c in runner.calls if c[0][:3] == ["docker", "run", "--rm"])
    assert f"{checkout}:/mnt:ro" in argv and "koalaman/shellcheck:stable" in argv
    assert "claude/entrypoint.sh" in argv
