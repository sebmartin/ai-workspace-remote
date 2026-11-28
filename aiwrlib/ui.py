"""Output and prompts shared by every command."""
import getpass
import sys
from collections.abc import Mapping
from typing import Literal


class AiwrError(Exception):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint


def ok(msg: str) -> None:
    print(f"  \033[32mok\033[0m    {msg}")


def did(msg: str) -> None:
    print(f"  \033[36mdid\033[0m   {msg}")


def note(msg: str, *more: str) -> None:
    print(f"  \033[33mnote\033[0m  {msg}")
    for line in more:
        print(f"        {line}")


def _check(key: str, value: str, kind: str) -> str:
    value = value.strip()
    if kind == "path":
        if not value.startswith("/"):
            raise AiwrError(f"{key} must be an absolute path, not {value!r}.")
        stripped = value.rstrip("/")
        return stripped or "/"
    if kind == "id":
        if not value.isascii() or not value.isdigit():
            raise AiwrError(f"{key} must be a non-negative integer, not {value!r}.")
        return str(int(value))
    return value


def ask(key: str, prompt: str, answers: Mapping[str, str], default: str | None = None,
        kind: Literal["path", "id", "text"] = "text") -> str:
    if key in answers:
        return _check(key, answers[key], kind)
    if sys.stdin.isatty():
        print(f"\n{prompt}")
        shown = f" [{default}]" if default else ""
        while True:
            try:
                value = input(f"{key}{shown}: ").strip()
            except EOFError:
                raise AiwrError("Cancelled.") from None
            if not value and default is not None:
                value = default
            if not value:
                continue
            try:
                return _check(key, value, kind)
            except AiwrError as e:
                print(f"  {e.message}")
    if default is not None:
        return _check(key, default, kind)
    raise AiwrError(f"{key} is not set.", prompt)


def ask_secret(prompt: str) -> str:
    if not sys.stdin.isatty():
        return ""
    return getpass.getpass(f"{prompt}: ")
