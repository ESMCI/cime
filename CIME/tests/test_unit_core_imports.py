"""Unit tests for CIME.core.imports."""

import sys
from pathlib import Path
from types import ModuleType
from typing import Optional

import pytest

from CIME import utils
from CIME.core import bootstrap, exceptions, imports


def test_import_from_file_legacy_export() -> None:
    """The legacy import refers to the core implementation."""
    assert utils.import_from_file is imports.import_from_file


def test_core_imports_retains_dependency_exports() -> None:
    """The core imports module keeps its historical helper exports."""
    assert imports.fixup_sys_path is bootstrap.fixup_sys_path
    assert imports.expect is exceptions.expect


def test_import_from_file_registers_before_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loaded module can find itself during execution."""
    name = "cime_test_import_from_file.py"
    path = tmp_path / "module.py"
    path.write_text(
        "import sys\nregistered = sys.modules[__name__]\nvalue = 42\n"
        "def test():\n    return 'value'\n"
    )
    monkeypatch.setitem(sys.modules, name, ModuleType(name))

    module = imports.import_from_file(name, str(path))

    assert module.__name__ == name
    assert module.__file__ == str(path)
    assert module.registered is module
    assert module.value == 42
    assert module.test() == "value"
    assert sys.modules[name] is module


def test_import_from_file_reloads_extensionless_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Successive component imports replace the existing module."""
    name = "cime_test_component_import"
    first_path = tmp_path / "first" / "buildnml"
    second_path = tmp_path / "second" / "buildnml"
    first_path.parent.mkdir()
    second_path.parent.mkdir()
    first_path.write_text("value = 'first'\n")
    second_path.write_text("value = 'second'\n")
    monkeypatch.setitem(sys.modules, name, ModuleType(name))

    first = imports.import_from_file(name, str(first_path))
    second = imports.import_from_file(name, str(second_path))

    assert first.value == "first"
    assert second.value == "second"
    assert first is not second
    assert sys.modules[name] is second


@pytest.mark.parametrize(
    ("contents", "error"),
    [
        (None, FileNotFoundError),
        ("def invalid(:\n", SyntaxError),
        ("raise ValueError('failure')\n", ValueError),
    ],
)
def test_import_from_file_failure_preserves_registered_module(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    contents: Optional[str],
    error: type[Exception],
) -> None:
    """Failures propagate and leave the new module registered as before."""
    name = "cime_test_import_from_file_failure"
    path = tmp_path / "module.py"
    if contents is not None:
        path.write_text(contents)
    previous = ModuleType(name)
    monkeypatch.setitem(sys.modules, name, previous)
    with pytest.raises(error):
        imports.import_from_file(name, str(path))

    assert name in sys.modules
    assert sys.modules[name] is not previous
    assert sys.modules[name].__name__ == name
