from conftest import REPO


def test_readme_describes_the_new_setup():
    t = (REPO / "README.md").read_text()
    for s in ["./aiwr init", "./aiwr add-role", "./aiwr up", "stacks/", "templates/roles/",
              "host.env", "/etc/claude-code/CLAUDE.md", "smb://", "claude-home/<role>/",
              "WORKSPACE_UID", "github_token_code"]:
        assert s in t
    for gone in ["make init", "make up", "make login", "CLAUDE_HOSTNAME", ".env.example",
                 "claude-remote", "docker-compose.yml"]:
        assert gone not in t


def _snippet(tmp_path, old, new):
    import re
    t = (REPO / "README.md").read_text()
    code = re.search(r"```bash\n(OLD_HOME=.*?)```", t, re.S).group(1)
    code = re.sub(r"^OLD_HOME=.*$", f"OLD_HOME={old}", code, flags=re.M)
    code = re.sub(r"^NEW_ROOT=.*$", f"NEW_ROOT={new}", code, flags=re.M)
    # run as the current user: only the sudo/setpriv wrapper is replaced
    code = re.sub(r"^as_stack\(\).*$", 'as_stack() { "$@"; }', code, flags=re.M)
    return code


def _run(code):
    import subprocess
    return subprocess.run(["bash", "-c", code], capture_output=True, text=True)


def test_import_snippet_copies_only_the_allowlist(tmp_path):
    import shutil
    if not shutil.which("rsync"):
        print("SKIP rsync is not installed")
        return
    old, new = tmp_path / "old", tmp_path / "new"
    for d in ["projects/p", "todos", "file-history", "plugins"]:
        (old / d).mkdir(parents=True)
    (old / "projects/p/s.jsonl").write_text("x")
    (old / "history.jsonl").write_text("h")
    (old / ".credentials.json").write_text("secret")
    (old / "settings.json").write_text("{}")
    (new / "homes/chat").mkdir(parents=True)
    r = _run(_snippet(tmp_path, old, new))
    assert r.returncode == 0, r.stderr
    chat = new / "homes/chat"
    assert (chat / "projects/p/s.jsonl").read_text() == "x"
    assert (chat / "history.jsonl").exists()
    assert not (chat / ".credentials.json").exists()
    assert not (chat / "settings.json").exists()
    assert not (chat / "plugins").exists()


def test_import_snippet_refuses_when_chat_has_sessions(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "projects").mkdir(parents=True)
    (old / "history.jsonl").write_text("h")
    (new / "homes/chat/projects").mkdir(parents=True)
    (new / "homes/chat/projects/keep").write_text("k")
    r = _run(_snippet(tmp_path, old, new))
    assert "not empty" in r.stderr
    assert not (new / "homes/chat/history.jsonl").exists()


def test_import_snippet_refuses_when_home_is_unreadable(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "history.jsonl").write_text("h")
    r = _run(_snippet(tmp_path, old, tmp_path / "missing"))
    assert "cannot read" in r.stderr
    assert not (tmp_path / "missing").exists()


def test_readme_gives_correct_operational_advice():
    t = (REPO / "README.md").read_text()
    assert "docker restart aiwr-samba" in t
    assert "`jq` on the host" not in t
    assert "~/.claude/projects" not in t
    assert "Run\n`./aiwr down <stack>` before you delete" in t


def test_backup_mount_comment_does_not_claim_absence():
    t = (REPO / "compose/stack.yml").read_text()
    assert "absent from this container" not in t
