#!/usr/bin/env python3

import os
import shlex

from CIME.tests import base


class TestDocs(base.BaseTestCase):
    def test_lib_docs(self):
        cime_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

        ignore_patterns = [
            "/tests/",
            "core/logging.py",
            "mvk.py",
            "pgn.py",
            "tsc.py",
        ]

        for dirpath, _, filenames in os.walk(os.path.join(cime_root, "CIME")):
            for filepath in map(lambda x: os.path.join(dirpath, x), filenames):
                if not filepath.endswith(".py") or any(
                    [x in filepath for x in ignore_patterns]
                ):
                    continue

                # Loading the module explicitly avoids adding its directory to
                # sys.path, which would make CIME/core/logging.py shadow the
                # standard-library logging module.
                filepath_arg = shlex.quote(filepath)
                command = (
                    "python3 -c "
                    '"import doctest, importlib.util, os, sys; '
                    "path = sys.argv[1]; "
                    "module_name = os.path.splitext(os.path.basename(path))[0]; "
                    "spec = importlib.util.spec_from_file_location(module_name, path); "
                    "module = importlib.util.module_from_spec(spec); "
                    "spec.loader.exec_module(module); "
                    'raise SystemExit(doctest.testmod(module).failed)" '
                    f"{filepath_arg}"
                )
                self.run_cmd_assert_result(
                    f"PYTHONPATH={cime_root}:$PYTHONPATH {command} 2>&1",
                    from_dir=cime_root,
                )
