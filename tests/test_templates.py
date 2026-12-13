"""The committed role templates, and the rules that keep live roles out of git."""
import json
import subprocess

import pytest

from conftest import REPO

RELEASE = "ai-workspace@sebmartin/ai-workspace-plugin#release/3"
T = REPO / "templates" / "roles"
ROLES = sorted(p.name for p in T.iterdir() if p.is_dir())


def plugins(role: str) -> list[str]:
    """The plugins Compose sees: the one uncommented CLAUDE_PLUGINS= line."""
    lines = [l for l in (T / role / "role.env").read_text().splitlines()
             if l.startswith("CLAUDE_PLUGINS=")]
    assert len(lines) == 1, f"{role}/role.env must set CLAUDE_PLUGINS exactly once"
    return lines[0].split("=", 1)[1].strip('"').split()


def test_code_is_the_only_role():
    assert ROLES == ["code"]


def test_role_folders_have_their_files():
    assert sorted(p.name for p in (T / "code").iterdir()) == ["CLAUDE.md", "Dockerfile", "role.env", "settings.json"]


def test_code_settings_add_the_workspace():
    assert json.loads((T / "code/settings.json").read_text()) == {
        "permissions": {"additionalDirectories": ["/workspace"]}}


def test_each_role_lists_its_plugins():
    assert plugins("code") == [RELEASE, "dev-work@sebmartin/dev-work"]


def test_code_dockerfile_builds_on_the_base_and_ends_as_root():
    lines = [l.strip() for l in (T / "code/Dockerfile").read_text().splitlines()
             if l.strip() and not l.lstrip().startswith("#")]
    assert lines[:2] == ["ARG BASE_IMAGE", "FROM ${BASE_IMAGE}"]
    users = [l for l in lines if l.startswith("USER ")]
    assert not users or users[-1] == "USER root"
    assert not any(l.split()[0] in ("COPY", "ADD") for l in lines)


def test_roles_are_ignored_and_templates_are_not():   # Review Focus 3
    if not (REPO / ".git").exists():
        pytest.skip("SKIP: not a git checkout")
    ignored = lambda p: subprocess.run(["git", "-C", REPO, "check-ignore", "-q", p]).returncode == 0
    assert ignored("roles/code/role.env") and ignored(".env") and ignored("secrets/github_token")
    assert not ignored("templates/roles/code/role.env")


def test_nothing_private_is_tracked():
    if not (REPO / ".git").exists():
        pytest.skip("SKIP: not a git checkout")
    files = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    assert "templates/roles/code/Dockerfile" in files
    assert not [f for f in files if f == ".env" or f.startswith(("roles/", "secrets/"))]


def test_code_claude_md_is_for_everything():
    text = (T / "code/CLAUDE.md").read_text()
    opening = text.split("\n\n")[1].lower()
    assert "coding" in opening and "thread work" in opening and "conversation" in opening
    for kept in ("/src", "/workspace", "pull request", "push"):
        assert kept in text
