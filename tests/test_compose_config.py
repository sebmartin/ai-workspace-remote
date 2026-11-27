from pathlib import Path

import pytest

from aiwrlib.cli import main
from aiwrlib.compose import config_json
from aiwrlib.layout import Checkout, load_stack
from conftest import init_host_for_tests, make_stack


@pytest.fixture
def stacks(checkout, tmp_path, docker):
    init_host_for_tests(checkout)
    make_stack(checkout, "a", tmp_path, GIT_USER_NAME="O'Brien")
    b = make_stack(checkout, "b", tmp_path / "with space")
    main(["add-role", "a", "review", "--from", "code"], checkout=checkout)
    return Checkout(checkout), load_stack(Checkout(checkout), "a"), b


def test_names_are_prefixed(stacks):
    co, a, _ = stacks
    s = config_json(co, a)["services"]
    assert set(s) == {"chat", "code", "review", "backup"}  # claude-base is profile-only
    for name in ["chat", "code", "review", "backup"]:
        assert s[name]["container_name"] == f"a-{name}" and s[name]["image"].startswith("a-")
    assert s["chat"]["hostname"] == "a-chat" and s["chat"]["image"] == "a-claude-base"


def test_chat_has_no_src_and_no_secret(stacks):
    s = config_json(*stacks[:2])["services"]["chat"]
    assert s["working_dir"] == "/workspace" and not s.get("secrets")
    assert {v["target"] for v in s["volumes"]} == {"/workspace", "/config", "/role"}


def test_code_has_src_workspace_and_token(stacks):
    s = config_json(*stacks[:2])["services"]["code"]
    assert s["working_dir"] == "/src"
    assert {v["target"] for v in s["volumes"]} == {"/workspace", "/src", "/config", "/role"}
    assert [(x["source"], x["target"]) for x in s["secrets"]] in (
        [("github_token_code", "github_token")],
        [("github_token_code", "/run/secrets/github_token")])


def test_bind_sources_stay_inside_the_stack(stacks):
    co, a, _ = stacks
    s = config_json(co, a)["services"]
    for role in ["chat", "code", "review"]:
        vols = {v["target"]: v for v in s[role]["volumes"]}
        assert vols["/config"]["source"] == str(a.root / "homes" / role)
        assert vols["/role"]["source"] == str(a.dir / "roles" / role) and vols["/role"]["read_only"]
        allowed = [a.root, a.workspace, a.src, a.dir / "roles" / role]
        for v in vols.values():
            assert any(Path(v["source"]).is_relative_to(p) for p in allowed)
    for svc in s.values():
        for v in svc.get("volumes", []):
            src = Path(v["source"])
            assert not (src.is_relative_to(co.root) and v["target"] != "/role")
            assert "secrets" not in src.parts
    assert {v["source"] for v in s["backup"]["volumes"]} == {
        str(a.workspace), str(a.backup), str(a.root / "homes")}


def test_spaces_and_apostrophes_reach_compose(stacks):
    co, a, b = stacks
    assert config_json(co, a)["services"]["chat"]["environment"]["GIT_USER_NAME"] == "O'Brien"
    ws = {v["target"]: v["source"] for v in config_json(co, b)["services"]["chat"]["volumes"]}["/workspace"]
    assert ws == str(b.workspace) and " " in ws


def test_chat_gets_no_github_token(stacks):
    s = config_json(*stacks[:2])["services"]["chat"]
    assert not {"GH_TOKEN", "GITHUB_TOKEN"} & set(s.get("environment") or {})


def test_every_role_keeps_ai_workspace_config_in_its_home(stacks):
    # The entrypoint seeds the plugin's default workspace only where this
    # points, and the home is the only place it persists.
    s = config_json(*stacks[:2])["services"]
    for role in ["chat", "code", "review"]:
        assert s[role]["environment"]["AI_WORKSPACE_CONFIG_DIR"] == "/config/ai-workspace"
