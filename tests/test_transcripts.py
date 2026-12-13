"""backup/scripts/transcripts.sh, run for real in the image it ships in."""
import os
import subprocess

import pytest

from conftest import REPO

IMAGE = "aiwrtest-backup"


@pytest.fixture(scope="module")
def image():
    try:
        ok = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    except FileNotFoundError:
        ok = False
    if not ok:
        pytest.skip("SKIP: Docker is not available")
    subprocess.run(["docker", "build", "-q", "-t", IMAGE, str(REPO / "backup")],
                   check=True)
    return IMAGE


def put(path, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def transcripts(homes, dest, ws):
    (dest / ".aiwr-backup").touch()
    for d in (homes, dest, ws):
        d.chmod(0o777)
    return subprocess.run(
        ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
         "-v", f"{homes}:/claude-home:ro", "-v", f"{dest}:/backup",
         "-v", f"{ws}:/workspace",
         "--entrypoint", "/opt/aiwr/transcripts.sh", IMAGE],
        capture_output=True, text=True)


@pytest.fixture
def dirs(tmp_path):
    out = [tmp_path / n for n in ("homes", "dest", "ws")]
    for d in out:
        d.mkdir()
    return out


def test_each_role_mirrors_to_its_own_folder(image, dirs):
    homes, dest, ws = dirs
    put(homes / "chat/projects/-workspace/s1.jsonl")
    put(homes / "code/projects/-src/s2.jsonl")
    put(homes / "chat/.credentials.json")
    put(homes / "chat/settings.json")
    r = transcripts(homes, dest, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (dest / "claude-home/chat/projects/-workspace/s1.jsonl").is_file()
    assert (dest / "claude-home/code/projects/-src/s2.jsonl").is_file()
    assert not list(dest.rglob(".credentials.json"))
    assert not list(dest.rglob("settings.json"))


def test_a_failing_role_does_not_stop_the_others(image, dirs):
    homes, dest, ws = dirs
    put(homes / "bad/projects/p/.credentials.json")
    put(homes / "good/history.jsonl")
    r = transcripts(homes, dest, ws)
    assert r.returncode != 0
    assert "guard_tripped" in r.stdout and "role=bad" in r.stdout
    assert (dest / "claude-home/good/history.jsonl").is_file()
    assert not (dest / "claude-home/bad").exists()
    assert "transcripts" in (ws / "WARNINGS.md").read_text()


def test_pre_roles_mirror_is_left_alone(image, dirs):
    homes, dest, ws = dirs
    old = dest / "claude-home/projects/-workspace/old.jsonl"
    put(old, "old\n")
    os.utime(old, (1_000_000_000, 1_000_000_000))
    before = (old.read_bytes(), old.stat().st_mtime_ns)
    put(homes / "chat/history.jsonl")
    r = transcripts(homes, dest, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (old.read_bytes(), old.stat().st_mtime_ns) == before


def test_codex_login_is_never_copied(image, dirs):
    homes, dest, ws = dirs
    put(homes / "code/codex/auth.json")
    put(homes / "code/history.jsonl")
    r = transcripts(homes, dest, ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (dest / "claude-home/code/history.jsonl").is_file()
    assert not list(dest.rglob("auth.json"))


def test_auth_json_under_an_included_path_trips_the_guard(image, dirs):
    homes, dest, ws = dirs
    put(homes / "code/projects/p/auth.json")
    r = transcripts(homes, dest, ws)
    assert r.returncode != 0
    assert "guard_tripped" in r.stdout and "offender=auth.json" in r.stdout
    assert not list(dest.rglob("auth.json"))
