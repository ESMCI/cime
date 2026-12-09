"""Helpers for importing and invoking Python modules."""

import importlib
import importlib.machinery
import importlib.util
import logging
import os
import sys
from collections.abc import Iterable
from types import ModuleType
from typing import Optional, TypeVar, Union, cast

from CIME.core.bootstrap import fixup_sys_path
from CIME.core.exceptions import expect

# Lists are invariant; a generic element type accepts lists of any argument type.
_CommandArg = TypeVar("_CommandArg")


def import_from_file(name: str, file_path: str) -> ModuleType:
    """Load a Python source file as a named module.

    The module is registered before execution and remains registered if loading
    fails, matching the legacy ``CIME.utils`` behavior.

    Args:
        name: Name under which to register the module.
        file_path: Path to the Python source file.

    Returns:
        The loaded module.
    """
    loader = importlib.machinery.SourceFileLoader(name, file_path)

    # This concrete loader produces a spec containing that loader; cast at the
    # importlib typing boundary without changing the legacy failure behavior.
    spec = cast(
        importlib.machinery.ModuleSpec,
        importlib.util.spec_from_loader(loader.name, loader),
    )

    module = importlib.util.module_from_spec(spec)

    sys.modules[name] = module

    cast(importlib.machinery.SourceFileLoader, spec.loader).exec_module(module)

    return module


def import_and_run_sub_or_cmd(
    cmd: str,
    cmdargs: Union[str, list[_CommandArg]],
    subname: str,
    subargs: Iterable[object],
    config_dir: str,
    compname: str,
    logfile: Optional[str] = None,
    case: Optional[object] = None,
    from_dir: Optional[str] = None,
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
    # Load the legacy fallback before adding component paths, as importing
    # utils afterwards could resolve its dependencies from those paths.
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
            # Keep the legacy patch point while the fallback lives in utils.
            utils.run_sub_or_cmd(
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
