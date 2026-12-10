"""Helpers for importing Python modules from files."""

import importlib.machinery
import importlib.util
import sys
from types import ModuleType
from typing import cast

# Retain exports introduced by the earlier core imports layout.
# pylint: disable=unused-import
from CIME.core.bootstrap import fixup_sys_path as fixup_sys_path
from CIME.core.exceptions import expect as expect
from CIME.core.runner import import_and_run_sub_or_cmd as import_and_run_sub_or_cmd

# pylint: enable=unused-import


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
