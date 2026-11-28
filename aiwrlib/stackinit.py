"""`aiwr init <stack>`: a stack's settings, directories, workspace repo and backup target.

Every check runs before anything is written, so a refused init leaves the
host as it was. Running it again is how you ask whether a stack is set up
correctly: it asks only for what is missing and changes only what is wrong.
"""
import grp
import os
import pwd
import subprocess
from collections.abc import Mapping
from pathlib import Path

from .envfile import read_env, set_env_key
from .layout import Checkout, Stack, check_mounts, list_stacks, load_stack, validate_name
from .owner import (check_can_act_as, check_owner, ensure_dir, exists, is_dir, list_dir,
                    owner_write, read_text, run_as)
from .roles import add_role, ensure_role_runtime
from .ui import AiwrError, ask, did, note, ok

FIRST_ID = 10000

GITIGNORE_LINES = [".DS_Store", "._*", ".Spotlight-V100", ".Trashes", "/WARNINGS.md"]

PROMPTS = {
    "AIWR_ROOT": "AIWR_ROOT is the one directory this stack owns. It will hold "
                 "Claude's homes and, by default, the workspace and the source folder.",
    "WORKSPACE_PATH": "WORKSPACE_PATH is the workspace, a git repository mounted at "
                      "/workspace and shared over SMB. An existing one must already be "
                      "a git repository owned by WORKSPACE_UID.",
    "BACKUP_MOUNT": "BACKUP_MOUNT is where the backup goes: a directory on storage you "
                    "have already mounted. A NAS share, a second disk, a USB enclosure. "
                    "Mount it first, because an unmounted path is an empty directory and "
                    "the backup would fill this machine's disk instead.",
    "SRC_MOUNT": "SRC_MOUNT holds your source repositories, mounted at /src in the code "
                 "role. Nothing backs it up.",
    "WORKSPACE_UID": "WORKSPACE_UID owns this stack's files on the host, and the "
                     "containers run as it. The suggestion is an id no user, group or "
                     "other stack uses.",
    "WORKSPACE_GID": "WORKSPACE_GID is the group that owns this stack's files on the host.",
}

# Whoever finds this in five years, on a disk in a drawer, will have no idea
# what it is. Two bare repositories and a directory of JSONL is not
# self-explanatory.
BACKUP_README = """\
# Backup of an ai-workspace

Written by ai-workspace-remote, which runs Claude Code against a workspace of
markdown notes and keeps a copy here.

https://github.com/sebmartin/ai-workspace-remote

## What is here

- `workspace.git`        a bare git repository holding the workspace.
- `claude-home/<role>/`  each role's Claude Code session transcripts, as
                         JSONL. No credentials.
- `.aiwr-backup`         a marker. The jobs refuse to write if it is missing,
                         which is how they tell "the storage is mounted" from
                         "this is an empty directory where the storage should
                         have been".

## Getting the files back

`workspace.git` has two branches. `main` is what was committed by hand.
`backup` is `main` plus one commit holding whatever had not been committed
yet, so it is the newer of the two.

    git clone this-directory/workspace.git restored
    cd restored
    git checkout origin/backup -- .
    git reset

That checks out `main`, lays the newer files over it, and leaves them as
uncommitted changes, which is the state the workspace was in.

Nothing needs to be installed on whatever machine holds this. It only ever
receives files.
"""

SRC_README = """\
# /src

Source repositories, for coding work. Clone them here, one directory each.

This is not the workspace. `/workspace` holds the markdown threads this
machine exists to keep, and it is snapshotted hourly and shared over SMB.
`/src` is neither of those things, and **nothing backs it up**: a repository
here exists only on this machine until its commits are pushed. So push.

Replace this file with whatever is actually useful. Nothing overwrites it.
"""


def _id_in_use(n: int) -> bool:
    try:
        pwd.getpwuid(n)
        return True
    except KeyError:
        pass
    try:
        grp.getgrgid(n)
        return True
    except KeyError:
        return False


def suggest_ids(checkout: Checkout) -> tuple[int, int]:
    """The lowest id from 10000 up that no user, group or stack uses, as (uid, gid)."""
    used = {p.pw_uid for p in pwd.getpwall()} | {g.gr_gid for g in grp.getgrall()}
    for stack in list_stacks(checkout):
        for key in ("WORKSPACE_UID", "WORKSPACE_GID"):
            value = stack.env.get(key, "")
            if value.isascii() and value.isdigit():
                used.add(int(value))
    n = FIRST_ID
    while n in used or _id_in_use(n):
        n += 1
    return n, n


