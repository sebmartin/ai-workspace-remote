import pytest

from aiwrlib.layout import Checkout, Stack, check_src_mount, validate_name
from aiwrlib.ui import AiwrError


@pytest.mark.parametrize("name", ["personal", "work-2", "a"])
def test_valid_names(name): validate_name("stack", name)


@pytest.mark.parametrize("name", ["", "Personal", "-x", "a_b", "a" * 21, "x y", "a\n", "a" * 20 + "\n"])
def test_invalid_names(name):
    with pytest.raises(AiwrError): validate_name("stack", name)


@pytest.mark.parametrize("name", ["global", "homes", "printers"])
def test_samba_section_names_are_not_stack_names(name):
    with pytest.raises(AiwrError): validate_name("stack", name)
    validate_name("role", name)


def test_src_mount_containing_checkout_is_refused(tmp_path):
    co = Checkout(tmp_path / "src" / "aiwr"); co.root.mkdir(parents=True)
    with pytest.raises(AiwrError, match="contains this checkout"):
        check_src_mount(co, tmp_path / "src")
    check_src_mount(co, tmp_path / "other")  # no raise


def test_relative_path_in_stack_env_is_an_error(tmp_path):
    s = Stack("a", tmp_path, {"AIWR_ROOT": "~/x"})
    with pytest.raises(AiwrError, match="AIWR_ROOT"): s.root


def test_roles_lists_dirs_with_compose_yml(tmp_path):
    for r, f in [("b", "compose.yml"), ("a", "compose.yml"), ("c", "other")]:
        (tmp_path / "roles" / r).mkdir(parents=True)
        (tmp_path / "roles" / r / f).write_text("")
    assert Stack("s", tmp_path, {}).roles == ["a", "b"]
