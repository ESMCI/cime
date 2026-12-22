"""Unit tests for CIME.core.logging."""

import argparse
import io
import logging
import sys
from pathlib import Path
from typing import Iterator

import pytest

from CIME import utils
from CIME.core import logging as core_logging


@pytest.fixture
def isolated_root_logger() -> Iterator[logging.Logger]:
    """Restore pytest's handlers and root level after testing logging setup."""
    root = logging.getLogger()
    original_handlers = root.handlers[:]
    original_level = root.level
    root.handlers = []
    try:
        yield root
    finally:
        for handler in root.handlers:
            if handler not in original_handlers:
                handler.close()
        root.handlers = original_handlers
        root.setLevel(original_level)


def test_logging_legacy_exports() -> None:
    assert utils.IndentFormatter is core_logging.IndentFormatter
    assert utils.set_logger_indent is core_logging.set_logger_indent
    assert (
        utils.setup_standard_logging_options
        is core_logging.setup_standard_logging_options
    )
    assert utils.configure_logging is core_logging.configure_logging
    assert utils.get_logging_options is core_logging.get_logging_options


def test_indent_formatter_and_root_handler_replacement(
    isolated_root_logger: logging.Logger, monkeypatch: pytest.MonkeyPatch
) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    old_handler = logging.NullHandler()
    isolated_root_logger.addHandler(old_handler)
    isolated_root_logger.setLevel(logging.WARNING)

    core_logging.set_logger_indent("--")
    record = logging.LogRecord(
        "test", logging.WARNING, __file__, 1, "hello %s", ("x",), None
    )
    handler = isolated_root_logger.handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    assert handler.formatter is not None
    formatted = handler.formatter.format(record)

    assert len(isolated_root_logger.handlers) == 1
    assert isolated_root_logger.handlers[0] is not old_handler
    assert handler.stream is stream
    assert isolated_root_logger.level == logging.WARNING
    assert formatted == "--hello x"
    assert record.msg == "--hello %s"


def test_standard_logging_options_parser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["/bin/cime-tool"])
    parser = argparse.ArgumentParser()

    assert core_logging.setup_standard_logging_options(parser) is None

    args = parser.parse_args(["-d", "--silent", "--verbose"])
    assert args.debug and args.silent and args.verbose
    defaults = parser.parse_args([])
    assert not defaults.debug and not defaults.silent and not defaults.verbose
    debug_action = next(action for action in parser._actions if action.dest == "debug")
    assert debug_action.help is not None
    assert str(tmp_path / "cime-tool.log") in debug_action.help


@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("silent", [False, True])
def test_configure_logging_levels_and_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_root_logger: logging.Logger,
    verbose: bool,
    debug: bool,
    silent: bool,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["/bin/cime-tool"])
    stdout, stderr = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    existing = logging.NullHandler()
    isolated_root_logger.addHandler(existing)
    previous_handlers = isolated_root_logger.handlers[:]

    core_logging.configure_logging(verbose, debug, silent, extra_option=True)
    isolated_root_logger.debug("debug message")
    isolated_root_logger.info("info message")
    isolated_root_logger.warning("warning message")
    for handler in isolated_root_logger.handlers:
        handler.flush()

    expected_level = (
        logging.DEBUG if debug else logging.WARNING if silent else logging.INFO
    )
    assert isolated_root_logger.level == expected_level
    assert isolated_root_logger.handlers[: len(previous_handlers)] == previous_handlers
    assert len(isolated_root_logger.handlers) == len(previous_handlers) + (
        3 if debug else 2
    )
    assert ("info message" in stdout.getvalue()) == (debug or not silent)
    assert "warning message" in stderr.getvalue()
    assert "warning message" not in stdout.getvalue()
    assert ("root" in stderr.getvalue()) == verbose
    log_path = tmp_path / "cime-tool.log"
    assert log_path.exists() == debug
    if debug:
        assert "debug message" in log_path.read_text()


def test_configure_logging_accumulates_handlers(
    isolated_root_logger: logging.Logger,
) -> None:
    initial_count = len(isolated_root_logger.handlers)
    core_logging.configure_logging(False, False, False)
    core_logging.configure_logging(False, False, False)

    assert len(isolated_root_logger.handlers) == initial_count + 4


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (logging.DEBUG, "--debug"),
        (logging.WARNING, "--silent"),
        (logging.INFO, ""),
        (logging.ERROR, ""),
        (logging.NOTSET, ""),
    ],
)
def test_get_logging_options_root_level(
    isolated_root_logger: logging.Logger, level: int, expected: str
) -> None:
    isolated_root_logger.setLevel(level)

    result = core_logging.get_logging_options()

    assert result == expected
