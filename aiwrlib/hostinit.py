"""`aiwr init`: the host's Samba login and settings, host.env and secrets/smb_password."""
import getpass
import os
import re
import secrets
import string
from collections.abc import Mapping

from .envfile import read_env, set_env_key
from .layout import Checkout
from .ui import AiwrError, ask, ask_secret, did, ok

USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
PASSWORD_ALPHABET = string.ascii_letters + string.digits
PASSWORD_LENGTH = 24

HEADER = (
    "# Host settings for the one Samba that serves every stack.\n"
    "# ./aiwr init maintains this file; edit it by running ./aiwr init again.\n"
)


def _check_user(user: str) -> None:
    # Names starting with aiwr- belong to the per-stack Unix users.
    if not USER_RE.match(user) or user.startswith("aiwr-"):
        raise AiwrError(
            f"SMB_USER {user!r} is not a valid login.",
            "Use up to 32 characters: a lowercase letter or underscore, then "
            "lowercase letters, digits, underscores or hyphens. It may not "
            "start with aiwr-.")


def _ensure_password(checkout: Checkout, user: str) -> None:
    path = checkout.smb_password
    if path.is_file() and path.read_text().strip():
        return
    typed = ask_secret(f"SMB password for user '{user}' (blank to generate)")
    password = typed or "".join(
        secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(password)
    os.chmod(path, 0o600)
    did(f"wrote {path.relative_to(checkout.root)}" + ("" if typed else " (generated)"))


def init_host(checkout: Checkout, answers: Mapping[str, str]) -> None:
    current = read_env(checkout.host_env)
    user = ask("SMB_USER", "The Samba login that every stack's share uses.", answers,
               default=current.get("SMB_USER", getpass.getuser()))
    _check_user(user)
    bind = ask("SMB_BIND_IP", "The address Samba listens on.", answers,
               default=current.get("SMB_BIND_IP", "0.0.0.0"))
    tz = ask("TZ", "The timezone for the containers.", answers,
             default=current.get("TZ", "UTC"))

    if not checkout.host_env.exists():
        fd = os.open(checkout.host_env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(HEADER)
    values = {"SMB_USER": user, "SMB_BIND_IP": bind, "TZ": tz}
    for key, value in values.items():
        set_env_key(checkout.host_env, key, value)
    # Not asked: --set wins, then the value already in host.env, then the default.
    # Written only when it changes, so a re-run leaves the file untouched.
    for key, default in (("SMB_PORT", "445"), ("SMB_PROJECT", "aiwr-samba")):
        value = answers[key] if key in answers else current.get(key, default)
        if current.get(key) != value:
            set_env_key(checkout.host_env, key, value)

    _ensure_password(checkout, user)
    ok(f"host settings in {checkout.host_env.name}, Samba login {user}")
