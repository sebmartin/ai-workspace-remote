"""up, down, restart, build, logs and ps."""
from .compose import Runner, compose_env, run, stack_compose_argv, verb_args
from .layout import Checkout, Stack, check_src_mount, list_stacks, load_stack
from .samba import samba_verb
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
    if verb == "up" and (not services or any(s in stack.roles for s in services)):
        rc = build_base(checkout, stack, runner)
        if rc:
            return rc
    elif verb == "build":
        rc = build_base(checkout, stack, runner, fresh=True)
        if rc:
            return rc
    args = verb_args(verb, services=bool(services), follow=follow)
    return runner(base + args + services, env)


def run_verb(checkout: Checkout, verb: str, stack: str | None, services: list[str],
             runner: Runner = run) -> int:
    """Samba is one project for the host, so it follows every up and, when no
    stack is named, every other verb. Acting on one stack never stops it."""
    if stack is not None:
        rc = _verb_one(checkout, verb, load_stack(checkout, stack), services,
                       True, runner)
        if verb == "up" and rc == 0:
            rc = samba_verb(checkout, "up", runner)
        return rc
    worst = 0
    for s in list_stacks(checkout):
        worst = max(worst, _verb_one(checkout, verb, s, services, False, runner))
    return max(worst, samba_verb(checkout, verb, runner))
