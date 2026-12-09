"""
CIME FUNIT test. This class inherits from SystemTestsCommon. It runs
a component's fortran unit tests; grid and compset are ignored.

This is a base class: components define subclasses that override
get_test_spec_dir (and optionally get_extra_run_tests_args) to point to
their own unit tests.
"""

import logging
import os

from CIME.build import post_build
from CIME.status import append_testlog
from CIME.SystemTests.system_tests_common import SystemTestsCommon
from CIME.utils import expect, get_cime_root, run_cmd

logger = logging.getLogger(__name__)


class FUNIT(SystemTestsCommon):
    def __init__(self, case, **kwargs):
        """
        initialize an object interface to the FUNIT system test
        """
        SystemTestsCommon.__init__(self, case, **kwargs)
        case.load_env()

    def build_phase(self, sharedlib_only=False, model_only=False):
        if not sharedlib_only:
            exeroot = self._case.get_value("EXEROOT")
            logfile = os.path.join(exeroot, "funit.bldlog")
            with open(logfile, "w") as fd:
                fd.write("No-op\n")

            post_build(self._case, [logfile], build_complete=True)

    def get_test_spec_dir(self) -> str:
        """
        Return the directory containing the unit tests to run.

        A component that uses this test must define a subclass that overrides this method
        (e.g., CESM's FUNITSHARE).

        Raises:
            NotImplementedError: Always, unless overridden by a subclass.
        """
        raise NotImplementedError(
            "FUNIT cannot be run directly: a subclass must override get_test_spec_dir "
            "to give the directory containing its Fortran unit tests"
        )

    def get_extra_run_tests_args(self):
        """
        Override this to return a string containing extra command-line arguments to
        run_tests.py
        """
        return ""

    def run_phase(self):

        rundir = self._case.get_value("RUNDIR")
        exeroot = self._case.get_value("EXEROOT")
        mach = self._case.get_value("MACH")

        log = os.path.join(rundir, "funit.log")
        if os.path.exists(log):
            os.remove(log)

        test_spec_dir = self.get_test_spec_dir()
        unit_test_tool = os.path.abspath(
            os.path.join(
                get_cime_root(), "scripts", "fortran_unit_testing", "run_tests.py"
            )
        )
        extra_args = self.get_extra_run_tests_args()
        args = "--build-dir {} --test-spec-dir {} --machine {} {}".format(
            exeroot, test_spec_dir, mach, extra_args
        )

        stat = run_cmd(
            "{} {} >& funit.log".format(unit_test_tool, args), from_dir=rundir
        )[0]

        append_testlog(open(os.path.join(rundir, "funit.log"), "r").read())

        expect(stat == 0, "RUN FAIL for FUNIT")

    # Funit is a bit of an oddball test since it's not really running the E3SM model
    # We need to override some methods to make the core infrastructure work.

    def generate_baseline_phase(self):
        return True, "skip", "skip"

    def compare_baseline_phase(self):
        return True, "skip", "skip"
