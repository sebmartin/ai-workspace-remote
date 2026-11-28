import json
import os
import subprocess

import pytest

from aiwrlib.cli import main
from aiwrlib.envfile import read_env
from aiwrlib.layout import Checkout, list_stacks, load_stack
from aiwrlib.stackinit import suggest_ids
from conftest import make_stack, snapshot


def run(argv):
    return subprocess.run(argv, capture_output=True, text=True)


def test_init_generates_stack_from_templates(checkout, tmp_path):
    a = make_stack(checkout, "a", tmp_path); sd = checkout / "stacks" / "a"
    env = read_env(sd / "stack.env")
    assert env["AIWR_ROOT"] == str(tmp_path / "a" / "root")
    assert env["WORKSPACE_PATH"] == str(tmp_path / "a" / "root" / "workspace")
    assert env["SRC_MOUNT"] == str(tmp_path / "a" / "root" / "src")
    assert env["BACKUP_COMMIT_CRON"] == "7 * * * *"
    assert env["WORKSPACE_UID"] == str(os.getuid())
    assert a.roles == ["chat", "code"]
    assert (sd / "roles/code/Dockerfile").is_file()
    for f in (sd / "roles").rglob("*"):
        assert f.is_dir() or "__ROLE__" not in f.read_text()
    assert "github_token_code" in (sd / "roles/code/compose.yml").read_text()
    assert json.loads((sd / "roles/chat/settings.json").read_text()) == {}
    for role in ["chat", "code"]:
        h = a.root / "homes" / role
        assert h.is_dir() and oct(h.stat().st_mode & 0o777) == "0o700"
    tok = sd / "secrets/github_token_code"
    assert tok.read_text() == "" and oct(tok.stat().st_mode & 0o777) == "0o600"
    assert not (sd / "secrets/github_token_chat").exists()
    assert oct(a.root.stat().st_mode & 0o777) == "0o700"
    assert run(["git", "-C", a.workspace, "rev-parse", "HEAD"]).returncode == 0
    assert "/WARNINGS.md" in (a.workspace / ".gitignore").read_text().splitlines()
    assert (a.backup / "workspace.git" / "HEAD").is_file()
    assert (a.backup / ".aiwr-backup").is_file() and (a.backup / "README.md").is_file()


def test_two_stacks_are_independent(checkout, tmp_path):
    a = make_stack(checkout, "a", tmp_path); b = make_stack(checkout, "b", tmp_path)
    assert a.root != b.root and list_stacks(Checkout(checkout))[1].name == "b"


def test_init_again_changes_nothing(checkout, tmp_path):
    a = make_stack(checkout, "a", tmp_path)
    before = snapshot(checkout / "stacks", a.root, a.backup)
    assert main(["init", "a"], checkout=checkout) == 0
    assert snapshot(checkout / "stacks", a.root, a.backup) == before


def test_add_role_from_code(checkout, tmp_path):
    a = make_stack(checkout, "a", tmp_path)
    assert main(["add-role", "a", "review", "--from", "code"], checkout=checkout) == 0
    c = (checkout / "stacks/a/roles/review/compose.yml").read_text()
    assert "${STACK_NAME}-review" in c and "github_token_review" in c and "__ROLE__" not in c
    assert (a.root / "homes/review").is_dir()
    assert (checkout / "stacks/a/secrets/github_token_review").is_file()
    assert load_stack(Checkout(checkout), "a").roles == ["chat", "code", "review"]


