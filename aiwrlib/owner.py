"""Run commands, read and write files as a stack's uid, directly or through sudo.

A stack's files are owned by its WORKSPACE_UID, which need not be the user
running aiwr. Anything created on the host for a stack is therefore created
as that uid, so nothing ever needs a chown afterwards.

Acting as another uid goes through `sudo setpriv`: root switches to the bare
numeric ids, which need no passwd or group entry, so a stack's uid can be
one the host has no account for. Reads try the caller's own access first and
go through the same route only when that is denied, as it is under a 0700
root owned by the stack.
"""
import os
import shlex
import stat
import subprocess
from pathlib import Path

from .ui import AiwrError

# Every command goes through this, so a test can record or refuse them.
runner = subprocess.run


def _is_current(uid: int, gid: int) -> bool:
    return uid == os.getuid() and gid == os.getgid()


def as_owner(argv: list[str], uid: int, gid: int, *, home: Path | str = "/") -> list[str]:
    """argv as uid:gid. HOME is set because sudo leaves root's, which git
    cannot read as another uid; git callers pass the stack root."""
    if _is_current(uid, gid):
        return argv
    return ["sudo", "env", f"HOME={home}", "setpriv", f"--reuid={uid}", f"--regid={gid}",
            "--clear-groups", "--", *argv]


def _run(argv: list[str], *, input: str | None = None,
         check: bool = True) -> subprocess.CompletedProcess:
    try:
        r = runner(argv, input=input, capture_output=True, text=True)
    except FileNotFoundError:
        if check:
            raise AiwrError(f"{argv[0]} is not installed, so {shlex.join(argv)} cannot run.")
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]}: not found")
    if check and r.returncode != 0:
        raise AiwrError(f"{shlex.join(argv)} failed.", r.stderr.strip() or None)
    return r


def run_as(argv: list, uid: int, gid: int, *, input: str | None = None,
           check: bool = True, home: Path | str = "/") -> subprocess.CompletedProcess:
    """Run argv as uid:gid, capturing its output. Raises on failure when check."""
    return _run(as_owner([str(a) for a in argv], uid, gid, home=home), input=input, check=check)


def check_can_act_as(uid: int, gid: int, home: Path | str = "/") -> None:
    """Refuse, before anything is written, a uid this host will not let aiwr act as."""
    if _is_current(uid, gid):
        return
    # sudo asks for a password on the terminal, not on stdin, so capturing
    # the output still lets it prompt.
    r = run_as(["true"], uid, gid, home=home, check=False)
    if r.returncode != 0:
        raise AiwrError(
            f"aiwr cannot act as uid {uid}: {r.stderr.strip() or 'sudo refused'}",
            f"It needs sudo and setpriv to create this stack's files as WORKSPACE_UID={uid}. "
            f"Or use your own ids: WORKSPACE_UID={os.getuid()} and "
            f"WORKSPACE_GID={os.getgid()}.")


def exists(path: Path, uid: int, gid: int) -> bool:
    try:
        os.stat(path)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except PermissionError:
        if _is_current(uid, gid):
            raise
    return run_as(["test", "-e", path], uid, gid, check=False).returncode == 0


def _info(path: Path, uid: int, gid: int) -> tuple[int, int, bool] | None:
    """Owner, permission bits and whether path is a directory; None if it is missing."""
    try:
        st = os.stat(path)
        return st.st_uid, stat.S_IMODE(st.st_mode), stat.S_ISDIR(st.st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except PermissionError:
        if _is_current(uid, gid):
            raise
    if not exists(path, uid, gid):
        return None
    owner, mode, kind = run_as(["stat", "-L", "-c", "%u %a %F", path], uid, gid).stdout.split(" ", 2)
    return int(owner), int(mode, 8), kind.strip() == "directory"


def is_dir(path: Path, uid: int, gid: int) -> bool:
    info = _info(path, uid, gid)
    return info is not None and info[2]


def stat_uid(path: Path, uid: int, gid: int) -> int:
    info = _info(path, uid, gid)
    if info is None:
        raise FileNotFoundError(path)
    return info[0]


def read_text(path: Path, uid: int, gid: int) -> str | None:
    """The file's text, or None if it is missing."""
    try:
        return Path(path).read_text()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except PermissionError:
        if _is_current(uid, gid):
            raise
    r = run_as(["cat", path], uid, gid, check=False)
    if r.returncode == 0:
        return r.stdout
    if not exists(path, uid, gid):
        return None
    raise AiwrError(f"Cannot read {path} as uid {uid}.", r.stderr.strip() or None)


def list_dir(path: Path, uid: int, gid: int) -> list[str]:
    try:
        return os.listdir(path)
    except PermissionError:
        if _is_current(uid, gid):
            raise
    return run_as(["ls", "-A", path], uid, gid).stdout.splitlines()


def check_owner(path: Path, uid: int, gid: int) -> None:
    _refuse_other_owner(path, uid, stat_uid(path, uid, gid))


def _refuse_other_owner(path: Path, uid: int, owner: int) -> None:
    if owner != uid:
        raise AiwrError(
            f"{path} is owned by uid {owner}, not WORKSPACE_UID={uid}.",
            "aiwr does not chown existing directories. Fix the owner, or the "
            "uid in stack.env.")


def _install_dirs(path: Path, uid: int, gid: int, mode: int | None) -> None:
    # install -d gives the owner and mode to the last component only, and
    # any parent it creates on the way is root's. So each missing component
    # is installed in turn, from the top.
    missing = []
    p = path
    while not exists(p, uid, gid):
        missing.append(p)
        p = p.parent
    for p in reversed(missing):
        argv = ["sudo", "install", "-d", "-o", str(uid), "-g", str(gid)]
        if p == path and mode is not None:
            argv += ["-m", f"{mode:o}"]
        _run([*argv, str(p)])


def ensure_dir(path: Path, uid: int, gid: int, mode: int | None) -> bool:
    """Create path as uid:gid, or check an existing one. True if created or chmodded.

    An existing directory is never chowned: one owned by another uid is refused.
    """
    path = Path(path)
    info = _info(path, uid, gid)
    if info is not None:
        owner, current_mode, directory = info
        if not directory:
            raise AiwrError(f"{path} exists and is not a directory.")
        _refuse_other_owner(path, uid, owner)
        if mode is None or current_mode == mode:
            return False
        run_as(["chmod", f"{mode:o}", path], uid, gid)
        return True
    if _is_current(uid, gid):
        try:
            os.makedirs(path)
            if mode is not None:
                os.chmod(path, mode)
            return True
        except PermissionError:
            pass
    _install_dirs(path, uid, gid, mode)
    return True


def owner_write(path: Path, data: str, uid: int, gid: int, *, append: bool = False) -> bool:
    """Write, or append, data as uid:gid. Writes only when the content would change."""
    path = Path(path)
    if append:
        if not data:
            return False
    elif read_text(path, uid, gid) == data:
        return False
    if _is_current(uid, gid):
        with open(path, "a" if append else "w") as f:
            f.write(data)
    else:
        run_as(["tee", *(["-a"] if append else []), path], uid, gid, input=data)
    return True
