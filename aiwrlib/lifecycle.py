"""up, down, restart, build, logs and ps, plus login, shell, plugins,
backup-now and smb."""
import json
import socket
import subprocess

from .envfile import read_env
from .compose import Runner, compose_env, run, stack_compose_argv, verb_args
from .layout import Checkout, Stack, check_mounts, list_stacks, load_stack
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
        check_mounts(checkout, stack.root, stack.workspace, stack.src)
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


def _role_of(stack: Stack, role: str) -> str:
    if role not in stack.roles:
        raise AiwrError(f"{role} is not a role of stack {stack.name}.",
                        "Choose from: " + ", ".join(stack.roles) + ".")
    return role


def login(checkout: Checkout, stack: str, role: str, runner: Runner = run) -> int:
    st = load_stack(checkout, stack)
    _role_of(st, role)
    check_mounts(checkout, st.root, st.workspace, st.src)
    base = stack_compose_argv(checkout, st)
    env = compose_env(checkout, st)
    rc = build_base(checkout, st, runner) or runner(base + ["build", role], env)
    if rc:
        return rc
    # `run`, not `exec`: nothing is up yet, and the service cannot start
    # without credentials. Signing in is all this does. Claude's other
    # first-run questions are answered by the entrypoint, in the home's config.
    rc = runner(base + ["run", "--rm", "--no-deps", role, "claude", "auth", "login"],
                env)
    if rc == 0:
        print(f"\n  Signed in. Start the stack with:  ./aiwr up {st.name}")
    return rc


def shell(checkout: Checkout, stack: str, role: str, runner: Runner = run) -> int:
    st = load_stack(checkout, stack)
    _role_of(st, role)
    return runner(stack_compose_argv(checkout, st) + ["exec", role, "bash"],
                  compose_env(checkout, st))


def plugins(checkout: Checkout, stack: str, role: str) -> int:
    """Show which plugin and ref is actually live, with no jq on the host."""
    st = load_stack(checkout, stack)
    _role_of(st, role)
    argv = stack_compose_argv(checkout, st) + [
        "exec", "-T", role, "claude", "plugin", "list", "--json"]
    try:
        proc = subprocess.run(argv, env=compose_env(checkout, st),
                              capture_output=True, text=True)
    except FileNotFoundError:
        raise AiwrError("docker is not installed.",
                        "aiwr needs Docker with the Compose plugin.") from None
    if proc.returncode:
        print(proc.stderr, end="")
        return proc.returncode
    try:
        found = json.loads(proc.stdout)
    except ValueError:
        raise AiwrError("claude plugin list did not return JSON.",
                        proc.stdout.strip()[:200]) from None
    if not isinstance(found, list) or not all(isinstance(p, dict) for p in found):
        raise AiwrError("claude plugin list returned JSON in an unexpected shape.",
                        "Expected a list of objects; got: " + proc.stdout.strip()[:200])
    print(json.dumps([{k: p.get(k) for k in ("id", "version", "enabled")}
                      for p in found], indent=2))
    return 0


def backup_now(checkout: Checkout, stack: str, runner: Runner = run) -> int:
    """Run both jobs even if the first fails; report the worst code."""
    st = load_stack(checkout, stack)
    base = stack_compose_argv(checkout, st)
    env = compose_env(checkout, st)
    worst = 0
    for script in ("commit.sh", "transcripts.sh"):
        worst = max(worst, runner(base + ["exec", "backup", f"/opt/aiwr/{script}"], env))
    return worst


def smb_info(checkout: Checkout) -> str:
    # There is no discovery: NetBIOS is off and nothing advertises over mDNS,
    # so the address has to come from somewhere. Here.
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout
    except OSError:
        out = ""
    addr = (out.split() or [socket.gethostname()])[0]
    host = read_env(checkout.host_env) if checkout.host_env.is_file() else {}
    port = host.get("SMB_PORT", "445")
    where = addr if port == "445" else f"{addr}:{port}"
    pw = (checkout.smb_password.read_text().strip()
          if checkout.smb_password.is_file() and checkout.smb_password.stat().st_size
          else "(not set, run ./aiwr init)")
    lines = [""]
    lines += [f"  smb://{where}/{s.name}" for s in list_stacks(checkout)]
    lines += ["", f"  user      {host.get('SMB_USER', '(not set, run ./aiwr init)')}",
              f"  password  {pw}", ""]
    return "\n".join(lines)