def _git_config(key: str) -> str:
    try:
        r = subprocess.run(["git", "config", "--get", key], capture_output=True, text=True)
    except FileNotFoundError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _collect(checkout: Checkout, current: Mapping[str, str],
             answers: Mapping[str, str]) -> dict[str, str]:
    """Every value the stack needs, from --set, then stack.env, then a question."""
    # A value already in stack.env counts as answered, so it is not asked
    # again, but it is still checked.
    known = {k: v for k, v in current.items() if v}
    known.update(answers)
    values: dict[str, str] = {}
    root = values["AIWR_ROOT"] = ask("AIWR_ROOT", PROMPTS["AIWR_ROOT"], known, kind="path")
    values["WORKSPACE_PATH"] = ask("WORKSPACE_PATH", PROMPTS["WORKSPACE_PATH"], known,
                                   default=str(Path(root) / "workspace"), kind="path")
    values["BACKUP_MOUNT"] = ask("BACKUP_MOUNT", PROMPTS["BACKUP_MOUNT"], known, kind="path")
    values["SRC_MOUNT"] = ask("SRC_MOUNT", PROMPTS["SRC_MOUNT"], known,
                              default=str(Path(root) / "src"), kind="path")
    suggested = None
    for key in ("WORKSPACE_UID", "WORKSPACE_GID"):
        default = None
        if key not in known:
            suggested = suggested or suggest_ids(checkout)
            default = str(suggested[0])
        values[key] = ask(key, PROMPTS[key], known, default=default, kind="id")

    # Whoever runs this is who the agent commits as, unless stack.env says
    # otherwise.
    for key, git_key in (("GIT_USER_NAME", "user.name"), ("GIT_USER_EMAIL", "user.email")):
        value = known.get(key) or _git_config(git_key)
        if value:
            values[key] = value
        else:
            note(f"{key} is unset and this host has no git {git_key}.",
                 "Set it in stack.env, or a commit under /src will fail.")
    # Any other key in the template, such as BACKUP_COMMIT_CRON, is not asked
    # for, but --set may still change it.
    for key in current:
        if key not in values and key in answers:
            values[key] = answers[key]
    return values


def _check(checkout: Checkout, values: Mapping[str, str]) -> None:
    """Every refusal, before anything is written."""
    check_mounts(checkout, Path(values["AIWR_ROOT"]), Path(values["WORKSPACE_PATH"]),
                 Path(values["SRC_MOUNT"]))
    uid, gid = int(values["WORKSPACE_UID"]), int(values["WORKSPACE_GID"])
    for key in ("AIWR_ROOT", "WORKSPACE_PATH", "SRC_MOUNT"):
        path = Path(values[key])
        if exists(path, uid, gid):
            check_owner(path, uid, gid)
    ws = Path(values["WORKSPACE_PATH"])
    if is_dir(ws, uid, gid) and not exists(ws / ".git", uid, gid) and list_dir(ws, uid, gid):
        raise AiwrError(
            f"{ws} has files in it but is not a git repository.",
            "Either run 'git init' there yourself, or move those files aside and "
            "copy in a workspace that is already a repo.")
    # Every step below acts as the stack's uid. Finding out here that it
    # cannot means no stack.env or root is left behind for a uid that does
    # not work.
    check_can_act_as(uid, gid, home=values["AIWR_ROOT"])


def _write_stack_env(checkout: Checkout, name: str, values: Mapping[str, str]) -> None:
    path = checkout.stacks_dir / name / "stack.env"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        template = (checkout.templates_dir / "stack" / "stack.env").read_text()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(template)
        did(f"created {path.relative_to(checkout.root)} from templates/stack/stack.env")
    for key, value in values.items():
        if set_env_key(path, key, value):
            did(f"{key}={value}")


