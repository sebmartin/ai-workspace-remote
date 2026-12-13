"""The prose a reader is given must not describe a chat role or a second server."""
import re
from pathlib import Path

from conftest import REPO

CHECKED: list[Path] = [
    REPO / "Makefile",
    REPO / "scripts" / "init.sh",
    REPO / "docker-compose.yml",
    REPO / ".env.example",
    REPO / "README.md",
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


def section(path: Path, heading: str) -> str:
    """From the heading line to the next heading of the same level."""
    level = len(heading) - len(heading.lstrip("#"))
    lines = path.read_text().splitlines()
    start = lines.index(heading)
    end = len(lines)
    for i in range(start + 1, len(lines)):
        m = re.match(r"(#+) ", lines[i])
        if m and len(m.group(1)) <= level:
            end = i
            break
    return "\n".join(lines[start:end])


def test_readme_says_what_a_restart_updates():
    s = section(REPO / "README.md", "## What a restart updates")
    for needle in ("Portainer", "docker restart", "make restart", "Claude Code", "Codex",
                   "name@owner/repo", "name@marketplace", "name@owner/repo#branch",
                   "name@owner/repo#<40-character sha>", "/src/dir", "marketplace.json",
                   "CLAUDE.md", "settings.json", "role.env", "make up",
                   "make rebuild", "gh", "uv", "apt", "Node"):
        assert needle in s, needle


def test_readme_explains_codex_and_node():
    s = section(REPO / "README.md", "## Codex and Node")
    for needle in ("make codex-login", "/config/codex", "auth.json", "nvm", ".nvmrc",
                   "npx playwright install", "chromium"):
        assert needle in s, needle
