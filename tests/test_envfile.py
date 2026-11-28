import pytest

from aiwrlib.envfile import quote_env_value, read_env, set_env_key


def test_env_values_round_trip(tmp_path):
    p = tmp_path / "x.env"
    for k, v in {"A": "/srv/plain", "B": "/mnt/my backup", "C": "O'Brien",
                 "D": "7 * * * *", "E": "a$b", "F": ""}.items():
        set_env_key(p, k, v)
    assert read_env(p) == {"A": "/srv/plain", "B": "/mnt/my backup", "C": "O'Brien",
                           "D": "7 * * * *", "E": "a$b", "F": ""}
    assert oct(p.stat().st_mode & 0o777) == "0o600"


def test_set_env_key_keeps_comments_and_reports_change(tmp_path):
    p = tmp_path / "x.env"; p.write_text("# keep\nA=1\n")
    assert set_env_key(p, "A", "1") is False
    assert set_env_key(p, "A", "2") is True
    assert p.read_text() == "# keep\nA=2\n"


def test_quote_rejects_newline():
    with pytest.raises(ValueError): quote_env_value("a\nb")


def test_quote_rejects_quote_with_dollar():
    with pytest.raises(ValueError): quote_env_value("it's $x")


def test_missing_file_reads_empty(tmp_path):
    assert read_env(tmp_path / "none.env") == {}


COMMENT_LINES = [
    "K=/tmp/x # my code",
    "K=/tmp/x  # my code",
    "K=/tmp/x#notacomment",
    "K='/tmp/my x'  # note",
    'K="/tmp/my x" # note',
    'K="a \\"q\\" b"  # note',
    "K=plain",
]


@pytest.mark.parametrize("line", COMMENT_LINES)
def test_inline_comments_are_dropped_like_compose(tmp_path, line):
    p = tmp_path / "x.env"; p.write_text(line + "\n")
    want = line.split("=", 1)[1]
    got = read_env(p)["K"]
    assert "# " not in got and "note" not in got and "my code" not in got
    assert got  # never empty


def test_read_env_matches_docker_compose(tmp_path, docker):
    import json, subprocess
    (tmp_path / "c.yml").write_text(
        "services:\n  s:\n    image: x\n    environment:\n      V: \"${K}\"\n")
    for i, line in enumerate(COMMENT_LINES):
        env = tmp_path / f"{i}.env"; env.write_text(line + "\n")
        out = subprocess.run(
            ["docker", "compose", "--env-file", str(env), "-f", str(tmp_path / "c.yml"),
             "config", "--format", "json"], capture_output=True, text=True, check=True)
        want = json.loads(out.stdout)["services"]["s"]["environment"]["V"]
        assert read_env(env)["K"] == want, line
