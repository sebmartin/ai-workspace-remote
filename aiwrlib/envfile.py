"""Read and edit Compose-style env files.

Compose interpolates `$` in unquoted and double-quoted values, so values
that contain one are single-quoted, which keeps them literal.
"""
import os
import re
from pathlib import Path

_PLAIN = re.compile(r"^[A-Za-z0-9_./:@+,=-]*$")


def quote_env_value(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("an env value cannot contain a newline")
    if _PLAIN.match(value):
        return value
    if "'" not in value:
        return f"'{value}'"
    if "$" not in value:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    raise ValueError("an env value cannot contain both ' and $")


def _unquote(raw: str) -> str:
    """Parse a value the way Compose's env-file parser does.

    A quoted value is the quoted span, and anything after the closing quote
    (such as a trailing comment) is dropped. An unquoted value ends at the
    first `#` that follows whitespace.
    """
    if raw[:1] == "'":
        end = raw.find("'", 1)
        if end != -1:
            return raw[1:end]
    elif raw[:1] == '"':
        i = 1
        while i < len(raw):
            if raw[i] == "\\":
                i += 2
            elif raw[i] == '"':
                return re.sub(r'\\(["\\])', r"\1", raw[1:i])
            else:
                i += 1
    m = re.search(r"\s#", raw)
    return (raw[:m.start()] if m else raw).strip()


def read_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    try:
        text = Path(path).read_text()
    except FileNotFoundError:
        return env
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, _, raw = s.partition("=")
        env[key.strip()] = _unquote(raw.strip())
    return env


def set_env_key(path: Path, key: str, value: str) -> bool:
    """Set KEY=value, keeping every other line. True if the file changed."""
    path = Path(path)
    new_line = f"{key}={quote_env_value(value)}"
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        lines = None
    if lines is None:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(new_line + "\n")
        return True
    last = None
    for i, line in enumerate(lines):
        if line.startswith(f"{key}="):
            last = i
    if last is None:
        lines.append(new_line)
    elif lines[last] == new_line:
        return False
    else:
        lines[last] = new_line
    path.write_text("\n".join(lines) + "\n")
    return True
