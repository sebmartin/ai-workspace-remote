import re

from aiwrlib.cli import main
from aiwrlib.envfile import read_env
from conftest import snapshot


def test_init_host_writes_host_env_and_password(checkout):
    assert main(["init", "--set", "SMB_USER=alice", "--set", "SMB_BIND_IP=127.0.0.1",
                 "--set", "TZ=UTC"], checkout=checkout) == 0
    env = read_env(checkout / "host.env")
    assert env == {"SMB_USER": "alice", "SMB_BIND_IP": "127.0.0.1", "TZ": "UTC",
                   "SMB_PORT": "445", "SMB_PROJECT": "aiwr-samba"}
    pw = checkout / "secrets" / "smb_password"
    assert re.fullmatch(r"[A-Za-z0-9]{24}", pw.read_text())
    assert oct(pw.stat().st_mode & 0o777) == "0o600"
    assert oct((checkout / "secrets").stat().st_mode & 0o777) == "0o700"


def test_init_host_keeps_existing_password_and_is_idempotent(checkout):
    (checkout / "secrets").mkdir(mode=0o700); pw = checkout / "secrets" / "smb_password"
    pw.write_text("old-one"); pw.chmod(0o600)
    args = ["init", "--set", "SMB_USER=alice", "--set", "SMB_BIND_IP=0.0.0.0", "--set", "TZ=UTC"]
    main(args, checkout=checkout); before = snapshot(checkout / "host.env", pw)
    main(["init"], checkout=checkout)
    assert pw.read_text() == "old-one" and snapshot(checkout / "host.env", pw) == before


def test_init_host_rejects_bad_smb_user(checkout):
    assert main(["init", "--set", "SMB_USER=Bad User"], checkout=checkout) == 1


def test_init_host_takes_port_and_project_from_answers(checkout):
    assert main(["init", "--set", "SMB_USER=alice", "--set", "SMB_BIND_IP=127.0.0.1",
                 "--set", "TZ=UTC", "--set", "SMB_PORT=1234", "--set", "SMB_PROJECT=x"],
                checkout=checkout) == 0
    env = read_env(checkout / "host.env")
    assert env["SMB_PORT"] == "1234" and env["SMB_PROJECT"] == "x"
    main(["init"], checkout=checkout)
    assert read_env(checkout / "host.env")["SMB_PORT"] == "1234"
