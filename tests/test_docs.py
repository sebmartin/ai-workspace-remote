"""The prose a reader is given must not describe a chat role or a second server."""
import re
from pathlib import Path

from conftest import REPO

CHECKED: list[Path] = [
    REPO / "Makefile",
    REPO / "scripts" / "init.sh",
    REPO / "docker-compose.yml",
    REPO / ".env.example",
    *sorted(p for p in (REPO / "templates" / "roles").rglob("*") if p.is_file()),
]


def paragraphs(path: Path) -> list[str]:
    """The file split on blank lines."""
    return [p for p in re.split(r"\n\s*\n", path.read_text()) if p.strip()]


def test_nothing_describes_a_chat_role_or_a_second_server():
    for path in CHECKED:
        for p in paragraphs(path):
            if re.search(r"\bchat\b", p, re.I):
                assert "roles/chat" in p or "homes/chat" in p, f"{path}: {p}"
            assert not re.search(r"\b(both|two)\s+(roles|servers)\b", p, re.I), f"{path}: {p}"
