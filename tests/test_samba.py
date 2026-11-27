import json
import shutil
import subprocess
import sys
import time

import pytest

from aiwrlib.compose import stack_compose_argv
from aiwrlib.envfile import read_env
from aiwrlib.layout import Checkout, list_stacks, load_stack
from aiwrlib.lifecycle import run_verb
from aiwrlib.samba import (render_smb_conf, samba_argv, samba_compose,
                           samba_verb, write_samba_files)
from conftest import init_host_for_tests, make_stack


def section(conf: str, name: str) -> str:
    lines, out, inside = conf.splitlines(), [], False
    for line in lines:
        if line.startswith("["):
            inside = line == f"[{name}]"
            continue
        if inside:
            out.append(line)
    return "\n".join(out)


def shares(listing) -> set[str]:
    """Disk share names in an smbclient -L listing."""
    return {l.split()[0] for l in listing.stdout.splitlines() if l.split()[1:2] == ["Disk"]}


def recorder(calls, rc=0):
    def runner(argv, env):
        calls.append(argv)
        return rc
    return runner


def test_render_one_share_per_stack(checkout, tmp_path):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    b = make_stack(checkout, "b", tmp_path)
    conf = render_smb_conf((checkout / "samba/smb.conf.template").read_text(),
                           [a, b], "aiwrtest")
    assert "[global]" in conf and "server smb encrypt = required" in conf
    assert "#@share" not in conf and "[workspace]" not in conf
    for s in ["a", "b"]:
        sec = section(conf, s)
        assert f"path = /shares/{s}" in sec and "valid users = aiwrtest" in sec
        assert f"force user = aiwr-{s}" in sec and f"force group = aiwr-{s}" in sec
        assert "vfs objects = catia fruit streams_xattr" in sec


def test_render_with_no_stacks_has_only_global(checkout):
    conf = render_smb_conf((checkout / "samba/smb.conf.template").read_text(), [], "x")
    assert "[global]" in conf and conf.count("\n[") == 1


def test_compose_mounts_each_workspace_and_hashes_config(checkout, tmp_path):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    b = make_stack(checkout, "b", tmp_path)
    co = Checkout(checkout)
    host = read_env(co.host_env)
    svc = samba_compose(co, [a, b], host, "abc123")["services"]["samba"]
    uid, gid = a.uid, a.gid
    assert f"{a.workspace}:/shares/a" in svc["volumes"]
    assert f"{b.workspace}:/shares/b" in svc["volumes"]
    assert svc["environment"]["AIWR_SHARES"] == f"a:{uid}:{gid} b:{uid}:{gid}"
    assert svc["environment"]["SMB_USER"] == "aiwrtest"
    assert svc["ports"] == [f"127.0.0.1:{host['SMB_PORT']}:445"]
    assert svc["container_name"] == host["SMB_PROJECT"]
    assert svc["labels"]["aiwr.config-hash"] == "abc123"
    assert svc["secrets"] == ["smb_password"]
    for v in svc["volumes"]:
        src = v.split(":")[0]
        if src.startswith(str(checkout)):
            assert src == str(co.generated_dir / "samba" / "smb.conf")


def test_compose_doubles_dollar_signs(checkout, tmp_path):
    init_host_for_tests(checkout)
    a = make_stack(checkout, "a", tmp_path)
    co = Checkout(checkout)
    host = dict(read_env(co.host_env), TZ="A$B")
    svc = samba_compose(co, [a], host, "h")["services"]["samba"]
    assert svc["environment"]["TZ"] == "A$$B"


def test_write_files_and_hash_follows_conf(checkout, tmp_path):
    init_host_for_tests(checkout)
    make_stack(checkout, "a", tmp_path)
    co = Checkout(checkout)
    path = write_samba_files(co)
    assert path == checkout / ".aiwr/samba/compose.json"
    first = json.loads(path.read_text())
    assert (checkout / ".aiwr/samba/smb.conf").is_file()
    assert first["secrets"]["smb_password"]["file"] == str(checkout / "secrets/smb_password")
    make_stack(checkout, "b", tmp_path)
    second = json.loads(write_samba_files(co).read_text())
    assert (first["services"]["samba"]["labels"]["aiwr.config-hash"]
            != second["services"]["samba"]["labels"]["aiwr.config-hash"])


def test_write_files_none_without_stacks_and_needs_init(checkout, tmp_path):
    from aiwrlib.ui import AiwrError
    with pytest.raises(AiwrError) as e:
        write_samba_files(Checkout(checkout))
    assert e.value.hint == "Run ./aiwr init first."
    init_host_for_tests(checkout)
    assert write_samba_files(Checkout(checkout)) is None


