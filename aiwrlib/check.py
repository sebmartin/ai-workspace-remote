"""`aiwr check`: validate the Compose files, lint the shell scripts, run the tests."""
import os
import shutil
from collections.abc import Callable

from .compose import Runner, compose_env, run, stack_compose_argv
from .layout import Checkout, list_stacks
from .samba import samba_argv, write_samba_files
from .ui import AiwrError

SHELL_SCRIPTS = ["claude/entrypoint.sh", "samba/entrypoint.sh",
                 "backup/entrypoint.sh", "backup/scripts/*.sh"]


def _expand(checkout: Checkout) -> list[str]:
    """SHELL_SCRIPTS with the glob expanded, relative to the checkout."""
    found: list[str] = []
    for pattern in SHELL_SCRIPTS:
        found += sorted(str(p.relative_to(checkout.root))
                        for p in checkout.root.glob(pattern))
    return found


def _step(label: str, action: Callable[[], bool]) -> bool:
    try:
        good = action()
    except AiwrError as e:
        print(f"FAIL {label}: {e.message}")
        return False
    print(f"{'ok' if good else 'FAIL'}   {label}")
    return good


def run_check(checkout: Checkout, runner: Runner = run) -> int:
    failed = False
    have_docker = shutil.which("docker") is not None
    base_env = dict(os.environ)

    # 1. Compose configs
    if not have_docker:
        print("SKIP Compose configs: Docker is not available")
        print("SKIP Samba: Docker is not available")
    else:
        stacks = list_stacks(checkout)
        for stack in stacks:
            argv = stack_compose_argv(checkout, stack) + ["config", "-q"]
            failed |= not _step(f"Compose config for stack {stack.name}",
                                lambda a=argv, s=stack: runner(
                                    a, compose_env(checkout, s)) == 0)
        if not checkout.host_env.is_file():
            print("SKIP Samba: no host.env, run ./aiwr init")
        elif not stacks:
            print("SKIP Samba: no stacks, run ./aiwr init <stack>")
        else:
            def samba() -> bool:
                write_samba_files(checkout)
                return runner(samba_argv(checkout) + ["config", "-q"], base_env) == 0
            failed |= not _step("Compose config for Samba", samba)

    # 2. shellcheck
    scripts = _expand(checkout)
    if shutil.which("shellcheck"):
        argv = ["shellcheck", "-x"] + [str(checkout.root / s) for s in scripts]
        failed |= not _step("shellcheck", lambda: runner(argv, base_env) == 0)
    elif have_docker:
        argv = ["docker", "run", "--rm", "-v", f"{checkout.root}:/mnt:ro", "-w", "/mnt",
                "koalaman/shellcheck:stable", "-x"] + scripts
        failed |= not _step("shellcheck (in its image)", lambda: runner(argv, base_env) == 0)
    else:
        print("SKIP shellcheck: not installed and Docker is not available")

    # 3. The tests. AIWR_IN_CHECK keeps a test from starting another check.
    argv = ["uv", "run", "--with", "pytest", "pytest", "-q", str(checkout.root / "tests")]
    failed |= not _step("tests", lambda: runner(argv, {**base_env, "AIWR_IN_CHECK": "1"}) == 0)
    return 1 if failed else 0
