"""up, down, restart, build, logs and ps."""
from .compose import Runner, compose_env, run, stack_compose_argv
from .layout import Checkout, Stack, check_src_mount, list_stacks, load_stack
from .ui import AiwrError


def build_base(checkout: Checkout, stack: Stack, runner: Runner,
               fresh: bool = False) -> int:
    """Build the base image every role builds FROM.

    Fresh pulls and skips the cache. That is for the base only: a role's FROM
    is the local base image, and --pull would look for it in a registry.
    """
    flags = ["--pull", "--no-cache"] if fresh else []
    argv = (stack_compose_argv(checkout, stack)
            + ["--profile", "build-only", "build", *flags, "claude-base"])
    return runner(argv, compose_env(checkout, stack))


def _check_services(stack: Stack, services: list[str]) -> None:
    allowed = [*stack.roles, "backup"]
    for s in services:
        if s not in allowed:
            raise AiwrError(f"{s} is not a service of stack {stack.name}.",
                            "Choose from: " + ", ".join(allowed) + ".")


def _verb_one(checkout: Checkout, verb: str, stack: Stack, services: list[str],
              follow: bool, runner: Runner) -> int:
    _check_services(stack, services)
    base = stack_compose_argv(checkout, stack)
    env = compose_env(checkout, stack)
    if verb in ("up", "build", "restart"):
        check_src_mount(checkout, stack.src)
    if verb == "up":
        if not services or any(s in stack.roles for s in services):
            rc = build_base(checkout, stack, runner)
            if rc:
                return rc
        args = ["up", "-d", "--build"]
        if not services:
            args.append("--remove-orphans")
    elif verb == "build":
        rc = build_base(checkout, stack, runner, fresh=True)
        if rc:
            return rc
        args = ["build", "--no-cache"]
    elif verb == "restart":
        args = ["restart"]
    elif verb == "down":
        args = ["down"]
    elif verb == "logs":
        args = ["logs", "--tail=100"] + (["-f"] if follow else [])
    elif verb == "ps":
        args = ["ps"]
    else:
        raise AiwrError(f"{verb} is not a lifecycle command.")
    return runner(base + args + services, env)


def run_verb(checkout: Checkout, verb: str, stack: str | None, services: list[str],
             runner: Runner = run) -> int:
    if stack is not None:
        return _verb_one(checkout, verb, load_stack(checkout, stack), services,
                         True, runner)
    worst = 0
    for s in list_stacks(checkout):
        worst = max(worst, _verb_one(checkout, verb, s, services, False, runner))
    return worst
