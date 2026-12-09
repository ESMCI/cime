#!/usr/bin/env python3

import os
import shutil
import sys

from CIME import utils
from CIME.tests import base


class TestUnitTest(base.BaseTestCase):
    @classmethod
    def setUpClass(cls):
        cls._do_teardown = []
        cls._testroot = os.path.join(cls.TEST_ROOT, "TestUnitTests")
        cls._testdirs = []

    def setUp(self):
        super().setUp()

        self._driver = utils.get_cime_default_driver()

    def _run_unit_test_tool(self, test_dir: str, test_spec_dir: str) -> None:
        """Run run_tests.py, skipping the calling test if pFUnit is unavailable.

        Whether pFUnit is available is decided by run_tests.py itself, which loads the
        machine environment and evaluates the CMake macros to find PFUNIT_PATH.

        Args:
            test_dir: Build directory to pass to run_tests.py.
            test_spec_dir: Test specification directory to pass to run_tests.py.
        """
        unit_test_tool = os.path.abspath(
            os.path.join(
                utils.get_cime_root(), "scripts", "fortran_unit_testing", "run_tests.py"
            )
        )
        args = f"--build-dir {test_dir} --test-spec-dir {test_spec_dir} --machine {self._machine} --compiler {self._compiler} --comp-interface {self._driver}"
        stat, output, errput = utils.run_cmd(f"{unit_test_tool} {args}")

        # run_tests.py's find_pfunit raises errors starting with this text when
        # PFUNIT_PATH is unset or does not exist; keep the two in sync.
        if stat != 0 and "PFUNIT_PATH not found" in f"{output}\n{errput}":
            self.skipTest(
                f"Skipping TestUnitTest - PFUNIT_PATH not found for compiler {self._compiler} on this machine"
            )

        self.assertEqual(
            stat,
            0,
            msg=f"Command failed: {unit_test_tool} {args}\nOutput:\n{output}\nErrors:\n{errput}",
        )

    def test_a_unit_test(self):
        cls = self.__class__
        test_dir = os.path.join(cls._testroot, "unit_tester_test")
        cls._testdirs.append(test_dir)
        os.makedirs(test_dir)
        test_spec_dir = os.path.join(
            utils.get_cime_root(),
            "scripts",
            "fortran_unit_testing",
            "Examples",
            "interpolate_1d",
            "tests",
        )
        self._run_unit_test_tool(test_dir, test_spec_dir)
        cls._do_teardown.append(test_dir)

    def test_b_cime_f90_unit_tests(self):
        cls = self.__class__
        if self.FAST_ONLY:
            self.skipTest("Skipping slow test")

        test_dir = os.path.join(cls._testroot, "driver_f90_tests")
        cls._testdirs.append(test_dir)
        os.makedirs(test_dir)
        self._run_unit_test_tool(test_dir, utils.get_cime_root())
        cls._do_teardown.append(test_dir)

    @classmethod
    def tearDownClass(cls):
        do_teardown = (
            len(cls._do_teardown) > 0
            and sys.exc_info() == (None, None, None)
            and not cls.NO_TEARDOWN
        )

        teardown_root = True
        for tfile in cls._testdirs:
            if tfile not in cls._do_teardown:
                print("Detected failed test or user request no teardown")
                print("Leaving case directory : %s" % tfile)
                teardown_root = False
            elif do_teardown:
                shutil.rmtree(tfile)

        if teardown_root and do_teardown:
            shutil.rmtree(cls._testroot)
