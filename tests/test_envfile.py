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
