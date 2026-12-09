"""Helpers for dispatching component scripts and commands."""

import importlib
import logging
import os
import sys
from collections.abc import Iterable
from typing import TYPE_CHECKING, Optional, TypeVar, Union, cast

from CIME.core.bootstrap import fixup_sys_path
from CIME.core.exceptions import expect

if TYPE_CHECKING:
    from CIME.case.case import Case

# Lists are invariant; a generic element type accepts lists of any argument type.
_CommandArg = TypeVar("_CommandArg")
_Path = Union[str, os.PathLike[str]]


def import_and_run_sub_or_cmd(
    cmd: str,
    cmdargs: Union[str, list[_CommandArg]],
    subname: str,
    subargs: Iterable[object],
    config_dir: str,
    compname: str,
    logfile: Optional[_Path] = None,
    case: Optional[object] = None,
    from_dir: Optional[_Path] = None,
    timeout: Optional[float] = None,
) -> None:
    """Run a component Python function or fall back to its legacy command.

    Missing-module and missing-attribute errors from either the import or the
    function call trigger the fallback. Other errors are logged when a logfile
    is provided and otherwise propagate. Path setup retains the legacy in-place
    ``sys.path`` changes, including when execution raises.

    Args:
        cmd: Path to the fallback command.
        cmdargs: A string or list of arguments forwarded to the fallback.
        subname: Name of the component Python function.
        subargs: Positional arguments passed to the function.
        config_dir: Component configuration directory added to ``sys.path``.
        compname: Component name used to locate its ``_cime_py`` module.
        logfile: Optional file for errors and fallback output.
        case: Optional case passed to the fallback.
        from_dir: Optional working directory for the fallback command.
        timeout: Optional fallback command timeout in seconds.
    """
    # Load legacy logging dependencies before adding component paths, as
    # importing utils afterwards could resolve its dependencies from those paths.
    # The local import also avoids an import-time cycle with the re-export.
    from CIME import utils  # pylint: disable=import-outside-toplevel

    sys_path_old = sys.path
    fixup_sys_path(config_dir)
    try:
        mod = importlib.import_module(f"{compname}_cime_py")
        getattr(mod, subname)(*subargs)
    except (ModuleNotFoundError, AttributeError) as error:
        expect(
            os.path.isfile(cmd),
            f"Could not find {subname} file for component {compname}",
        )

        if isinstance(error, ModuleNotFoundError) and utils.logger.isEnabledFor(
            logging.DEBUG
        ):
            utils.logger.info(
                "WARNING: Could not import module '{}_cime_py'".format(compname)
            )

        try:
            run_sub_or_cmd(
                cmd, cmdargs, subname, subargs, logfile, case, from_dir, timeout
            )
        except Exception as fallback_error:
            raise fallback_error from None
    except Exception:
        if logfile:
            with open(logfile, "a") as log_fd:
                log_fd.write(str(sys.exc_info()[1]))
            expect(False, "{} FAILED, cat {}".format(cmd, logfile))
        else:
            raise
    sys.path = sys_path_old


def run_sub_or_cmd(
    cmd: str,
    cmdargs: Union[str, list[_CommandArg]],
    subname: str,
    subargs: Iterable[object],
    logfile: Optional[_Path] = None,
    case: Optional[object] = None,
    from_dir: Optional[_Path] = None,
    timeout: Optional[float] = None,
) -> None:
    """Run a Python function from a script or fall back to a shell command.

    Python syntax or attribute errors trigger the shell fallback. The shell
    path flushes the optional case before execution and reloads it only after a
    successful command. Existing logfile and output-redirection behavior is
    preserved.

    Args:
        cmd: Path to the Python script or fallback command.
        cmdargs: A string or list of arguments for the fallback command.
        subname: Name of the Python function to invoke.
        subargs: Positional arguments passed to the function.
        logfile: Optional file for output and errors.
        case: Optional case-like object flushed before shell execution.
        from_dir: Optional working directory for the shell command.
        timeout: Optional command timeout in seconds.
    """
    # Legacy helpers remain in utils until the shell and logging moves. Import
    # them at call time to avoid an import-time cycle with the re-export.
    from CIME import utils  # pylint: disable=import-outside-toplevel

    if utils.file_contains_python_function(cmd, subname):
        do_run_cmd = False
    else:
        do_run_cmd = True

    if not do_run_cmd:
        utils.fixup_sys_path()

        try:
            mod = utils.import_from_file(subname, cmd)
            utils.logger.info("   Calling {}".format(cmd))
            # Careful: logfile code is not thread safe!
            if logfile:
                with open(logfile, "w") as log_fd:
                    with utils.redirect_logger(log_fd, subname):
                        with utils.redirect_stdout_stderr(log_fd):
                            getattr(mod, subname)(*subargs)
            else:
                getattr(mod, subname)(*subargs)

        except (SyntaxError, AttributeError) as _:
            pass  # Need to try to run as shell command

        except Exception:
            if logfile:
                with open(logfile, "a") as log_fd:
                    _ = log_fd.write(str(sys.exc_info()[1]))
                utils.expect(False, "{} FAILED, cat {}".format(cmd, logfile))
            else:
                raise

        else:
            return

    utils.logger.info("   Running {} ".format(cmd))
    if case is not None:
        # The public API historically accepts case-like objects; this cast
        # keeps that runtime behavior while describing the methods used here.
        cast("Case", case).flush()

    fullcmd = cmd
    if isinstance(cmdargs, list):
        for arg in cmdargs:
            fullcmd += " " + str(arg)
    else:
        fullcmd += " " + cmdargs

    if logfile:
        fullcmd += " >& {} ".format(logfile)

    stat, output, _ = utils.run_cmd(
        "{}".format(fullcmd), combine_output=True, from_dir=from_dir, timeout=timeout
    )
    if output:
        utils.logger.info(output)

    if stat != 0:
        if logfile:
            utils.expect(False, "{} FAILED, cat {}".format(fullcmd, logfile))
        else:
            utils.expect(False, "{} FAILED, see above".format(fullcmd))

    if case is not None:
        cast("Case", case).read_xml()
