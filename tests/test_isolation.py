import secrets
import subprocess

from conftest import init_host_for_tests, make_stack, snapshot
from aiwrlib.cli import main
from aiwrlib.envfile import read_env


def inspect(name: str, fmt: str) -> str:
    return subprocess.run(["docker", "inspect", "-f", fmt, name], check=True,
                          capture_output=True, text=True).stdout.strip()


def _state(b, checkout):
    files = snapshot(b.root, b.backup, checkout / "stacks" / b.name)
    # The backup job may legitimately write this file.
    return {p: v for p, v in files.items()
            if p != b.root / "workspace" / "WARNINGS.md"}


def test_down_one_stack_leaves_the_other_running(docker, checkout, tmp_path):
    init_host_for_tests(checkout)
    tag = secrets.token_hex(3)
    a = make_stack(checkout, f"it{tag}a", tmp_path)
    b = make_stack(checkout, f"it{tag}b", tmp_path)
    smb = read_env(checkout / "host.env")["SMB_PROJECT"]
    try:
        assert main(["up", a.name, "backup"], checkout=checkout) == 0
        assert main(["up", b.name, "backup"], checkout=checkout) == 0
        started = inspect(f"{b.name}-backup", "{{.State.StartedAt}}")
        before = _state(b, checkout)
        assert main(["down", a.name], checkout=checkout) == 0
        assert inspect(f"{b.name}-backup", "{{.State.Running}}") == "true"
        assert inspect(f"{b.name}-backup", "{{.State.StartedAt}}") == started
        assert inspect(smb, "{{.State.Running}}") == "true"
        assert _state(b, checkout) == before
    finally:
        main(["down"], checkout=checkout)