def test_add_role_skips_finder_files_and_binary_files(checkout, tmp_path):
    make_stack(checkout, "a", tmp_path)
    template = checkout / "templates/roles/code"
    (template / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1\xff\xfe")
    (template / "._compose.yml").write_bytes(b"\x00\x05\x16\x07\xff")
    (template / "icon.bin").write_bytes(b"\xff\xfe__ROLE__\x80")
    assert main(["add-role", "a", "review", "--from", "code"], checkout=checkout) == 0
    dest = checkout / "stacks/a/roles/review"
    assert not (dest / ".DS_Store").exists() and not (dest / "._compose.yml").exists()
    assert (dest / "icon.bin").read_bytes() == b"\xff\xfe__ROLE__\x80"
    assert "__ROLE__" not in (dest / "compose.yml").read_text()


@pytest.mark.parametrize("args", [["add-role", "a", "chat"], ["add-role", "a", "backup", "--from", "chat"],
                                  ["add-role", "a", "projects", "--from", "chat"], ["add-role", "a", "x", "--from", "nope"]])
def test_add_role_refusals(checkout, tmp_path, args):
    make_stack(checkout, "a", tmp_path)
    assert main(args, checkout=checkout) == 1


def test_init_refuses_src_mount_containing_checkout(checkout, tmp_path, capsys):
    rc = main(["init", "a", "--set", f"AIWR_ROOT={tmp_path}/r", "--set", f"BACKUP_MOUNT={tmp_path}/b",
               "--set", f"SRC_MOUNT={checkout.parent}", "--set", f"WORKSPACE_UID={os.getuid()}",
               "--set", f"WORKSPACE_GID={os.getgid()}"], checkout=checkout)
    assert rc == 1 and "contains this checkout" in capsys.readouterr().err
    assert not (checkout / "stacks/a").exists() and not (tmp_path / "r").exists()


def test_init_refuses_workspace_owned_by_other_uid(checkout, tmp_path, capsys):
    ws = tmp_path / "ws"; ws.mkdir(); (ws / "note.md").write_text("x")
    other = os.getuid() + 1
    rc = main(["init", "a", "--set", f"AIWR_ROOT={tmp_path}/r", "--set", f"WORKSPACE_PATH={ws}",
               "--set", f"BACKUP_MOUNT={tmp_path}/b", "--set", f"WORKSPACE_UID={other}",
               "--set", f"WORKSPACE_GID={os.getgid()}"], checkout=checkout)
    assert rc == 1 and "owned by" in capsys.readouterr().err
    assert ws.stat().st_uid == os.getuid() and not (ws / ".git").exists()


def test_init_refuses_non_git_workspace_with_files(checkout, tmp_path, capsys):
    ws = tmp_path / "ws"; ws.mkdir(); (ws / "note.md").write_text("x")
    before = snapshot(ws)
    rc = main(["init", "a", "--set", f"AIWR_ROOT={tmp_path}/r", "--set", f"WORKSPACE_PATH={ws}",
               "--set", f"BACKUP_MOUNT={tmp_path}/b", "--set", f"WORKSPACE_UID={os.getuid()}",
               "--set", f"WORKSPACE_GID={os.getgid()}"], checkout=checkout)
    assert rc == 1 and "not a git repository" in capsys.readouterr().err
    assert sorted(p.name for p in ws.iterdir()) == ["note.md"] and snapshot(ws) == before
    assert not (checkout / "stacks/a").exists() and not (tmp_path / "r").exists()


def test_suggest_ids_skips_used_ids(checkout):
    # written by hand, not through init, so no directory is created as uid 10000
    sd = checkout / "stacks/a"; sd.mkdir(parents=True)
    (sd / "stack.env").write_text("WORKSPACE_UID=10000\nWORKSPACE_GID=10000\n")
    uid, gid = suggest_ids(Checkout(checkout))
    assert uid == gid and uid > 10000


def test_init_refuses_workspace_containing_homes(checkout, tmp_path, capsys):
    from aiwrlib.cli import main
    argv = ["init", "x", "--set", f"AIWR_ROOT={tmp_path / 'x' / 'root'}",
            "--set", f"WORKSPACE_PATH={tmp_path / 'x'}",
            "--set", f"BACKUP_MOUNT={tmp_path / 'bk'}",
            "--set", f"WORKSPACE_UID={os.getuid()}", "--set", f"WORKSPACE_GID={os.getgid()}"]
    assert main(argv, checkout=checkout) == 1
    assert "logins" in capsys.readouterr().err
    assert not (checkout / "stacks" / "x").exists()
