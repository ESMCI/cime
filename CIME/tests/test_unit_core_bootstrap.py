"""Unit tests for CIME.core.bootstrap."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from CIME.core import bootstrap
from CIME.core.bootstrap import (
    _prepend_sys_path,
    _is_cimeroot,
    bootstrap_cime,
    check_minimum_python_version,
    find_cimeroot,
    get_tools_path,
)


def test_fixup_sys_path_reexport_is_core_function() -> None:
    from CIME import utils

    assert utils.fixup_sys_path is bootstrap.fixup_sys_path


def test_fixup_sys_path_uses_valid_cimeroot_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from CIME import utils

    # Context
    (tmp_path / "CIME").mkdir()
    monkeypatch.setenv("CIMEROOT", str(tmp_path))
    monkeypatch.setattr(sys, "path", ["existing"])

    # Act
    utils.fixup_sys_path("extra")

    # Assert
    assert sys.path == [
        str(tmp_path),
        str(tmp_path / "CIME" / "Tools"),
        "extra",
        "existing",
    ]
    assert os.environ["CIMEROOT"] == str(tmp_path)


def test_fixup_sys_path_preserves_legacy_order_and_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Context: the legacy function inserts rather than moving existing entries.
    root = str(tmp_path / "root")
    tools = str(tmp_path / "tools")
    extra = "relative/extra"
    monkeypatch.setattr(bootstrap, "find_cimeroot", lambda: root)
    monkeypatch.setattr(bootstrap, "get_tools_path", lambda: tools)
    monkeypatch.setattr(sys, "path", ["other", extra, root, tools])
    monkeypatch.setenv("CIMEROOT", "unchanged")

    # Act
    bootstrap.fixup_sys_path(extra)

    # Assert
    assert sys.path == [root, tools, extra, "other", extra, root, tools]
    assert os.environ["CIMEROOT"] == "unchanged"


@pytest.mark.parametrize(
    ("initial", "extra_paths", "expected"),
    [
        ([], ("extra",), ["root", "tools", "extra"]),
        (["root", "tools", "extra"], ("extra",), ["root", "tools", "extra"]),
        (
            ["extra", "tools", "root"],
            ("extra",),
            ["root", "tools", "extra", "tools", "root"],
        ),
        (
            ["other", "extra", "root", "tools"],
            ("extra", "extra"),
            ["root", "tools", "extra", "other", "extra", "root", "tools"],
        ),
    ],
)
def test_fixup_sys_path_legacy_insertion_cases(
    monkeypatch: pytest.MonkeyPatch,
    initial: list[str],
    extra_paths: tuple[str, ...],
    expected: list[str],
) -> None:
    # Context
    monkeypatch.setattr(bootstrap, "find_cimeroot", lambda: "root")
    monkeypatch.setattr(bootstrap, "get_tools_path", lambda: "tools")
    monkeypatch.setattr(sys, "path", initial[:])

    # Act
    bootstrap.fixup_sys_path(*extra_paths)

    # Assert
    assert sys.path == expected


def test_fixup_sys_path_invalid_cimeroot_falls_back_to_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Context
    monkeypatch.setattr(sys, "path", ["existing"])
    monkeypatch.setenv("CIMEROOT", str(tmp_path / "missing"))
    root = Path(bootstrap.__file__).resolve().parents[2]

    # Act
    bootstrap.fixup_sys_path("extra")

    # Assert
    assert sys.path == [str(root), str(root / "CIME" / "Tools"), "extra", "existing"]
    assert os.environ["CIMEROOT"] == str(tmp_path / "missing")


def test_fixup_sys_path_resolves_tools_after_inserting_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Context
    monkeypatch.setattr(sys, "path", ["existing"])
    monkeypatch.setattr(bootstrap, "find_cimeroot", lambda: "root")

    def fail_resolving_tools() -> str:
        assert sys.path == ["root", "existing"]
        raise RuntimeError("tools unavailable")

    monkeypatch.setattr(bootstrap, "get_tools_path", fail_resolving_tools)

    # Act / Assert
    with pytest.raises(RuntimeError, match="tools unavailable"):
        bootstrap.fixup_sys_path("extra")
    assert sys.path == ["root", "existing"]


def test_fixup_sys_path_preserves_late_resolver_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Context: root resolution may replace the Tools resolver.
    monkeypatch.setattr(sys, "path", [])
    monkeypatch.setattr(bootstrap, "get_tools_path", lambda: "old_tools")

    def resolve_root() -> str:
        monkeypatch.setattr(bootstrap, "get_tools_path", lambda: "new_tools")
        return "root"

    monkeypatch.setattr(bootstrap, "find_cimeroot", resolve_root)

    # Act
    bootstrap.fixup_sys_path()

    # Assert
    assert sys.path == ["root", "new_tools"]


@pytest.mark.parametrize(
    "script",
    [
        "scripts/create_newcase",
        "scripts/create_test",
        "scripts/create_clone",
        "scripts/query_config",
        "scripts/query_testlists",
        "CIME/scripts/configure",
        "CIME/Tools/testreporter.py",
        "CIME/Tools/generate_cylc_workflow.py",
        "CIME/Tools/xmlconvertors/config_pes_converter.py",
        "CIME/Tools/xmlconvertors/grid_xml_converter.py",
    ],
)
def test_entrypoint_help_from_outside_checkout(script: str, tmp_path: Path) -> None:
    # Context
    root = Path(bootstrap.__file__).resolve().parents[2]
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["CIMEROOT"] = str(tmp_path / "stale")

    # Act
    result = subprocess.run(
        [sys.executable, str(root / script), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()


def test_launcher_help_through_symlink(tmp_path: Path) -> None:
    # Context
    root = Path(bootstrap.__file__).resolve().parents[2]
    launcher = tmp_path / "query_config"
    launcher.symlink_to(root / "scripts" / "query_config")
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["CIMEROOT"] = str(tmp_path / "stale")

    # Act
    result = subprocess.run(
        [sys.executable, str(launcher), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()


@pytest.mark.parametrize(
    "script",
    [
        "CIME/Tools/testreporter.py",
        "CIME/Tools/generate_cylc_workflow.py",
        "CIME/Tools/xmlconvertors/config_pes_converter.py",
        "CIME/Tools/xmlconvertors/grid_xml_converter.py",
    ],
)
def test_tool_symlink_with_external_pythonpath(script: str, tmp_path: Path) -> None:
    # Context: these tools historically derive their inserted path from the link.
    root = Path(bootstrap.__file__).resolve().parents[2]
    launcher = tmp_path / Path(script).name
    launcher.symlink_to(root / script)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)

    # Act
    result = subprocess.run(
        [sys.executable, str(launcher), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    # Assert
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()


def test_model_test_config_has_import_precedence(tmp_path: Path) -> None:
    # Context
    root = Path(bootstrap.__file__).resolve().parents[2]
    fake_root = tmp_path / "cime"
    fake_root.mkdir()
    config = tmp_path / "cime_config"
    config.mkdir()
    (config / "tests.py").write_text('_TESTS = {"model_suite": {}}\n')
    conflict = tmp_path / "conflict"
    conflict.mkdir()
    (conflict / "tests.py").write_text('_TESTS = {"wrong_suite": {}}\n')
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(conflict), str(root)))
    code = (
        "import CIME.utils\n"
        f"CIME.utils.get_cime_root = lambda: {str(fake_root)!r}\n"
        "import CIME.get_tests\n"
        "assert 'model_suite' in CIME.get_tests._ALL_TESTS\n"
        "assert 'wrong_suite' not in CIME.get_tests._ALL_TESTS\n"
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


class TestFindCimeroot:
    def test_explicit_dir(self, tmp_path):
        """find_cimeroot accepts an explicit directory with a CIME/ subdir."""
        (tmp_path / "CIME").mkdir()
        root = find_cimeroot(str(tmp_path))
        assert root == str(tmp_path.resolve())

    def test_explicit_dir_invalid(self, tmp_path):
        with pytest.raises(RuntimeError, match="not a valid CIMEROOT"):
            find_cimeroot(str(tmp_path))

    def test_env_var(self, tmp_path, monkeypatch):
        (tmp_path / "CIME").mkdir()
        monkeypatch.setenv("CIMEROOT", str(tmp_path))
        root = find_cimeroot()
        assert root == str(tmp_path.resolve())

    def test_walks_up_from_file_without_env(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("CIMEROOT", raising=False)

        root = find_cimeroot()

        assert root == str(Path(bootstrap.__file__).resolve().parents[2])


class TestIsCimeroot:
    def test_valid(self, tmp_path):
        (tmp_path / "CIME").mkdir()
        assert _is_cimeroot(str(tmp_path)) is True

    def test_invalid(self, tmp_path):
        assert _is_cimeroot(str(tmp_path)) is False


class TestBootstrapCime:
    def setup_method(self):
        self._orig_path = sys.path[:]
        self._orig_env = os.environ.get("CIMEROOT")

    def teardown_method(self):
        sys.path[:] = self._orig_path
        if self._orig_env is not None:
            os.environ["CIMEROOT"] = self._orig_env
        else:
            os.environ.pop("CIMEROOT", None)

    def test_bootstrap_sets_sys_path(self, tmp_path):
        (tmp_path / "CIME" / "Tools").mkdir(parents=True)
        root = bootstrap_cime(cimeroot=str(tmp_path))
        assert root == str(tmp_path.resolve())
        assert str(tmp_path.resolve()) in sys.path
        tools = os.path.join(str(tmp_path.resolve()), "CIME", "Tools")
        assert tools in sys.path

    def test_bootstrap_sets_env(self, tmp_path):
        (tmp_path / "CIME" / "Tools").mkdir(parents=True)
        bootstrap_cime(cimeroot=str(tmp_path))
        assert os.environ["CIMEROOT"] == str(tmp_path.resolve())

    def test_bootstrap_no_env(self, tmp_path):
        (tmp_path / "CIME" / "Tools").mkdir(parents=True)
        os.environ.pop("CIMEROOT", None)
        bootstrap_cime(cimeroot=str(tmp_path), set_env=False)
        assert "CIMEROOT" not in os.environ

    def test_extra_paths(self, tmp_path):
        (tmp_path / "CIME" / "Tools").mkdir(parents=True)
        extra = tmp_path / "extras"
        extra.mkdir()
        bootstrap_cime(cimeroot=str(tmp_path), extra_paths=[str(extra)])
        assert str(extra.resolve()) in sys.path

    def test_no_duplicate_paths(self, tmp_path):
        (tmp_path / "CIME" / "Tools").mkdir(parents=True)
        bootstrap_cime(cimeroot=str(tmp_path))
        bootstrap_cime(cimeroot=str(tmp_path))
        root_str = str(tmp_path.resolve())
        assert sys.path.count(root_str) == 1


class TestPrependSysPath:
    def setup_method(self):
        self._orig_path = sys.path[:]

    def teardown_method(self):
        sys.path[:] = self._orig_path

    def test_inserts_in_order(self, tmp_path):
        a = str(tmp_path / "a")
        b = str(tmp_path / "b")

        # Context
        existing = [p for p in sys.path if p not in (a, b)]

        # Act
        _prepend_sys_path([a, b])

        # Assert
        assert sys.path[0] == a
        assert sys.path[1] == b
        for p in existing:
            assert p in sys.path

    def test_moves_existing_entry(self, tmp_path):
        p = str(tmp_path / "x")

        # Context
        sys.path.append(p)
        existing = [x for x in sys.path if x != p]

        # Act
        _prepend_sys_path([p])

        # Assert
        assert sys.path[0] == p
        assert sys.path.count(p) == 1
        for x in existing:
            assert x in sys.path

    def test_duplicate_in_input_uses_first_occurrence_position(self, tmp_path):
        # sys.path = [A, B, C]; paths = [C, D, C]
        # C appears twice in paths; first-occurrence wins so the effective
        # list is [C, D].  C must land at index 0, D at index 1.
        A = str(tmp_path / "A")
        B = str(tmp_path / "B")
        C = str(tmp_path / "C")
        D = str(tmp_path / "D")

        # Context
        sys.path[:] = [A, B, C]

        # Act
        _prepend_sys_path([C, D, C])

        # Assert
        assert sys.path[0] == C
        assert sys.path[1] == D
        assert sys.path.count(C) == 1
        assert sys.path.count(D) == 1
        assert A in sys.path
        assert B in sys.path

    def test_duplicate_in_input_warns(self, tmp_path):
        # Duplicate paths in the input list should raise a UserWarning so
        # callers are alerted that import precedence may be affected.
        C = str(tmp_path / "C")
        D = str(tmp_path / "D")

        # Context
        sys.path[:] = []

        # Act / Assert
        with pytest.warns(UserWarning, match="Duplicate paths"):
            _prepend_sys_path([C, D, C])


class TestGetToolsPath:
    def test_returns_tools_dir(self, tmp_path):
        (tmp_path / "CIME" / "Tools").mkdir(parents=True)
        tools = get_tools_path(cimeroot=str(tmp_path))
        assert tools == os.path.join(str(tmp_path), "CIME", "Tools")


class TestCheckMinimumPythonVersion:
    def test_passes_current_version(self):
        # Current Python is >= 3.9 (required by CIME)
        check_minimum_python_version(3, 9)

    def test_fails_future_version(self):
        with pytest.raises(RuntimeError, match="required"):
            check_minimum_python_version(99, 0)

    def test_warn_only(self, capsys):
        check_minimum_python_version(99, 0, warn_only=True)
        captured = capsys.readouterr()
        assert "recommended" in captured.err
