"""The checkout and the stacks inside it."""
import re
from dataclasses import dataclass
from pathlib import Path

from .envfile import read_env
from .ui import AiwrError

# 20 characters keeps aiwr-<stack> within Unix user-name limits and
# <stack>-<role> within hostname limits.
NAME_RE = r"^[a-z][a-z0-9-]{0,19}$"

# The last four would land a role's transcript mirror inside the pre-roles
# mirror on the backup target.
RESERVED_ROLES = {"backup", "claude-base", "samba", "projects", "todos",
                  "file-history", "plugins"}

# A stack's name is its Samba share name, and these are Samba's own sections.
RESERVED_STACKS = {"global", "homes", "printers"}


def validate_name(kind: str, name: str) -> None:
    if not re.fullmatch(NAME_RE, name) or (kind == "stack" and name in RESERVED_STACKS):
        raise AiwrError(
            f"{name!r} is not a valid {kind} name.",
            "Use 1 to 20 characters: a lowercase letter, then lowercase letters, "
            "digits or hyphens.")


@dataclass
class Checkout:
    root: Path

    @property
    def stacks_dir(self) -> Path:
        return self.root / "stacks"

    @property
    def templates_dir(self) -> Path:
        return self.root / "templates"

    @property
    def host_env(self) -> Path:
        return self.root / "host.env"

    @property
    def smb_password(self) -> Path:
        return self.root / "secrets" / "smb_password"

    @property
    def generated_dir(self) -> Path:
        return self.root / ".aiwr"


@dataclass
class Stack:
    name: str
    dir: Path
    env: dict[str, str]

    def _path(self, key: str) -> Path:
        value = self.env.get(key, "")
        if not value or not value.startswith("/"):
            raise AiwrError(
                f"{key} in {self.dir / 'stack.env'} must be an absolute path, "
                f"not {value!r}.",
                f"Run ./aiwr init {self.name}.")
        return Path(value)

    def _id(self, key: str) -> int:
        value = self.env.get(key, "")
        if not value.isascii() or not value.isdigit():
            raise AiwrError(
                f"{key} in {self.dir / 'stack.env'} must be a non-negative "
                f"integer, not {value!r}.",
                f"Run ./aiwr init {self.name}.")
        return int(value)

    @property
    def root(self) -> Path:
        return self._path("AIWR_ROOT")

    @property
    def workspace(self) -> Path:
        return self._path("WORKSPACE_PATH")

    @property
    def src(self) -> Path:
        return self._path("SRC_MOUNT")

    @property
    def backup(self) -> Path:
        return self._path("BACKUP_MOUNT")

    @property
    def uid(self) -> int:
        return self._id("WORKSPACE_UID")

    @property
    def gid(self) -> int:
        return self._id("WORKSPACE_GID")

    @property
    def homes_dir(self) -> Path:
        return self.root / "homes"

    @property
    def secrets_dir(self) -> Path:
        return self.dir / "secrets"

    @property
    def roles(self) -> list[str]:
        base = self.dir / "roles"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "compose.yml").is_file())


def load_stack(checkout: Checkout, name: str) -> Stack:
    validate_name("stack", name)
    d = checkout.stacks_dir / name
    if not (d / "stack.env").is_file():
        raise AiwrError(f"There is no stack named {name}.", f"Run ./aiwr init {name}.")
    return Stack(name, d, read_env(d / "stack.env"))


def list_stacks(checkout: Checkout) -> list[Stack]:
    base = checkout.stacks_dir
    if not base.is_dir():
        return []
    return [load_stack(checkout, p.name) for p in sorted(base.iterdir())
            if (p / "stack.env").is_file()]


def check_src_mount(checkout: Checkout, src: Path) -> None:
    if checkout.root.resolve().is_relative_to(Path(src).resolve()):
        raise AiwrError(
            f"SRC_MOUNT={src} contains this checkout ({checkout.root}). "
            "The code role mounts /src writable, so it could rewrite aiwr, "
            "other stacks and their secrets. Move the checkout outside "
            "SRC_MOUNT, or point SRC_MOUNT elsewhere.")


def check_mounts(checkout: Checkout, root: Path, workspace: Path, src: Path) -> None:
    """Refuse mounts that would expose the checkout or a role's login.

    The workspace is committed by the backup and shared over SMB, and every
    role can read it. SRC_MOUNT is writable in code. Neither may contain
    the checkout (its secrets) or AIWR_ROOT/homes (the roles' logins).
    """
    check_src_mount(checkout, src)
    homes = (Path(root) / "homes").resolve()
    co = checkout.root.resolve()
    for key, path in (("WORKSPACE_PATH", workspace), ("SRC_MOUNT", src)):
        p = Path(path).resolve()
        if key == "WORKSPACE_PATH" and co.is_relative_to(p):
            raise AiwrError(
                f"{key}={path} contains this checkout ({checkout.root}). "
                "Every role can read the workspace, so it would reach the "
                "checkout's secrets.",
                "Move the checkout outside the workspace, or point WORKSPACE_PATH elsewhere.")
        if homes.is_relative_to(p):
            raise AiwrError(
                f"{key}={path} contains {homes}, where the roles' logins live. "
                "Backups and shares of it would include .credentials.json.",
                f"Point {key} somewhere that does not contain AIWR_ROOT.")
