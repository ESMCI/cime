.. _python-api-migration:

Python API migration guide
==========================

This guide helps developers update model and component code when adopting CIME
changes. Entries are grouped by the revision containing the changes and by
subsystem. Compare the CIME revision currently used by your model with the
revision you are adopting, and consult the intervening entries. Changes under
``Unreleased`` are not yet associated with a release tag.

Each entry describes the affected API, compatibility status, and migration
steps. For each merged change, record its immutable commit or first containing
release so models pinned between releases can identify applicable entries.
Track model-specific adoption and validation separately from this guide.

Unreleased (master)
-------------------

Module loading and command-line arguments
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

**Compatibility:** The existing ``CIME.utils`` imports remain available. No
downstream change is required when adopting this revision.

To use the new locations for dynamic module loading and deprecated argument
actions, replace imports as follows::

    # Before
    from CIME.utils import deprecate_action, import_from_file

    # After
    from CIME.core.argparse import deprecate_action
    from CIME.core.imports import import_from_file

Logging
~~~~~~~

**Compatibility:** The existing ``CIME.utils`` imports remain available. No
downstream change is required when adopting this revision.

The following logging utilities are available from ``CIME.core.logging``:
``IndentFormatter``, ``set_logger_indent``, ``setup_standard_logging_options``,
``configure_logging``, and ``get_logging_options``. For example::

    # Before
    from CIME.utils import configure_logging, get_logging_options

    # After
    from CIME.core.logging import configure_logging, get_logging_options

When testing code that patches these utilities, patch the name where the code
under test looks it up. Implementation dependencies also move: for example,
``configure_logging`` now looks up ``_LessThanFilter`` in
``CIME.core.logging``, even when called through ``CIME.utils``. Existing patch
targets may need to change without changing the caller's import.

Error handling
~~~~~~~~~~~~~~

**Compatibility:** ``CIME.utils.expect`` remains available as an alias of
``CIME.core.exceptions.expect``. Both imports preserve the legacy debugger
behavior: on failure, enter the debugger when the ``CIME.utils`` logger has
DEBUG enabled. No downstream change is required.

To use the new import path::

    # Before
    from CIME.utils import expect

    # After
    from CIME.core.exceptions import expect

Bootstrap and path setup
~~~~~~~~~~~~~~~~~~~~~~~~

**Compatibility:** ``CIME.core.config.bootstrap`` has been removed. Code
using that module must update its imports to ``CIME.core.bootstrap``::

    # Before
    from CIME.core.config.bootstrap import bootstrap_cime

    # After
    from CIME.core.bootstrap import bootstrap_cime

``CIME.utils.fixup_sys_path`` remains available as an alias of
``CIME.core.bootstrap.fixup_sys_path``. It now honors a valid ``CIMEROOT``
environment variable when selecting the root and Tools paths; previously it
always used the checkout containing ``CIME.utils``. If ``CIMEROOT`` is unset
or does not contain a ``CIME`` directory, it falls back to the checkout
containing the bootstrap module. The function does not modify ``CIMEROOT``.
Code that patches the legacy path resolvers for this function must instead
patch the names looked up in ``CIME.core.bootstrap``.

Standalone entrypoints retain their initial ``sys.path`` insertions because
``CIME.core.bootstrap`` cannot be imported until CIME is already discoverable.
The bootstrap module is not a drop-in replacement for the existing standalone
script setup.

For a standalone script, one option is to require ``CIMEROOT`` to point to a
CIME checkout and add it to ``sys.path`` before importing the bootstrap module::

    import os
    import sys
    from pathlib import Path

    cimeroot = Path(os.environ["CIMEROOT"]).resolve()
    if not (cimeroot / "CIME").is_dir():
        raise RuntimeError(f"Not a CIME checkout: {cimeroot}")
    sys.path.insert(0, str(cimeroot))

    from CIME.core.bootstrap import bootstrap_cime

    bootstrap_cime(cimeroot=str(cimeroot))

Set ``CIMEROOT`` to the directory containing the ``CIME`` package before
running the script. This example assumes CIME has not already been imported;
changing ``sys.path`` does not replace modules already loaded from another
checkout. ``bootstrap_cime`` places the resolved root and ``CIME/Tools`` at the
front of ``sys.path`` and sets ``CIMEROOT`` by default. Pass ``set_env=False``
to leave the environment unchanged. Unlike ``standard_script_setup``, it does
not perform Python version checks or configure output buffering.

Code supporting revisions both before and after this move needs a
revision-aware import strategy; neither module path exists in both revisions.
