"""Logging setup utilities used by CIME command-line tools."""

import argparse
import logging
import os
import sys
from typing import Optional


class IndentFormatter(logging.Formatter):
    """Prefix each log record's message with an indent."""

    def __init__(
        self, indent: str, fmt: Optional[str] = None, datefmt: Optional[str] = None
    ) -> None:
        logging.Formatter.__init__(self, fmt, datefmt)
        self._indent = indent

    def format(self, record: logging.LogRecord) -> str:
        """Format the record, prefixing its message in place."""
        record.msg = "{}{}".format(self._indent, record.msg)
        out = logging.Formatter.format(self, record)
        return out


def set_logger_indent(indent: str) -> None:
    """Replace root handlers with an indented stderr handler."""
    root_log = logging.getLogger()
    root_log.handlers = []
    formatter = IndentFormatter(indent)

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    root_log.addHandler(handler)


def setup_standard_logging_options(parser: argparse.ArgumentParser) -> None:
    """Add the standard logging options to an argument parser."""
    group = parser.add_argument_group("Logging options")

    helpfile = os.path.join(os.getcwd(), os.path.basename("{}.log".format(sys.argv[0])))

    group.add_argument(
        "-d",
        "--debug",
        action="store_true",
        help="Print debug information (very verbose) to file {}".format(helpfile),
    )

    group.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Add additional context (time and file) to log messages",
    )

    group.add_argument(
        "-s",
        "--silent",
        action="store_true",
        help="Print only warnings and error messages",
    )


class _LessThanFilter(logging.Filter):
    def __init__(self, exclusive_maximum: int, name: str = "") -> None:
        super(_LessThanFilter, self).__init__(name)
        self.max_level = exclusive_maximum

    # Keep the original integer result for callers of this legacy filter.
    def filter(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, record: logging.LogRecord
    ) -> int:
        # non-zero return means we log this message
        return 1 if record.levelno < self.max_level else 0


def configure_logging(verbose: bool, debug: bool, silent: bool, **_: object) -> None:
    """Configure root logging for CIME's standard command-line options."""
    root_logger = logging.getLogger()

    verbose_formatter = logging.Formatter(
        fmt="%(asctime)s %(name)-12s %(levelname)-8s %(message)s", datefmt="%m-%d %H:%M"
    )

    # Change info to go to stdout. This handle applies to INFO exclusively
    stdout_stream_handler = logging.StreamHandler(stream=sys.stdout)
    stdout_stream_handler.setLevel(logging.INFO)
    stdout_stream_handler.addFilter(_LessThanFilter(logging.WARNING))

    # Change warnings and above to stderr
    stderr_stream_handler = logging.StreamHandler(stream=sys.stderr)
    stderr_stream_handler.setLevel(logging.WARNING)

    if verbose:
        stdout_stream_handler.setFormatter(verbose_formatter)
        stderr_stream_handler.setFormatter(verbose_formatter)

    root_logger.addHandler(stdout_stream_handler)
    root_logger.addHandler(stderr_stream_handler)

    if debug:
        log_file = "{}.log".format(os.path.basename(sys.argv[0]))
        debug_log_handler = logging.FileHandler(log_file, mode="w")
        debug_log_handler.setFormatter(verbose_formatter)
        debug_log_handler.setLevel(logging.DEBUG)
        root_logger.addHandler(debug_log_handler)
        root_logger.setLevel(logging.DEBUG)
    elif silent:
        root_logger.setLevel(logging.WARN)
    else:
        root_logger.setLevel(logging.INFO)


def get_logging_options() -> str:
    """Return the root logging level's command-line option for subprocesses."""
    root_logger = logging.getLogger()

    if root_logger.level == logging.DEBUG:
        return "--debug"
    elif root_logger.level == logging.WARN:
        return "--silent"
    else:
        return ""
