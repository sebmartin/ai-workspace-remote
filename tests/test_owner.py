import os
import subprocess
from pathlib import Path

import pytest

from aiwrlib import owner
from aiwrlib.cli import main

OTHER = os.getuid() + 1
GID = os.getgid()


class Recorder:
    """Stands in for subprocess.run: records each argv and answers from a table."""

    def __init__(self, returncode=0, stdout=None):
        self.calls = []
        self.returncode = returncode
        self.stdout = stdout or {}

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        command = argv[argv.index("--") + 1] if "--" in argv else argv[0]
        return subprocess.CompletedProcess(argv, self.returncode,
                                           self.stdout.get(command, ""), "refused")


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(owner, "runner", rec)
    return rec


def prefix(uid, gid, home="/"):
    return ["sudo", "env", f"HOME={home}", "setpriv", f"--reuid={uid}", f"--regid={gid}",
            "--clear-groups", "--"]


def test_as_owner_switches_ids_with_setpriv():
    assert owner.as_owner(["git", "status"], os.getuid(), GID) == ["git", "status"]
    assert owner.as_owner(["git", "status"], OTHER, GID, home=Path("/r")) == \
        [*prefix(OTHER, GID, "/r"), "git", "status"]


def test_failed_preflight_writes_nothing(checkout, tmp_path, capsys, monkeypatch):
    rec = Recorder(returncode=1)
    monkeypatch.setattr(owner, "runner", rec)
    rc = main(["init", "a", "--set", f"AIWR_ROOT={tmp_path}/r", "--set", f"BACKUP_MOUNT={tmp_path}/b",
               "--set", f"WORKSPACE_UID={OTHER}", "--set", f"WORKSPACE_GID={GID}",
               "--set", "GIT_USER_NAME=Test User", "--set", "GIT_USER_EMAIL=test@example.com"],
              checkout=checkout)
    err = capsys.readouterr().err
    assert rc == 1 and f"uid {OTHER}" in err and "setpriv" in err
    assert rec.calls == [[*prefix(OTHER, GID, f"{tmp_path}/r"), "true"]]
    assert not (checkout / "stacks/a").exists() and not (tmp_path / "r").exists()


@pytest.mark.skipif(os.getuid() == 0, reason="root reads through any mode")
def test_read_helpers_go_through_owner_when_denied(tmp_path, recorder):
    locked = tmp_path / "locked"; locked.mkdir(); f = locked / "f"; f.write_text("mine")
    recorder.stdout = {"cat": "theirs", "stat": f"{OTHER} 700 regular file\n"}
    locked.chmod(0)
    try:
        assert owner.exists(f, OTHER, GID)
        assert owner.read_text(f, OTHER, GID) == "theirs"
        assert owner.stat_uid(f, OTHER, GID) == OTHER
    finally:
        locked.chmod(0o700)
    assert [c[len(prefix(OTHER, GID)):] for c in recorder.calls] == [
        ["test", "-e", str(f)],
        ["cat", str(f)],
        ["test", "-e", str(f)], ["stat", "-L", "-c", "%u %a %F", str(f)]]
    assert all(c[:len(prefix(OTHER, GID))] == prefix(OTHER, GID) for c in recorder.calls)


def test_read_helpers_are_direct_for_own_ids(tmp_path, recorder):
    f = tmp_path / "f"; f.write_text("mine")
    assert owner.exists(f, os.getuid(), GID) and not owner.exists(tmp_path / "no", os.getuid(), GID)
    assert owner.read_text(f, os.getuid(), GID) == "mine"
    assert owner.read_text(tmp_path / "no", os.getuid(), GID) is None
    assert owner.stat_uid(f, os.getuid(), GID) == os.getuid()
    assert recorder.calls == []


def test_ensure_dir_installs_each_missing_parent_as_owner(tmp_path, recorder):
    target = tmp_path / "x" / "y" / "z"
    assert owner.ensure_dir(target, OTHER, GID, 0o700)
    install = ["sudo", "install", "-d", "-o", str(OTHER), "-g", str(GID)]
    assert recorder.calls == [[*install, str(tmp_path / "x")],
                              [*install, str(tmp_path / "x" / "y")],
                              [*install, "-m", "700", str(target)]]
