#!/usr/bin/env python3

"""
This module contains unit tests of FakeCase from configure
This is seperate from FakeCase that's under CIME/tests
"""

import os
import unittest

from CIME.BuildTools.configure import FakeCase
from CIME.core.exceptions import CIMEError
from CIME.utils import get_model, get_src_root


class TestFakeCase(unittest.TestCase):
    def setUp(self):
        self.compiler = "intel"
        self.mpilib = "mpich"
        self.debug = "FALSE"
        self.comp_interface = "nuopc"
        self.model = get_model()
        self.srcroot = get_src_root()

    def create_fake_case(
        self, compiler, mpilib, debug, comp_interface, threading=False, gpu_type="none"
    ):

        pio_version = 2
        fake_case = FakeCase(
            compiler,
            mpilib,
            debug,
            comp_interface,
            threading=threading,
            gpu_type=gpu_type,
        )

        # Verify
        self.assertEqual(compiler, fake_case.get_value("COMPILER"))
        self.assertEqual(mpilib, fake_case.get_value("MPILIB"))
        self.assertEqual(debug, fake_case.get_value("DEBUG"))
        self.assertEqual(comp_interface, fake_case.get_value("COMP_INTERFACE"))
        self.assertEqual(gpu_type, fake_case.get_value("GPU_TYPE"))
        self.assertEqual(pio_version, fake_case.get_value("PIO_VERSION"))
        self.assertEqual(self.model, fake_case.get_value("MODEL"))
        self.assertEqual(self.srcroot, fake_case.get_value("SRCROOT"))
        self.assertEqual(threading, fake_case.get_build_threaded())

        return fake_case

    def test_create_simple(self):
        fake_case = self.create_fake_case(
            self.compiler, self.mpilib, self.debug, self.comp_interface
        )

    def test_get_bad_setting(self):
        fake_case = self.create_fake_case(
            self.compiler, self.mpilib, self.debug, self.comp_interface
        )

        with self.assertRaisesRegex(
            CIMEError, "ERROR: FakeCase does not support getting value of 'ZZTOP'"
        ):
            fake_case.get_value("ZZTOP")

    def test_get_value_comp_stubs(self):
        fake_case = self.create_fake_case(
            self.compiler, self.mpilib, self.debug, self.comp_interface
        )

        expected = {
            "COMP_ATM": "satm",
            "COMP_LND": "slnd",
            "COMP_ICE": "sice",
            "COMP_OCN": "socn",
            "COMP_ROF": "srof",
            "COMP_GLC": "sglc",
            "COMP_WAV": "swav",
            "COMP_ESP": "sesp",
            "COMP_IAC": "siac",
        }
        for varname, stub in expected.items():
            with self.subTest(varname=varname):
                self.assertEqual(fake_case.get_value(varname), stub)

    def test_get_value_comp_unsupported(self):
        # A fake case is set up to return things like satm for COMP_ATM. Make sure that
        # this only includes things it should include, and not all COMP_* values, by
        # testing for something that should *not* be included in this mapping: COMP_CPL.
        fake_case = self.create_fake_case(
            self.compiler, self.mpilib, self.debug, self.comp_interface
        )

        with self.assertRaisesRegex(
            CIMEError, "ERROR: FakeCase does not support getting value of 'COMP_CPL'"
        ):
            fake_case.get_value("COMP_CPL")

    def test_get_value_comp_stub_overridden(self):
        # A fake case is set up to return things like satm for COMP_ATM. Make sure that we
        # can still override these defaults.
        fake_case = self.create_fake_case(
            self.compiler, self.mpilib, self.debug, self.comp_interface
        )

        fake_case.set_value("COMP_ATM", "cam")

        self.assertEqual(fake_case.get_value("COMP_ATM"), "cam")

    def test_get_case_root(self):
        fake_case = self.create_fake_case(
            self.compiler, self.mpilib, self.debug, self.comp_interface
        )

        caseroot = os.path.join(self.srcroot, "newcase")
        fake_case.set_value("CASEROOT", caseroot)
        self.assertEqual(fake_case.get_case_root(), caseroot)


if __name__ == "__main__":
    unittest.main()
