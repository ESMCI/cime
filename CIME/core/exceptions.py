"""
Typed exception hierarchy for CIME.

CIMEError inherits from both SystemExit and Exception so that:
- Tracebacks are suppressed in normal usage (SystemExit behavior)
- Exceptions are still catchable (Exception behavior)
- Users can run with --debug to see full tracebacks

All CIME-specific exceptions should inherit from CIMEError.
"""

import logging
import sys
import warnings
from typing import Type


class CIMEError(SystemExit, Exception):
    """Base exception for all CIME errors.

    Inherits from SystemExit to suppress tracebacks in normal usage,
    and from Exception to remain catchable.
    """


def expect(
    condition: object,
    error_msg: object,
    exc_type: Type[BaseException] = CIMEError,
    error_prefix: str = "ERROR:",
) -> None:
    """Raise a user-facing error when a condition is false.

    Args:
        condition: Value to test for truth.
        error_msg: Message to include in the exception.
        exc_type: Exception class to raise.
        error_prefix: Prefix prepended to the message.

    Examples:
        >>> expect(True, "error1")
        >>> expect(False, "error2") # doctest: +IGNORE_EXCEPTION_DETAIL
        Traceback (most recent call last):
            ...
        CIMEError: ERROR: error2

    Raises:
        BaseException: The supplied exception type when the condition is false.
    """
    warnings.filterwarnings("ignore")
    if not condition:
        # Honor the legacy logger even if a caller has replaced it, without
        # importing utils and creating a circular dependency.
        utils = sys.modules.get("CIME.utils")
        logger = getattr(utils, "logger", logging.getLogger("CIME.utils"))
        if logger.isEnabledFor(logging.DEBUG):
            import pdb

            pdb.set_trace()  # pylint: disable=forgotten-debug-statement
        msg = f"{error_prefix} {error_msg}"
        raise exc_type(msg)


class ConfigurationError(CIMEError):
    """Invalid or missing configuration (XML files, env vars, etc.)."""


class BuildError(CIMEError):
    """Failure during model build."""


class SubmitError(CIMEError):
    """Failure during job submission."""


class SystemTestError(CIMEError):
    """Failure in a CIME system test."""


class LockingError(CIMEError):
    """Case locking or unlocking failure."""


class CimeTimeoutError(CIMEError):
    """Timeout errors."""


class ExternalCommandError(CIMEError):
    """An external command (subprocess) failed.

    Modeled after subprocess.CalledProcessError for consistency.

    Attributes:
        returncode: Exit code of the command.
        cmd: The command that was run (string or list).
        output: Standard output captured from the command, if any.
        stderr: Standard error captured from the command, if any.
    """

    def __init__(
        self,
        message: str,
        returncode: int = 1,
        cmd: str = "",
        output: str = "",
        stderr: str = "",
        # Deprecated: use cmd instead
        command: str = "",
    ):
        super().__init__(message)
        self.returncode = returncode
        # Support both 'cmd' (preferred) and 'command' (deprecated) for compatibility
        self.cmd = cmd or command
        self.output = output
        self.stderr = stderr

    @property
    def command(self) -> str:
        """Deprecated: Use cmd instead."""
        return self.cmd


class RetryableExternalCommandError(ExternalCommandError):
    """An external command failed but may succeed on retry (transient error)."""


class InputError(CIMEError):
    """Invalid user input (bad arguments, missing required values)."""
