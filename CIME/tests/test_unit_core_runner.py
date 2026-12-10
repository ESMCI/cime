"""Unit tests for CIME.core.runner."""

import logging
import os
import subprocess
import sys
from itertools import permutations
from pathlib import Path
from typing import Iterator, Optional, get_args, get_origin, get_type_hints

import pytest

from CIME import utils
from CIME.core import imports, runner
from CIME.core.exceptions import CIMEError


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
    assert utils.import_and_run_sub_or_cmd is runner.import_and_run_sub_or_cmd
    assert imports.import_and_run_sub_or_cmd is runner.import_and_run_sub_or_cmd


def test_import_and_run_sub_or_cmd_command_argument_annotation() -> None:
    # Context / Act
    annotation = get_type_hints(runner.import_and_run_sub_or_cmd)["cmdargs"]
    alternatives = get_args(annotation)

    # Assert: the legacy fallback accepts a string or a list, not any sequence.
    assert str in alternatives
    assert [get_origin(item) for item in alternatives if item is not str] == [list]


@pytest.mark.parametrize("parameter", ["logfile", "from_dir"])
def test_import_and_run_sub_or_cmd_path_argument_annotation(parameter: str) -> None:
    # Context / Act: stdlib type-hint introspection is a dynamic boundary.
    annotation = get_type_hints(runner.import_and_run_sub_or_cmd)[parameter]
    alternatives = get_args(annotation)

    # Assert
    assert str in alternatives
    assert type(None) in alternatives
    assert any(get_origin(item) is os.PathLike for item in alternatives)


@pytest.mark.parametrize(
    "order", list(permutations(("CIME.core.runner", "CIME.core.imports", "CIME.utils")))
)
def test_core_and_legacy_import_in_each_order(
    order: tuple[str, str, str], tmp_path: Path
) -> None:
    # Context
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    code = (
        "import importlib\n"
        f"for name in {order!r}:\n"
        "    importlib.import_module(name)\n"
        "from CIME import utils\n"
        "from CIME.core import imports, runner\n"
        "from CIME.core.runner import import_and_run_sub_or_cmd\n"
        "assert runner.import_and_run_sub_or_cmd is import_and_run_sub_or_cmd\n"
        "assert imports.import_and_run_sub_or_cmd is import_and_run_sub_or_cmd\n"
        "assert utils.import_and_run_sub_or_cmd is import_and_run_sub_or_cmd\n"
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
        "from CIME.core.runner import import_and_run_sub_or_cmd\n"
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
    runner.import_and_run_sub_or_cmd(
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
            runner.import_and_run_sub_or_cmd(*args)
        assert sys.path == ["component-replacement"]
    else:
        runner.import_and_run_sub_or_cmd(*args)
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
    runner.import_and_run_sub_or_cmd(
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


def test_missing_component_forwards_path_arguments_to_legacy_fallback(
    tmp_path: Path, component_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Context
    cmd = tmp_path / "buildnml"
    cmd.touch()
    logfile = tmp_path / "build.log"
    from_dir = tmp_path / "working"
    received: list[tuple[object, ...]] = []

    def fallback(*args: object) -> None:
        received.append(args)

    monkeypatch.setattr(utils, "run_sub_or_cmd", fallback)

    # Act
    runner.import_and_run_sub_or_cmd(
        str(cmd),
        "arguments",
        "buildnml",
        (),
        str(tmp_path),
        component_name,
        logfile=logfile,
        from_dir=from_dir,
    )

    # Assert: retain the original path objects through the legacy patch point.
    assert len(received) == 1
    assert received[0][4] is logfile
    assert received[0][6] is from_dir


def test_missing_component_and_command_raises(
    tmp_path: Path, component_name: str
) -> None:
    # Context
    cmd = tmp_path / "missing"

    # Act / Assert
    with pytest.raises(CIMEError, match="Could not find buildnml file"):
        runner.import_and_run_sub_or_cmd(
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
    runner.import_and_run_sub_or_cmd(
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
            runner.import_and_run_sub_or_cmd(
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
            runner.import_and_run_sub_or_cmd(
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
        runner.import_and_run_sub_or_cmd(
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
        runner.import_and_run_sub_or_cmd(
            str(cmd), "", "buildnml", (), str(tmp_path), component_name
        )

    # Assert
    assert f"Could not import module '{component_name}_cime_py'" in caplog.text
