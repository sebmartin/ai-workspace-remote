"""Run commands and write files as a stack's uid, directly or through sudo.

A stack's files are owned by its WORKSPACE_UID, which need not be the user
running aiwr. Anything created on the host for a stack is therefore created
as that uid, so nothing ever needs a chown afterwards.
"""
import os
import shlex
import subprocess
from pathlib import Path

from .ui import AiwrError


def _is_current(uid: int, gid: int) -> bool:
    return uid == os.getuid() and gid == os.getgid()


def as_owner(argv: list[str], uid: int, gid: int) -> list[str]:
    if _is_current(uid, gid):
        return argv
    return ["sudo", "-u", f"#{uid}", "-g", f"#{gid}", "--", *argv]


def _run(argv: list[str], *, input: str | None = None) -> subprocess.CompletedProcess:
    r = subprocess.run(argv, input=input, capture_output=True, text=True)
    if r.returncode != 0:
        raise AiwrError(f"{shlex.join(argv)} failed.", r.stderr.strip() or None)
    return r


def run_as(argv: list, uid: int, gid: int, *, input: str | None = None,
           check: bool = True) -> subprocess.CompletedProcess:
    """Run argv as uid:gid, capturing its output. Raises on failure when check."""
    full = as_owner([str(a) for a in argv], uid, gid)
    if check:
        return _run(full, input=input)
    return subprocess.run(full, input=input, capture_output=True, text=True)


def check_owner(path: Path, uid: int) -> None:
    owner = os.stat(path).st_uid
    if owner != uid:
        raise AiwrError(
            f"{path} is owned by uid {owner}, not WORKSPACE_UID={uid}.",
            "aiwr does not chown existing directories. Fix the owner, or the "
            "uid in stack.env.")


def ensure_dir(path: Path, uid: int, gid: int, mode: int | None) -> bool:
    """Create path as uid:gid, or check an existing one. True if created or chmodded.

    An existing directory is never chowned: one owned by another uid is refused.
    """
    path = Path(path)
    if path.exists():
        if not path.is_dir():
            raise AiwrError(f"{path} exists and is not a directory.")
        check_owner(path, uid)
        if mode is None or (path.stat().st_mode & 0o7777) == mode:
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
    install = ["sudo", "install", "-d", "-o", str(uid), "-g", str(gid)]
    if mode is not None:
        install += ["-m", f"{mode:o}"]
    _run([*install, str(path)])
    return True


def owner_write(path: Path, data: str, uid: int, gid: int, *, append: bool = False) -> bool:
    """Write, or append, data as uid:gid. Writes only when the content would change."""
    path = Path(path)
    if append:
        if not data:
            return False
    else:
        try:
            if path.read_text() == data:
                return False
        except FileNotFoundError:
            pass
    if _is_current(uid, gid):
        with open(path, "a" if append else "w") as f:
            f.write(data)
    else:
        run_as(["tee", *(["-a"] if append else []), path], uid, gid, input=data)
    return True
