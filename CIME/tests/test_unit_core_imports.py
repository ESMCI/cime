"""Unit tests for CIME.core.imports."""

import logging
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Iterator, Optional, get_args, get_origin, get_type_hints

import pytest

from CIME import utils
from CIME.core import imports
from CIME.core.exceptions import CIMEError


def test_import_from_file_legacy_export() -> None:
    """The legacy import refers to the core implementation."""
    assert utils.import_from_file is imports.import_from_file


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


@pytest.fixture
def component_name(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Isolate the temporary component module and sys.path changes."""
    name = "cime_test_runner_component"
    module_name = f"{name}_cime_py"
    assert module_name not in sys.modules
    monkeypatch.setattr(sys, "path", sys.path[:])
    yield name
    sys.modules.pop(module_name, None)


def test_import_and_run_sub_or_cmd_legacy_export() -> None:
    assert utils.import_and_run_sub_or_cmd is imports.import_and_run_sub_or_cmd


def test_import_and_run_sub_or_cmd_command_argument_annotation() -> None:
    # Context / Act
    annotation = get_type_hints(imports.import_and_run_sub_or_cmd)["cmdargs"]
    alternatives = get_args(annotation)

    # Assert: the legacy fallback accepts a string or a list, not any sequence.
    assert str in alternatives
    assert [get_origin(item) for item in alternatives if item is not str] == [list]


@pytest.mark.parametrize("first", ["CIME.utils", "CIME.core.imports"])
def test_core_and_legacy_import_in_either_order(first: str, tmp_path: Path) -> None:
    # Context
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    code = (
        "import importlib\n"
        f"importlib.import_module({first!r})\n"
        "from CIME import utils\n"
        "from CIME.core import imports\n"
        "assert utils.import_and_run_sub_or_cmd is imports.import_and_run_sub_or_cmd\n"
    )

    # Act
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    # Assert
    assert result.returncode == 0, result.stderr


def test_core_dispatch_loads_utils_before_component_path(tmp_path: Path) -> None:
    # Context: a component must not shadow a dependency needed by utils.
    root = Path(__file__).resolve().parents[2]
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "configparser.py").write_text(
        "raise RuntimeError('component shadowed configparser')\n"
    )
    cmd = tmp_path / "buildnml"
    cmd.write_text("def buildnml():\n    print('fallback succeeded')\n")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    code = (
        "import sys\n"
        "from CIME.core.imports import import_and_run_sub_or_cmd\n"
        "assert 'CIME.utils' not in sys.modules\n"
        "sys.modules.pop('configparser', None)\n"
        f"import_and_run_sub_or_cmd({str(cmd)!r}, '', 'buildnml', (), "
        f"{str(component_dir)!r}, 'missing_component_for_shadow_test')\n"
    )

    # Act
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    assert "fallback succeeded" in result.stdout


def test_component_function_runs_and_retains_path_changes(
    tmp_path: Path, component_name: str
) -> None:
    # Context
    module = tmp_path / f"{component_name}_cime_py.py"
    module.write_text(
        "from pathlib import Path\n"
        "def buildnml(output, value):\n"
        "    Path(output).write_text(value)\n"
    )
    output = tmp_path / "output"
    original_path = sys.path

    # Act
    imports.import_and_run_sub_or_cmd(
        str(tmp_path / "missing"),
        "unused",
        "buildnml",
        (str(output), "executed"),
        str(tmp_path),
        component_name,
    )

    # Assert
    assert output.read_text() == "executed"
    assert sys.path is original_path
    assert str(tmp_path) in sys.path


@pytest.mark.parametrize("raises", [False, True])
def test_component_sys_path_rebinding_retains_legacy_behavior(
    tmp_path: Path, component_name: str, raises: bool
) -> None:
    # Context: the legacy function saves the original list, not a copy.
    module = tmp_path / f"{component_name}_cime_py.py"
    body = "    raise ValueError('component failed')\n" if raises else "    return\n"
    module.write_text(
        "import sys\n"
        "def buildnml():\n"
        "    sys.path = ['component-replacement']\n" + body
    )
    original_path = sys.path
    args = (
        str(tmp_path / "buildnml"),
        "",
        "buildnml",
        (),
        str(tmp_path),
        component_name,
    )

    # Act / Assert
    if raises:
        with pytest.raises(ValueError, match="component failed"):
            imports.import_and_run_sub_or_cmd(*args)
        assert sys.path == ["component-replacement"]
    else:
        imports.import_and_run_sub_or_cmd(*args)
        assert sys.path is original_path
        assert str(tmp_path) in sys.path


@pytest.mark.parametrize(
    "contents",
    [
        None,
        "pass\n",
        "def buildnml(*args):\n    raise AttributeError('from component')\n",
        "def buildnml(*args):\n    raise ModuleNotFoundError('from component')\n",
    ],
)
def test_component_missing_or_lookup_errors_use_legacy_fallback(
    tmp_path: Path,
    component_name: str,
    monkeypatch: pytest.MonkeyPatch,
    contents: Optional[str],
) -> None:
    # Context
    if contents is not None:
        (tmp_path / f"{component_name}_cime_py.py").write_text(contents)
    cmd = tmp_path / "buildnml"
    cmd.touch()
    case = object()
    received: list[tuple[object, ...]] = []

    def fallback(*args: object) -> None:
        received.append(args)

    monkeypatch.setattr(utils, "run_sub_or_cmd", fallback)
    subargs = ("first", "second")

    # Act
    imports.import_and_run_sub_or_cmd(
        str(cmd),
        "arguments",
        "buildnml",
        subargs,
        str(tmp_path),
        component_name,
        logfile="build.log",
        case=case,
        from_dir="working",
        timeout=17,
    )

    # Assert
    assert received == [
        (str(cmd), "arguments", "buildnml", subargs, "build.log", case, "working", 17)
    ]


def test_missing_component_and_command_raises(
    tmp_path: Path, component_name: str
) -> None:
    # Context
    cmd = tmp_path / "missing"

    # Act / Assert
    with pytest.raises(CIMEError, match="Could not find buildnml file"):
        imports.import_and_run_sub_or_cmd(
            str(cmd), "", "buildnml", (), str(tmp_path), component_name
        )


def test_missing_component_runs_command_with_list_arguments(
    tmp_path: Path, component_name: str
) -> None:
    # Context: exercise the real legacy fallback rather than a patched one.
    cmd = tmp_path / "buildnml"
    cmd.write_text('#!/bin/sh\nprintf \'%s\\n\' "$2" "$3" > "$1"\n')
    cmd.chmod(0o700)
    output = tmp_path / "output"

    # Act
    imports.import_and_run_sub_or_cmd(
        str(cmd),
        [str(output), "first", "second"],
        "buildnml",
        (),
        str(tmp_path),
        component_name,
    )

    # Assert
    assert output.read_text() == "first\nsecond\n"


@pytest.mark.parametrize("with_logfile", [False, True])
def test_component_exception_propagates_or_is_logged(
    tmp_path: Path, component_name: str, with_logfile: bool
) -> None:
    # Context
    (tmp_path / f"{component_name}_cime_py.py").write_text(
        "def buildnml(*args):\n    raise ValueError('component failed')\n"
    )
    cmd = str(tmp_path / "buildnml")
    logfile = tmp_path / "build.log"

    # Act / Assert
    if with_logfile:
        with pytest.raises(CIMEError, match="FAILED, cat"):
            imports.import_and_run_sub_or_cmd(
                cmd,
                "",
                "buildnml",
                (),
                str(tmp_path),
                component_name,
                logfile=str(logfile),
            )
        assert logfile.read_text() == "component failed"
    else:
        with pytest.raises(ValueError, match="component failed"):
            imports.import_and_run_sub_or_cmd(
                cmd, "", "buildnml", (), str(tmp_path), component_name
            )
        assert not logfile.exists()


def test_fallback_error_suppresses_exception_chaining(
    tmp_path: Path, component_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Context
    cmd = tmp_path / "buildnml"
    cmd.touch()

    def fallback(*args: object) -> None:
        raise ValueError("fallback failed")

    monkeypatch.setattr(utils, "run_sub_or_cmd", fallback)

    # Act / Assert
    with pytest.raises(ValueError, match="fallback failed") as caught:
        imports.import_and_run_sub_or_cmd(
            str(cmd), "", "buildnml", (), str(tmp_path), component_name
        )
    assert caught.value.__suppress_context__ is True


def test_missing_component_logs_through_legacy_logger(
    tmp_path: Path,
    component_name: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Context
    cmd = tmp_path / "buildnml"
    cmd.touch()
    monkeypatch.setattr(utils, "run_sub_or_cmd", lambda *args: None)

    # Act
    with caplog.at_level(logging.DEBUG, logger="CIME.utils"):
        imports.import_and_run_sub_or_cmd(
            str(cmd), "", "buildnml", (), str(tmp_path), component_name
        )

    # Assert
    assert f"Could not import module '{component_name}_cime_py'" in caplog.text