def _prepare_workspace(stack: Stack) -> None:
    ws, uid, gid, home = stack.workspace, stack.uid, stack.gid, stack.root
    if ensure_dir(ws, uid, gid, None):
        did(f"created {ws}")
    if not exists(ws / ".git", uid, gid):
        run_as(["git", "init", "-q", "-b", "main", ws], uid, gid, home=home)
        did(f"git init {ws}")

    # WARNINGS.md is a live status file the backup jobs write. Ignoring it
    # keeps it out of the snapshot, which matters because it carries a
    # timestamp: in the tree it would change the commit every hour and defeat
    # the no-op idle tick.
    gi = ws / ".gitignore"
    text = read_text(gi, uid, gid) or ""
    present = set(text.splitlines())
    missing = [line for line in GITIGNORE_LINES if line not in present]
    if missing:
        prefix = "\n" if text and not text.endswith("\n") else ""
        owner_write(gi, prefix + "".join(f"{line}\n" for line in missing), uid, gid, append=True)
        did(f"added {', '.join(missing)} to {gi}")

    # A repository with no commits has no HEAD, and the backup snapshots onto
    # HEAD, so it would fail every hour on a new workspace and report a
    # problem that is not one. Give it something to start from. Only
    # read-only git commands run otherwise, so an existing workspace's index
    # is never rewritten.
    head = run_as(["git", "-C", ws, "rev-parse", "--verify", "-q", "HEAD"], uid, gid,
                  check=False, home=home)
    if head.returncode != 0:
        run_as(["git", "-C", ws, "add", ".gitignore"], uid, gid, home=home)
        run_as(["git", "-C", ws, "-c", "user.name=ai-workspace-remote",
                "-c", "user.email=init@localhost", "-c", "commit.gpgsign=false",
                "commit", "-q", "-m", "Initial commit"], uid, gid, home=home)
        did(f"made the first commit in {ws}")
    ok(f"workspace {ws}")


def _prepare_backup(stack: Stack) -> None:
    # No ownership check: a cifs mount is often owned by another uid. Creating
    # the repo as the stack's uid is the check that it can write here.
    target, uid, gid = stack.backup, stack.uid, stack.gid
    if not is_dir(target, uid, gid):
        if run_as(["mkdir", "-p", target], uid, gid, check=False).returncode != 0:
            raise AiwrError(f"Cannot create {target}.",
                            f"Mount the storage there first, or check it is writable "
                            f"by uid {uid}.")
        did(f"created {target}")
    repo = target / "workspace.git"
    if not exists(repo, uid, gid):
        r = run_as(["git", "init", "--bare", "-q", "-b", "main", repo], uid, gid,
                   check=False, home=stack.root)
        if r.returncode != 0:
            raise AiwrError(
                f"Cannot write to {target}.",
                f"It exists but is not writable by uid {uid}. On a cifs mount, add "
                f"uid={uid},gid={gid},file_mode=0600,dir_mode=0700 to its mount options.")
        did(f"created {repo}")
    if owner_write(target / "README.md", BACKUP_README, uid, gid):
        did(f"wrote {target / 'README.md'}")
    # Last, so it is only ever there once everything above worked. The jobs
    # treat its absence as "the storage is not mounted" and refuse to write.
    marker = target / ".aiwr-backup"
    if not exists(marker, uid, gid):
        owner_write(marker, "", uid, gid)
        did(f"marked {target} as backup storage")
    ok(f"backup storage {target}")


def _prepare_src(stack: Stack) -> None:
    src = stack.src
    if ensure_dir(src, stack.uid, stack.gid, None):
        did(f"created {src}")
    # Never overwritten: an existing one knows more about how the directory
    # is used than this does.
    readme = src / "CLAUDE.md"
    if not exists(readme, stack.uid, stack.gid):
        owner_write(readme, SRC_README, stack.uid, stack.gid)
        did(f"wrote a starter CLAUDE.md in {src}")
    ok(f"source folder {src}, mounted at /src")
    note("/src is not backed up. Push your work, or it only exists on this machine.")


def init_stack(checkout: Checkout, name: str, answers: Mapping[str, str]) -> Stack:
    validate_name("stack", name)
    env_path = checkout.stacks_dir / name / "stack.env"
    template = checkout.templates_dir / "stack" / "stack.env"
    current = read_env(env_path if env_path.is_file() else template)

    print(f"Checking stack {name}")
    values = _collect(checkout, current, answers)
    _check(checkout, values)

    _write_stack_env(checkout, name, values)
    stack = load_stack(checkout, name)

    print(f"\nSetting up {stack.root}")
    for path in (stack.root, stack.homes_dir):
        if ensure_dir(path, stack.uid, stack.gid, 0o700):
            did(f"{path}, mode 0700")
    ok(f"{stack.root}, owned by uid {stack.uid}, mode 0700")
    _prepare_workspace(stack)
    _prepare_backup(stack)
    _prepare_src(stack)

    print("\nSetting up roles")
    added = []
    if not (stack.dir / "roles").exists():
        for role in ("chat", "code"):
            add_role(checkout, stack, role)
            added.append(role)
    for role in stack.roles:
        if role not in added:
            ensure_role_runtime(stack, role)

    print(f"\nReady. Review {env_path.relative_to(checkout.root)} if you want to change "
          "anything. Sign each role in once, then start the stack:")
    for role in stack.roles:
        print(f"  ./aiwr login {name} {role}")
    print(f"  ./aiwr up {name}")
    return stack
