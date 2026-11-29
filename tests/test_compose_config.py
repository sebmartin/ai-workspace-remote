"""docker compose config run against a test .env, in a copy of the checkout."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REPO
from test_templates import plugins


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    if subprocess.run(["docker", "compose", "version"], capture_output=True).returncode:
        pytest.skip("SKIP: docker compose is not available")
    co = tmp_path / "checkout"
    co.mkdir()
    shutil.copy(REPO / "docker-compose.yml", co)
    for d in ("claude", "samba", "backup"):
        shutil.copytree(REPO / d, co / d)
    shutil.copytree(REPO / "templates/roles", co / "roles")
    (co / "secrets").mkdir()
    (co / "secrets/github_token").write_text("")
    return co


def root(checkout: Path) -> Path:
    return checkout.parent / "root"


def config(checkout: Path, **overrides: str | None) -> dict:
    env = {
        "STACK_NAME": "t1", "AIWR_ROOT": str(root(checkout)),
        "BACKUP_MOUNT": str(checkout.parent / "backup"),
        "WORKSPACE_UID": "1000", "WORKSPACE_GID": "1000", "TZ": "UTC",
        "GIT_USER_NAME": "Test User", "GIT_USER_EMAIL": "test@example.com",
    }
    env.update(overrides)
    (checkout / ".env").write_text(
        "".join(f"{k}={v}\n" for k, v in env.items() if v is not None))
    # Only what Docker needs, so the caller's COMPOSE_PROFILES or STACK_NAME
    # cannot leak in.
    keep = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG")
    run = subprocess.run(["docker", "compose", "config", "--format", "json"],
                         cwd=checkout, capture_output=True, text=True,
                         env={k: os.environ[k] for k in keep if k in os.environ})
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def vols(svc: dict) -> dict[str, dict]:
    return {v["target"]: v for v in svc.get("volumes", [])}


def test_names_come_from_the_stack_name(checkout):
    c = config(checkout); s = c["services"]
    assert c["name"] == "t1" and set(s) == {"chat", "code", "backup"}
    for n in s:
        assert s[n]["container_name"] == f"t1-{n}" and s[n]["image"].startswith("t1-")
    assert s["chat"]["hostname"] == "t1-chat" and s["code"]["hostname"] == "t1-code"
    assert s["chat"]["image"] == "t1-claude" and s["code"]["image"] == "t1-code"


def test_code_builds_on_the_base_image(checkout):
    s = config(checkout)["services"]
    assert s["chat"]["build"]["context"] == str(checkout / "claude")
    assert s["code"]["build"]["context"] == str(checkout / "roles/code")
    assert s["code"]["build"]["args"]["BASE_IMAGE"] == "t1-claude"


def test_chat_works_in_workspace_without_src_or_token(checkout):
    chat = config(checkout)["services"]["chat"]
    assert chat["working_dir"] == "/workspace" and not chat.get("secrets")
    assert set(vols(chat)) == {"/workspace", "/config", "/role"}
    assert not {"GH_TOKEN", "GITHUB_TOKEN"} & set(chat["environment"])


def test_code_works_in_src_with_workspace_and_token(checkout):
    c = config(checkout); code = c["services"]["code"]
    assert code["working_dir"] == "/src"
    assert set(vols(code)) == {"/workspace", "/src", "/config", "/role"}
    assert vols(code)["/src"]["source"] == str(root(checkout) / "src")
    assert [x["source"] for x in code["secrets"]] == ["github_token"]
    assert code["secrets"][0].get("target") in (None, "github_token", "/run/secrets/github_token")
    assert c["secrets"]["github_token"]["file"] == str(checkout / "secrets/github_token")


def test_each_role_has_its_home_and_role_folder(checkout):
    s = config(checkout)["services"]
    for role in ("chat", "code"):
        assert vols(s[role])["/config"]["source"] == str(root(checkout) / "homes" / role)
        r = vols(s[role])["/role"]
        assert r["source"] == str(checkout / "roles" / role) and r["read_only"] is True


def test_nothing_mounts_the_checkout_roles_or_secrets(checkout):
    (checkout / "secrets/smb_password").write_text("x")
    for name, svc in config(checkout, COMPOSE_PROFILES="samba")["services"].items():
        for v in svc.get("volumes", []):
            src = Path(v["source"])
            assert "secrets" not in src.parts
            if src.is_relative_to(checkout):
                assert (src, v["target"]) == (checkout / "roles" / name, "/role")


def test_every_role_keeps_its_config_in_its_home(checkout):
    s = config(checkout)["services"]
    for role in ("chat", "code"):
        assert s[role]["environment"]["CLAUDE_CONFIG_DIR"] == "/config"
        assert s[role]["environment"]["AI_WORKSPACE_CONFIG_DIR"] == "/config/ai-workspace"


def test_plugins_come_from_each_role(checkout):
    s = config(checkout)["services"]
    for role in ("chat", "code"):
        assert s[role]["environment"]["CLAUDE_PLUGINS"].split() == plugins(role)


def test_both_roles_run_remote_control_in_auto_mode(checkout):
    s = config(checkout)["services"]
    for role in ("chat", "code"):
        assert s[role]["command"] == ["claude", "remote-control", "--spawn=same-dir", "--permission-mode", "auto"]


def test_old_env_keys_have_no_effect(checkout):
    s = config(checkout, CLAUDE_HOSTNAME="old-host", CLAUDE_PERMISSION_MODE="plan",
               CLAUDE_PLUGINS="junk@example/junk")["services"]
    for role in ("chat", "code"):
        assert s[role]["hostname"] == f"t1-{role}"
        assert s[role]["command"][-1] == "auto"
        assert s[role]["environment"]["CLAUDE_PLUGINS"].split() == plugins(role)


def test_samba_off_needs_no_password(checkout):
    s = config(checkout)["services"]
    assert "samba" not in s
    assert not any("smb_password" in [x["source"] for x in v.get("secrets", [])] for v in s.values())


def test_samba_on_publishes_smb_port(checkout):
    (checkout / "secrets/smb_password").write_text("x")
    samba = config(checkout, COMPOSE_PROFILES="samba", SMB_PORT="4450")["services"]["samba"]
    assert samba["container_name"] == "t1-samba" and samba["image"] == "t1-samba"
    [p] = samba["ports"]
    assert (str(p["published"]), p["target"], p["host_ip"]) == ("4450", 445, "0.0.0.0")


def test_smb_port_defaults_to_445(checkout):
    (checkout / "secrets/smb_password").write_text("x")
    [p] = config(checkout, COMPOSE_PROFILES="samba")["services"]["samba"]["ports"]
    assert str(p["published"]) == "445"


def test_backup_mirrors_every_home(checkout):
    b = vols(config(checkout)["services"]["backup"])["/claude-home"]
    assert b["source"] == str(root(checkout) / "homes") and b["read_only"] is True


def test_env_example_lists_the_new_settings():
    keys = {l.split("=", 1)[0] for l in (REPO / ".env.example").read_text().splitlines()
            if l and not l.startswith("#") and "=" in l}
    assert {"STACK_NAME", "SMB_PORT"} <= keys
    assert not {"CLAUDE_HOSTNAME", "CLAUDE_PERMISSION_MODE", "CLAUDE_PLUGINS", "COMPOSE_PROFILES"} & keys
