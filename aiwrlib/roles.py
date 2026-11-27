"""`aiwr add-role`: copy a role template into a stack, and prepare each role's home and secrets."""
import os
import re
import shutil
import sys
from pathlib import Path

from .layout import RESERVED_ROLES, Checkout, Stack, validate_name
from .owner import ensure_dir
from .ui import AiwrError, ask_secret, did, note, ok

# A template names its own role through this, so copying `code` as `review`
# gives a working role with no hand edits.
PLACEHOLDER = "__ROLE__"

_SECRET_RE = re.compile(r"\$\{AIWR_STACK_DIR\}/secrets/([A-Za-z0-9_.-]+)")


def role_secret_names(role_dir: Path) -> list[str]:
    """The secret files a role's compose.yml reads from the stack's secrets/."""
    text = (Path(role_dir) / "compose.yml").read_text()
    return list(dict.fromkeys(_SECRET_RE.findall(text)))


def _print_token_help(stack: Stack, role: str, path: Path) -> None:
    print(f"\nA GitHub token lets {stack.name}-{role} clone, push and open pull requests")
    print(f"from /src. Leave it blank to skip, and add it later by writing\n{path} yourself.\n")
    # The permissions and a name are prefilled from the query string, so the
    # only thing left to pick is which repositories it covers.
    print("Generate one here, then pick the repositories it covers:")
    print("  https://github.com/settings/personal-access-tokens/new"
          f"?name=ai-workspace-remote-{stack.name}-{role}"
          "&contents=write&pull_requests=write\n")
    print("Those permissions also allow merging. Protect any branch you do not")
    print("want merged without a review.")


def _write_secret(path: Path, value: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)
    os.chmod(path, 0o600)


def ensure_role_runtime(stack: Stack, role: str) -> None:
    """Create the role's home, owned by the stack, and any secret file it is missing."""
    home = stack.homes_dir / role
    if ensure_dir(home, stack.uid, stack.gid, 0o700):
        did(f"created {home}")
    # The checkout user's, not the stack's: compose reads the files on the host.
    ensure_dir(stack.secrets_dir, os.getuid(), os.getgid(), 0o700)
    for name in role_secret_names(stack.dir / "roles" / role):
        path = stack.secrets_dir / name
        github = name.startswith("github_token_")
        if not path.exists():
            if github and sys.stdin.isatty():
                _print_token_help(stack, role, path)
            value = ask_secret(f"{name} (blank to skip)").strip()
            # Created either way: compose mounts it, so a missing file stops the role.
            _write_secret(path, value)
            did(f"wrote {path}" + ("" if value else ", empty"))
        if path.stat().st_size:
            ok(f"{name} is set")
        elif github:
            note(f"no GitHub token for {role}, so gh and git push will not be authenticated.",
                 f"Write {path} and run ./aiwr up {stack.name} {role} to add one.")
        else:
            note(f"{path} is empty.")


def add_role(checkout: Checkout, stack: Stack, role: str, template: str | None = None) -> Path:
    validate_name("role", role)
    if role in RESERVED_ROLES:
        raise AiwrError(f"{role!r} is a reserved name and cannot be a role.",
                        f"Reserved: {', '.join(sorted(RESERVED_ROLES))}.")
    dest = stack.dir / "roles" / role
    if dest.exists():
        raise AiwrError(f"Stack {stack.name} already has a role named {role}.",
                        f"Edit {dest}, or pick another name.")
    template = template or role
    source = checkout.templates_dir / "roles" / template
    if not re.fullmatch(r"[a-z][a-z0-9-]*", template) or not (source / "compose.yml").is_file():
        base = checkout.templates_dir / "roles"
        names = sorted(p.name for p in base.iterdir() if (p / "compose.yml").is_file())
        raise AiwrError(f"There is no role template named {template!r}.",
                        f"The templates in {base} are: {', '.join(names)}.")

    # Finder leaves .DS_Store and ._* files in any folder it opens. They are
    # no part of a role, and they are binary.
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns(".DS_Store", "._*"))
    for f in sorted(dest.rglob("*")):
        if f.is_file():
            try:
                text = f.read_text()
            except UnicodeDecodeError:
                continue  # not text, so it names no role
            if PLACEHOLDER in text:
                f.write_text(text.replace(PLACEHOLDER, role))
    did(f"created role {role} in {dest}, from templates/roles/{template}")
    ensure_role_runtime(stack, role)

    edits = ["compose.yml", "role.env", "settings.json", "CLAUDE.md"]
    if (dest / "Dockerfile").is_file():
        edits.append("Dockerfile")
    print(f"\nEdit what {role} needs in {dest}:")
    for name in edits:
        print(f"  {name}")
    print(f"Then sign it in once with ./aiwr login {stack.name} {role}, "
          f"and start it with ./aiwr up {stack.name} {role}")
    return dest