def test_up_and_down_include_samba_only_without_a_stack(checkout, tmp_path):
    init_host_for_tests(checkout)
    make_stack(checkout, "a", tmp_path)
    co = Checkout(checkout)
    sargv = samba_argv(co)
    calls = []
    assert run_verb(co, "up", "a", [], recorder(calls)) == 0
    assert calls[-1] == sargv + ["up", "-d", "--build", "--remove-orphans"]
    assert calls[-2][:4] == ["docker", "compose", "-p", "a"]
    calls.clear()
    run_verb(co, "down", "a", [], recorder(calls))
    assert len(calls) == 1 and calls[0][3] == "a"
    calls.clear()
    run_verb(co, "down", None, [], recorder(calls))
    assert calls[-1] == sargv + ["down"]


def test_samba_verb_mapping_and_no_stacks(checkout, tmp_path):
    init_host_for_tests(checkout)
    co = Checkout(checkout)
    calls = []
    assert samba_verb(co, "up", recorder(calls)) == 0 and not calls
    assert samba_verb(co, "ps", recorder(calls)) == 0 and not calls
    make_stack(checkout, "a", tmp_path)
    sargv = samba_argv(co)
    samba_verb(co, "build", recorder(calls))
    samba_verb(co, "logs", recorder(calls))
    assert [c[len(sargv):] for c in calls] == [
        ["build", "--pull", "--no-cache"], ["logs", "--tail=100"]]
    shutil.rmtree(checkout / "stacks/a")
    calls.clear()
    samba_verb(co, "up", recorder(calls))
    assert [c[len(sargv):] for c in calls] == [["down"]]


@pytest.mark.usefixtures("docker")
def test_samba_container_serves_each_stack_as_its_uid(checkout, tmp_path):
    init_host_for_tests(checkout)
    make_stack(checkout, "a", tmp_path)
    make_stack(checkout, "b", tmp_path)
    co = Checkout(checkout)
    for name, uid in [("a", 2001), ("b", 2002)]:
        f = checkout / "stacks" / name / "stack.env"
        lines = [l for l in f.read_text().splitlines()
                 if not l.startswith(("WORKSPACE_UID=", "WORKSPACE_GID="))]
        f.write_text("\n".join(lines + [f"WORKSPACE_UID={uid}", f"WORKSPACE_GID={uid}"]) + "\n")
        load_stack(co, name).workspace.chmod(0o777)
    workspaces = {n: load_stack(co, n).workspace for n in ("a", "b")}
    host = read_env(co.host_env)
    pw = (checkout / "secrets/smb_password").read_text().strip()
    proj = host["SMB_PROJECT"]

    def dx(*args):
        return subprocess.run(["docker", "exec", proj, *args],
                              capture_output=True, text=True)

    def smb(*args):
        return dx("smbclient", *args, "-U", f"aiwrtest%{pw}", "-m", "SMB3")

    def listing():
        """smbd needs a moment after the container starts."""
        for _ in range(20):
            out = smb("-L", "//127.0.0.1")
            if out.returncode == 0:
                break
            time.sleep(0.5)
        assert out.returncode == 0, out.stdout + out.stderr
        return out

    try:
        assert samba_verb(co, "up") == 0
        assert dx("testparm", "-s").returncode == 0
        assert shares(listing()) == {"a", "b"}
        for s, uid in [("a", 2001), ("b", 2002)]:
            put = smb(f"//127.0.0.1/{s}", "-c", "put /etc/hostname probe.txt")
            assert put.returncode == 0, put.stdout + put.stderr
            # Docker Desktop on macOS reports every bind-mounted file as uid 0,
            # so there the forced user's id is checked instead of the file's.
            probe = (["id", "-u", f"aiwr-{s}"] if sys.platform == "darwin"
                     else ["stat", "-c", "%u", f"/shares/{s}/probe.txt"])
            assert dx(*probe).stdout.strip() == str(uid)
            # Samba's own view of the file owner, which works on every host:
            # force user applies to what the login writes.
            acl = dx("smbcacls", f"//127.0.0.1/{s}", "probe.txt",
                     "-U", f"aiwrtest%{pw}", "-m", "SMB3")
            assert f"OWNER:Unix User\\aiwr-{s}\n" in acl.stdout, acl.stdout + acl.stderr
            assert (workspaces[s] / "probe.txt").is_file()
        shutil.rmtree(checkout / "stacks/b")
        assert samba_verb(co, "up") == 0
        assert shares(listing()) == {"a"}
    finally:
        samba_verb(co, "down")
