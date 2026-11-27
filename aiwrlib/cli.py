"""Argument parsing and dispatch."""
import argparse
import sys
from pathlib import Path

from .check import run_check
from .hostinit import init_host
from .lifecycle import backup_now, login, plugins, run_verb, shell, smb_info
from .layout import Checkout, load_stack
from .roles import add_role
from .stackinit import init_stack
from .ui import AiwrError


def _stub(*_args) -> int:
    raise AiwrError("not implemented")


def _answers(pairs: list[str]) -> dict[str, str]:
    answers = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise AiwrError(f"--set takes KEY=VALUE, not {pair!r}.")
        answers[key] = value
    return answers


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aiwr", description="Run stacks of Claude roles.")
    sub = p.add_subparsers(dest="verb", required=True, metavar="<command>")

    s = sub.add_parser("init", help="set up the host, or a stack")
    s.add_argument("stack", nargs="?")
    s.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="answer a question without being asked (repeatable)")

    s = sub.add_parser("add-role", help="add a role to a stack from a template")
    s.add_argument("stack")
    s.add_argument("role")
    s.add_argument("--from", dest="template", metavar="TEMPLATE")

    for verb in ("up", "down", "restart", "build", "logs", "ps"):
        s = sub.add_parser(verb, help=f"{verb} a stack, or some of its roles")
        s.add_argument("stack", nargs="?")
        s.add_argument("roles", nargs="*")

    for verb, text in (("login", "sign a role in, once"),
                       ("shell", "open a shell in a role"),
                       ("plugins", "manage a role's plugins")):
        s = sub.add_parser(verb, help=text)
        s.add_argument("stack")
        s.add_argument("role")

    s = sub.add_parser("backup-now", help="run a stack's backup jobs once")
    s.add_argument("stack")

    sub.add_parser("smb", help="print each share's address, user and password")
    sub.add_parser("check", help="validate configs, run shellcheck and the tests")
    return p


def main(argv: list[str], checkout: Path | None = None) -> int:
    root = Path(checkout) if checkout else Path(__file__).resolve().parent.parent
    co = Checkout(root)
    args = _build_parser().parse_args(argv)
    try:
        # `init <stack>` creates the stack, so it is the one verb that may
        # name a stack that does not exist yet.
        stack = None
        if args.verb != "init" and getattr(args, "stack", None):
            stack = load_stack(co, args.stack)
        if args.verb == "init":
            if args.stack:
                init_stack(co, args.stack, _answers(args.set))
            else:
                init_host(co, _answers(args.set))
            return 0
        if args.verb == "add-role":
            add_role(co, stack, args.role, args.template)
            return 0
        if args.verb in ("up", "down", "restart", "build", "logs", "ps"):
            return run_verb(co, args.verb, args.stack, args.roles)
        if args.verb == "login":
            return login(co, args.stack, args.role)
        if args.verb == "shell":
            return shell(co, args.stack, args.role)
        if args.verb == "plugins":
            return plugins(co, args.stack, args.role)
        if args.verb == "backup-now":
            return backup_now(co, args.stack)
        if args.verb == "smb":
            print(smb_info(co))
            return 0
        if args.verb == "check":
            return run_check(co)
        return _stub(co, args)
    except AiwrError as e:
        print(f"\n\033[31m{e.message}\033[0m", file=sys.stderr)
        if e.hint:
            print(f"\033[31m{e.hint}\033[0m", file=sys.stderr)
        return 1
