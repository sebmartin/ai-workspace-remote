"""Compose argv and environment for one stack."""
import json
import os
import subprocess
from collections.abc import Callable, Mapping

from .envfile import read_env
from .layout import Checkout, Stack
from .ui import AiwrError

Runner = Callable[[list[str], Mapping[str, str]], int]


def run(argv: list[str], env: Mapping[str, str]) -> int:
    """Run a command with the terminal's stdio and return its exit code."""
    try:
        return subprocess.run(argv, env=dict(env)).returncode
    except FileNotFoundError:
        raise AiwrError(f"{argv[0]} is not installed.",
                        "aiwr needs Docker with the Compose plugin.") from None


def compose_env(checkout: Checkout, stack: Stack) -> dict[str, str]:
    """The environment for Compose.

    Compose lets a shell variable beat --env-file, so every key the two env
    files set is removed from the inherited environment first. Otherwise a
    leftover AIWR_ROOT in the shell would point this stack at other files.
    """
    if not checkout.host_env.is_file():
        raise AiwrError("host.env is missing.", "Run ./aiwr init first.")
    own = set(read_env(stack.dir / "stack.env")) | set(read_env(checkout.host_env))
    env = {k: v for k, v in os.environ.items() if k not in own}
    env["STACK_NAME"] = stack.name
    env["AIWR_STACK_DIR"] = str(stack.dir)
    env["AIWR_CHECKOUT"] = str(checkout.root)
    return env


def stack_compose_argv(checkout: Checkout, stack: Stack) -> list[str]:
    argv = ["docker", "compose", "-p", stack.name,
            "--project-directory", str(checkout.root),
            "--env-file", str(stack.dir / "stack.env"),
            "--env-file", str(checkout.host_env),
            "-f", str(checkout.root / "compose" / "stack.yml")]
    for role in stack.roles:
        argv += ["-f", str(stack.dir / "roles" / role / "compose.yml")]
    return argv


def config_json(checkout: Checkout, stack: Stack) -> dict:
    argv = stack_compose_argv(checkout, stack) + ["config", "--format", "json"]
    proc = subprocess.run(argv, env=compose_env(checkout, stack),
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise AiwrError(f"docker compose config failed for stack {stack.name}.",
                        proc.stderr.strip())
    return json.loads(proc.stdout)


def verb_args(verb: str, *, services: bool, follow: bool = False,
              samba: bool = False) -> list[str]:
    """The compose arguments for a lifecycle verb, before any service names.

    services says whether the caller named services: --remove-orphans is only
    safe on a whole-project up. Samba always passes it, because a stack that
    was removed leaves a stale mount behind, and refreshes its Debian base on
    build. A role image builds FROM the local base, so stacks never --pull.
    """
    if verb == "up":
        return ["up", "-d", "--build"] + (
            [] if services and not samba else ["--remove-orphans"])
    if verb == "build":
        return ["build"] + (["--pull", "--no-cache"] if samba else ["--no-cache"])
    if verb == "logs":
        return ["logs", "--tail=100"] + (["-f"] if follow else [])
    if verb in ("restart", "down", "ps"):
        return [verb]
    raise AiwrError(f"{verb} is not a lifecycle command.")
