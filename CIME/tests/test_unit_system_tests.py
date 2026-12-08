#!/usr/bin/env python3

import ast
import os
import tempfile
import gzip
import re
from re import A
from unittest import mock
from pathlib import Path

import CIME.SystemTests
from CIME.config import Config
from CIME.hist_utils import NO_ORIGINAL
from CIME.SystemTests.system_tests_common import (
    SystemTestsCommon,
    _format_elapsed_model_time,
    _days_in_month,
)
from CIME.SystemTests.system_tests_compare_two import SystemTestsCompareTwo
from CIME.SystemTests.system_tests_compare_n import SystemTestsCompareN

CPLLOG = """
 tStamp_write: model date =   00010102       0 wall clock = 2023-09-19 19:39:42 avg dt =     0.33 dt =     0.33
 memory_write: model date =   00010102       0 memory =    1673.89 MB (highwater)        387.77 MB (usage)  (pe=    0 comps= cpl ATM LND ICE OCN GLC ROF WAV IAC ESP)
 tStamp_write: model date =   00010103       0 wall clock = 2023-09-19 19:39:42 avg dt =     0.33 dt =     0.33
 memory_write: model date =   00010103       0 memory =    1673.89 MB (highwater)        390.09 MB (usage)  (pe=    0 comps= cpl ATM LND ICE OCN GLC ROF WAV IAC ESP)
 tStamp_write: model date =   00010104       0 wall clock = 2023-09-19 19:39:42 avg dt =     0.33 dt =     0.33
 memory_write: model date =   00010104       0 memory =    1673.89 MB (highwater)        391.64 MB (usage)  (pe=    0 comps= cpl ATM LND ICE OCN GLC ROF WAV IAC ESP)
 tStamp_write: model date =   00010105       0 wall clock = 2023-09-19 19:39:43 avg dt =     0.33 dt =     0.33
 memory_write: model date =   00010105       0 memory =    1673.89 MB (highwater)        392.67 MB (usage)  (pe=    0 comps= cpl ATM LND ICE OCN GLC ROF WAV IAC ESP)
 tStamp_write: model date =   00010106       0 wall clock = 2023-09-19 19:39:43 avg dt =     0.33 dt =     0.33
 memory_write: model date =   00010106       0 memory =    1673.89 MB (highwater)        393.44 MB (usage)  (pe=    0 comps= cpl ATM LND ICE OCN GLC ROF WAV IAC ESP)

(seq_mct_drv): ===============          SUCCESSFUL TERMINATION OF CPL7-e3sm ===============
(seq_mct_drv): ===============        at YMD,TOD =   00010106       0       ===============
(seq_mct_drv): ===============  # simulated days (this run) =        5.000  ===============
(seq_mct_drv): ===============  compute time (hrs)          =        0.000  ===============
(seq_mct_drv): ===============  # simulated years / cmp-day =      719.635  ===============
(seq_mct_drv): ===============  pes min memory highwater  (MB)     851.957  ===============
(seq_mct_drv): ===============  pes max memory highwater  (MB)    1673.891  ===============
(seq_mct_drv): ===============  pes min memory last usage (MB)     182.742  ===============
(seq_mct_drv): ===============  pes max memory last usage (MB)     393.441  ===============
"""


def setup_generate_baseline_mock(tempdir):
    """Set up a mock case for generate_baseline_phase tests, returning (case, baseline_root)."""
    case, caseroot, baseline_root, run_dir = create_mock_case(
        tempdir, cpllog_data=CPLLOG
    )

    get_value_calls = [
        str(caseroot),
        "ERIO.ne30_g16.A.docker_gnu",
        "mct",
        None,
        str(run_dir),
        "case.std",
        str(baseline_root),
        "master/ERIO.ne30_g16.A.docker_gnu",
        "ERIO.ne30_g16.A.docker_gnu.G.20230919_193255_z9hg2w",
        "ERIO",
        "mct",
        str(run_dir),
        "ERIO",
        "ERIO.ne30_g16.A.docker_gnu",
        "master/ERIO.ne30_g16.A.docker_gnu",
        str(baseline_root),
        "master/ERIO.ne30_g16.A.docker_gnu",
        str(run_dir),
        "mct",
        "/tmp/components/cpl",
        str(run_dir),
        "mct",
        str(run_dir),
        "mct",
    ]

    if Config.instance().create_bless_log:
        get_value_calls.insert(14, Path.cwd().parent.as_posix())

    case.get_value.side_effect = get_value_calls

    return case, baseline_root


def create_mock_case(tempdir, idx=None, cpllog_data=None):
    if idx is None:
        idx = 0

    case = mock.MagicMock()

    caseroot = Path(tempdir, str(idx), "caseroot")
    baseline_root = caseroot.parent / "baselines"
    run_dir = caseroot / "run"
    run_dir.mkdir(parents=True, exist_ok=False)

    if cpllog_data is not None:
        cpllog = run_dir / "cpl.log.gz"

        with gzip.open(cpllog, "w") as fd:
            fd.write(cpllog_data.encode("utf-8"))

        case.get_latest_cpl_log.return_value = str(cpllog)

    hist_file = run_dir / "cpl.hi.2023-01-01.nc"
    hist_file.touch()

    case.get_env.return_value.get_latest_hist_files.return_value = [str(hist_file)]

    case.get_compset_components.return_value = []

    return case, caseroot, baseline_root, run_dir


def create_system_test(tempdir):
    """Create a SystemTestsCommon with a mock case, returning (test, case, baseline_root)."""
    case, caseroot, baseline_root, _ = create_mock_case(tempdir)

    case.get_value.side_effect = [
        str(caseroot),
        "SMS.f19_g16.S.docker_gnu",
        "mct",
        None,
    ]

    common = SystemTestsCommon(case)

    case.get_value.side_effect = {"CASEBASEID": "SMS.f19_g16.S.docker_gnu"}.get

    return common, case, baseline_root


def find_set_value_calls_in_init(path):
    """Return ``(class, lineno)`` for each ``set_value`` call inside an ``__init__``."""
    tree = ast.parse(Path(path).read_text())
    hits = []

    for cls in (node for node in tree.body if isinstance(node, ast.ClassDef)):
        for init in (
            node
            for node in cls.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        ):
            for node in ast.walk(init):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "set_value"
                ):
                    hits.append((cls.name, node.lineno))

    return hits


def test_system_tests_init_does_not_call_set_value():
    # Context: bless_test_results instantiates system tests on read-only
    # cases, so __init__ must not modify the case
    system_tests_dir = Path(CIME.SystemTests.__file__).parent

    # Act
    offenders = {
        path.name: hits
        for path in sorted(system_tests_dir.glob("*.py"))
        if (hits := find_set_value_calls_in_init(path))
    }

    # Assert
    assert offenders == {}


class TestUnitSystemTests:
    @mock.patch("CIME.SystemTests.system_tests_common.generate_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.compare_baseline")
    def test_bless_baseline_phase_already_resolved(
        self, compare_baseline, generate_baseline
    ):
        with tempfile.TemporaryDirectory() as tempdir:
            # Context
            common, case, baseline_root = create_system_test(tempdir)
            baseline_dir = str(baseline_root / "master" / "SMS.f19_g16.S.docker_gnu")

            # Mocks
            compare_baseline.return_value = (True, "")

            # Act
            success, reason = common.bless_baseline_phase(str(baseline_root), "master")

            # Assert
            assert success
            assert reason is None
            compare_baseline.assert_called_once_with(
                case, baseline_dir=baseline_dir, outfile_suffix=None
            )
            generate_baseline.assert_not_called()

    @mock.patch("CIME.SystemTests.system_tests_common.generate_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.compare_baseline")
    def test_bless_baseline_phase_diff(self, compare_baseline, generate_baseline):
        with tempfile.TemporaryDirectory() as tempdir:
            # Context
            common, case, baseline_root = create_system_test(tempdir)
            baseline_dir = str(baseline_root / "master" / "SMS.f19_g16.S.docker_gnu")

            # Mocks
            compare_baseline.return_value = (False, "DIFF")
            generate_baseline.return_value = (True, "generated")

            # Act
            success, reason = common.bless_baseline_phase(str(baseline_root), "master")

            # Assert
            assert success
            assert reason is None
            generate_baseline.assert_called_once_with(case, baseline_dir=baseline_dir)

    @mock.patch("CIME.SystemTests.system_tests_common.generate_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.compare_baseline")
    def test_bless_baseline_phase_generate_fail(
        self, compare_baseline, generate_baseline
    ):
        with tempfile.TemporaryDirectory() as tempdir:
            # Context
            common, _, baseline_root = create_system_test(tempdir)
            baseline_dir = str(baseline_root / "master" / "SMS.f19_g16.S.docker_gnu")

            # Mocks
            compare_baseline.return_value = (False, "DIFF")
            generate_baseline.return_value = (False, "no permission")

            # Act
            success, reason = common.bless_baseline_phase(str(baseline_root), "master")

            # Assert
            assert not success
            assert reason == "Generate baseline failed: no permission"

    @mock.patch("CIME.SystemTests.system_tests_common.generate_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.compare_baseline")
    def test_bless_baseline_phase_removes_stale_files(
        self, compare_baseline, generate_baseline
    ):
        with tempfile.TemporaryDirectory() as tempdir:
            # Context
            common, _, baseline_root = create_system_test(tempdir)
            baseline_dir = baseline_root / "master" / "SMS.f19_g16.S.docker_gnu"
            baseline_dir.mkdir(parents=True)
            stale = baseline_dir / "cpl.hi.stale.nc"
            stale.touch()
            kept = baseline_dir / "cpl.hi.kept.nc"
            kept.touch()
            comments = (
                f"    File 'cpl.hi.kept.nc' did not match\n"
                f"    File 'cpl.hi.stale.nc' {NO_ORIGINAL} in '/tmp/run' with suffix 'None'\n"
            )

            # Mocks
            compare_baseline.return_value = (False, comments)
            generate_baseline.return_value = (True, "")

            # Act
            success, _ = common.bless_baseline_phase(str(baseline_root), "master")

            # Assert
            assert success
            assert not stale.exists()
            assert kept.exists()
            generate_baseline.assert_called_once()

    @mock.patch("CIME.SystemTests.system_tests_common.load_coupler_customization")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    @mock.patch("CIME.SystemTests.system_tests_common.perf_get_memory_list")
    @mock.patch("CIME.SystemTests.system_tests_common.get_latest_cpl_logs")
    def test_check_for_memleak_runtime_error(
        self,
        get_latest_cpl_logs,
        perf_get_memory_list,
        append_testlog,
        load_coupler_customization,
    ):
        load_coupler_customization.return_value.perf_check_for_memory_leak.side_effect = (
            AttributeError
        )

        perf_get_memory_list.side_effect = RuntimeError

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            rundir = caseroot / "run"
            rundir.mkdir(parents=True, exist_ok=False)

            cpllog = rundir / "cpl.log.gz"

            get_latest_cpl_logs.return_value = [
                str(cpllog),
            ]

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                "rpointer.cpl",
                0.01,
            )

            common = SystemTestsCommon(case)

            common._test_status = mock.MagicMock()

            common._phase_modifying_call("MEMLEAK", common._check_for_memleak)

            common._test_status.set_status.assert_any_call(
                "MEMLEAK", "PASS", comments=""
            )

            append_testlog.assert_any_call(
                "insufficient data for memleak test", str(caseroot)
            )

    @mock.patch("CIME.SystemTests.system_tests_common.load_coupler_customization")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    @mock.patch("CIME.SystemTests.system_tests_common.perf_get_memory_list")
    @mock.patch("CIME.SystemTests.system_tests_common.get_latest_cpl_logs")
    def test_check_for_memleak_not_enough_samples(
        self,
        get_latest_cpl_logs,
        perf_get_memory_list,
        append_testlog,
        load_coupler_customization,
    ):
        load_coupler_customization.return_value.perf_check_for_memory_leak.side_effect = (
            AttributeError
        )

        perf_get_memory_list.return_value = [
            (10102, 1000.0),  # year 1, Jan 2
            (10104, 0),  # year 1, Jan 4  (originalmem=0 → insufficient data)
        ]

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            rundir = caseroot / "run"
            rundir.mkdir(parents=True, exist_ok=False)

            cpllog = rundir / "cpl.log.gz"

            get_latest_cpl_logs.return_value = [
                str(cpllog),
            ]

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                None,
                0.01,
            )

            common = SystemTestsCommon(case)

            common._test_status = mock.MagicMock()

            common._phase_modifying_call("MEMLEAK", common._check_for_memleak)

            common._test_status.set_status.assert_any_call(
                "MEMLEAK", "PASS", comments=""
            )

            append_testlog.assert_any_call(
                "data for memleak test is insufficient", str(caseroot)
            )

    @mock.patch("CIME.SystemTests.system_tests_common.load_coupler_customization")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    @mock.patch("CIME.SystemTests.system_tests_common.perf_get_memory_list")
    @mock.patch("CIME.SystemTests.system_tests_common.get_latest_cpl_logs")
    def test_check_for_memleak_found(
        self,
        get_latest_cpl_logs,
        perf_get_memory_list,
        append_testlog,
        load_coupler_customization,
    ):
        load_coupler_customization.return_value.perf_check_for_memory_leak.side_effect = (
            AttributeError
        )

        perf_get_memory_list.return_value = [
            (10102, 1000.0),  # year 1, Jan 2  – skipped (init sample)
            (10104, 2000.0),  # year 1, Jan 4  – originalmem
            (10106, 3000.0),  # year 1, Jan 6
            (10108, 3000.0),  # year 1, Jan 8  – finalmem  (memdiff = 0.5 > tol)
        ]

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            rundir = caseroot / "run"
            rundir.mkdir(parents=True, exist_ok=False)

            cpllog = rundir / "cpl.log.gz"

            get_latest_cpl_logs.return_value = [
                str(cpllog),
            ]

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                None,
                0.01,
                "GREGORIAN",  # CALENDAR, consumed only when a leak is found
            )

            common = SystemTestsCommon(case)

            common._test_status = mock.MagicMock()

            common._phase_modifying_call("MEMLEAK", common._check_for_memleak)

            expected_comment = "memleak detected, memory went from 2000.000000 to 3000.000000 in 4 days"

            common._test_status.set_status.assert_any_call(
                "MEMLEAK", "FAIL", comments=""
            )

            append_testlog.assert_any_call(expected_comment, str(caseroot))

    @mock.patch("CIME.SystemTests.system_tests_common.load_coupler_customization")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    @mock.patch("CIME.SystemTests.system_tests_common.perf_get_memory_list")
    @mock.patch("CIME.SystemTests.system_tests_common.get_latest_cpl_logs")
    def test_check_for_memleak(
        self,
        get_latest_cpl_logs,
        perf_get_memory_list,
        append_testlog,
        load_coupler_customization,
    ):
        load_coupler_customization.return_value.perf_check_for_memory_leak.side_effect = (
            AttributeError
        )

        perf_get_memory_list.return_value = [
            (10102, 3040.0),  # year 1, Jan 2  – skipped (init sample)
            (10104, 3002.0),  # year 1, Jan 4  – originalmem
            (10106, 3030.0),  # year 1, Jan 6
            (10108, 3008.0),  # year 1, Jan 8  – finalmem  (memdiff ≈ 0.002 < tol)
        ]

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            rundir = caseroot / "run"
            rundir.mkdir(parents=True, exist_ok=False)

            cpllog = rundir / "cpl.log.gz"

            get_latest_cpl_logs.return_value = [
                str(cpllog),
            ]

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                None,
                0.01,
            )

            common = SystemTestsCommon(case)

            common._test_status = mock.MagicMock()

            common._phase_modifying_call("MEMLEAK", common._check_for_memleak)

            common._test_status.set_status.assert_any_call(
                "MEMLEAK", "PASS", comments=""
            )

            append_testlog.assert_not_called()

    @mock.patch("CIME.SystemTests.system_tests_common.perf_compare_throughput_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    def test_compare_throughput(self, append_testlog, perf_compare_throughput_baseline):
        perf_compare_throughput_baseline.return_value = (
            True,
            "TPUTCOMP: Computation time changed by 2.00% relative to baseline",
        )

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(Path(tempdir) / "caseroot"),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                None,
            )

            common = SystemTestsCommon(case)

            common._phase_modifying_call("TPUTCOMP", common._compare_throughput)

        assert common._test_status.get_overall_test_status() == ("PASS", None)

        append_testlog.assert_any_call(
            "TPUTCOMP: Computation time changed by 2.00% relative to baseline",
            str(caseroot),
        )

    @mock.patch("CIME.SystemTests.system_tests_common.perf_compare_throughput_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    def test_compare_throughput_error_diff(
        self, append_testlog, perf_compare_throughput_baseline
    ):
        perf_compare_throughput_baseline.return_value = (None, "Error diff value")

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(Path(tempdir) / "caseroot"),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                "rpointer.cpl.0001-01-01",
            )

            common = SystemTestsCommon(case)

            common._phase_modifying_call("TPUTCOMP", common._compare_throughput)

        assert common._test_status.get_overall_test_status() == ("PASS", None)

        append_testlog.assert_any_call("Error diff value", str(caseroot))

    @mock.patch("CIME.SystemTests.system_tests_common.perf_compare_throughput_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    def test_compare_throughput_fail(
        self, append_testlog, perf_compare_throughput_baseline
    ):
        perf_compare_throughput_baseline.return_value = (
            False,
            "Error: TPUTCOMP: Computation time increase > 5% from baseline",
        )

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(Path(tempdir) / "caseroot"),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                None,
            )

            common = SystemTestsCommon(case)

            common._phase_modifying_call("TPUTCOMP", common._compare_throughput)

        assert common._test_status.get_overall_test_status() == ("PASS", None)

        append_testlog.assert_any_call(
            "Error: TPUTCOMP: Computation time increase > 5% from baseline",
            str(caseroot),
        )

    @mock.patch("CIME.SystemTests.system_tests_common.perf_compare_memory_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    def test_compare_memory(self, append_testlog, perf_compare_memory_baseline):
        perf_compare_memory_baseline.return_value = (
            True,
            "MEMCOMP: Memory usage highwater has changed by 2.00% relative to baseline",
        )

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                "rpointer.cpl",
            )

            common = SystemTestsCommon(case)

            common._phase_modifying_call("MEMCOMP", common._compare_memory)

        assert common._test_status.get_overall_test_status() == ("PASS", None)

        append_testlog.assert_any_call(
            "MEMCOMP: Memory usage highwater has changed by 2.00% relative to baseline",
            str(caseroot),
        )

    @mock.patch("CIME.SystemTests.system_tests_common.perf_compare_memory_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    def test_compare_memory_error_diff(
        self, append_testlog, perf_compare_memory_baseline
    ):
        perf_compare_memory_baseline.return_value = (None, "Error diff value")

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                None,
            )

            common = SystemTestsCommon(case)

            common._phase_modifying_call("MEMCOMP", common._compare_memory)

        assert common._test_status.get_overall_test_status() == ("PASS", None)

        append_testlog.assert_any_call("Error diff value", str(caseroot))

    @mock.patch("CIME.SystemTests.system_tests_common.perf_compare_memory_baseline")
    @mock.patch("CIME.SystemTests.system_tests_common.append_testlog")
    def test_compare_memory_error_fail(
        self, append_testlog, perf_compare_memory_baseline
    ):
        perf_compare_memory_baseline.return_value = (
            False,
            "Error: Memory usage increase >5% from baseline's 1000.000000 to 1002.000000",
        )

        with tempfile.TemporaryDirectory() as tempdir:
            caseroot = Path(tempdir) / "caseroot"
            caseroot.mkdir(parents=True, exist_ok=False)

            case = mock.MagicMock()
            case.get_value.side_effect = (
                str(caseroot),
                "ERIO.ne30_g16.A.docker_gnu",
                "mct",
                "rpointer.cpl",
            )

            common = SystemTestsCommon(case)

            common._phase_modifying_call("MEMCOMP", common._compare_memory)

        assert common._test_status.get_overall_test_status() == ("PASS", None)

        append_testlog.assert_any_call(
            "Error: Memory usage increase >5% from baseline's 1000.000000 to 1002.000000",
            str(caseroot),
        )

    def test_generate_baseline(self):
        with tempfile.TemporaryDirectory() as tempdir:
            case, baseline_root = setup_generate_baseline_mock(tempdir)

            common = SystemTestsCommon(case)

            success, short_comment, _ = common.generate_baseline_phase()

            assert success
            assert short_comment == "master"

            baseline_dir = baseline_root / "master" / "ERIO.ne30_g16.A.docker_gnu"
            assert (baseline_dir / "cpl.log.gz").exists()
            assert (baseline_dir / "cpl-tput.log").exists()
            assert (baseline_dir / "cpl-mem.log").exists()
            assert (baseline_dir / "cpl.hi.2023-01-01.nc").exists()

            with open(baseline_dir / "cpl-tput.log") as fd:
                lines = fd.readlines()

            assert len(lines) == 1
            assert re.match(r"sha:.* date:.* (\d+\.\d+)", lines[0])

            with open(baseline_dir / "cpl-mem.log") as fd:
                lines = fd.readlines()

            assert len(lines) == 1
            assert re.match(r"sha:.* date:.* (\d+\.\d+)", lines[0])

    def test_generate_baseline_phase_subclass_called(self):
        """Check that child classes can extend generate_baseline_phase() such that it gets called"""

        class _SubTest(SystemTestsCommon):
            def __init__(self, case):
                super().__init__(case)
                self.phase_called = False
                self.abc123 = None

            def generate_baseline_phase(self):
                result = super().generate_baseline_phase()
                self.phase_called = True
                self.abc123 = 1987
                return result

        with tempfile.TemporaryDirectory() as tempdir:
            case, baseline_root = setup_generate_baseline_mock(tempdir)

            common = _SubTest(case)

            success, _, _ = common.generate_baseline_phase()

            assert success
            assert common.phase_called
            assert common.abc123 == 1987

    def test_kwargs(self):
        case = mock.MagicMock()

        case.get_value.side_effect = (
            "/caseroot",
            "SMS.f19_g16.S",
            "cpl",
            "/caseroot",
            "SMS.f19_g16.S",
        )

        _ = SystemTestsCommon(case, something="random")

        case = mock.MagicMock()

        case.get_value.side_effect = (
            "/caseroot",
            "SMS.f19_g16.S",
            "cpl",
            "/caseroot",
            "SMS.f19_g16.S",
        )

        orig1 = SystemTestsCompareTwo._get_caseroot
        orig2 = SystemTestsCompareTwo._get_caseroot2

        SystemTestsCompareTwo._get_caseroot = mock.MagicMock()
        SystemTestsCompareTwo._get_caseroot2 = mock.MagicMock()

        _ = SystemTestsCompareTwo(case, something="random")

        SystemTestsCompareTwo._get_caseroot = orig1
        SystemTestsCompareTwo._get_caseroot2 = orig2

        case = mock.MagicMock()

        case.get_value.side_effect = (
            "/caseroot",
            "SMS.f19_g16.S",
            "cpl",
            "/caseroot",
            "SMS.f19_g16.S",
        )

        orig = SystemTestsCompareN._get_caseroots

        SystemTestsCompareN._get_caseroots = mock.MagicMock()

        _ = SystemTestsCompareN(case, something="random")

        SystemTestsCompareN._get_caseroots = orig


# ---------------------------------------------------------------------------
# pytest-style tests for _format_elapsed_model_time
# ---------------------------------------------------------------------------


class TestFormatElapsedModelTime:
    """Unit tests for _format_elapsed_model_time helper.

    The helper converts two YYYYMMDD-encoded model-date stamps (stored as
    float/int by the coupler-log parser) into a human-readable elapsed-time
    string.  Month/year borrows are exact for the case's calendar
    (``NO_LEAP`` or ``GREGORIAN``), which is passed in from the case
    ``CALENDAR`` variable; the default is ``NO_LEAP``.
    """

    # ------------------------------------------------------------------
    # same-date / zero cases
    # ------------------------------------------------------------------

    def test_same_day_returns_zero_days(self):
        """Same start and end stamp produces '0 days'."""
        assert _format_elapsed_model_time(10115, 10115) == "0 days"

    def test_zero_components_after_borrowing_returns_zero_days(self):
        """Edge case where all computed components are zero."""
        # year=0, month=0, day=0 after arithmetic → fall through to default
        assert _format_elapsed_model_time(0, 0) == "0 days"

    # ------------------------------------------------------------------
    # days-only cases
    # ------------------------------------------------------------------

    def test_one_day_singular(self):
        """A one-day difference uses the singular 'day'."""
        assert _format_elapsed_model_time(10101, 10102) == "1 day"

    def test_multiple_days_same_month(self):
        """Several days within the same month are reported correctly."""
        assert _format_elapsed_model_time(10104, 10108) == "4 days"

    def test_many_days_no_month_borrow_needed(self):
        """Large day delta that does not require borrowing."""
        assert _format_elapsed_model_time(10101, 10128) == "27 days"

    # ------------------------------------------------------------------
    # months-only cases
    # ------------------------------------------------------------------

    def test_one_month_singular(self):
        """Exactly one month difference, same day, uses singular 'month'."""
        assert _format_elapsed_model_time(10201, 10301) == "1 month"

    def test_multiple_months_same_year(self):
        """Several months within the same year, same day-of-month."""
        assert _format_elapsed_model_time(10101, 10601) == "5 months"

    # ------------------------------------------------------------------
    # years-only cases
    # ------------------------------------------------------------------

    def test_one_year_singular(self):
        """Exactly one year difference, same month/day, uses singular 'year'."""
        assert _format_elapsed_model_time(10101, 20101) == "1 year"

    def test_multiple_years_same_month_day(self):
        """Several full years, no residual months or days."""
        assert _format_elapsed_model_time(10101, 30101) == "2 years"

    # ------------------------------------------------------------------
    # combined-component cases
    # ------------------------------------------------------------------

    def test_years_months_days_all_present(self):
        """All three components non-zero."""
        # start: year=1, month=1, day=2  →  end: year=5, month=12, day=31
        # years=4, months=11, days=29
        assert _format_elapsed_model_time(10102, 51231) == "4 years, 11 months, 29 days"

    def test_all_singular_components(self):
        """Each component equals 1 (singular forms in every slot)."""
        # start: year=1, month=1, day=1  →  end: year=2, month=2, day=2
        # years=1, months=1, days=1
        assert _format_elapsed_model_time(10101, 20202) == "1 year, 1 month, 1 day"

    def test_years_and_months_no_days(self):
        """Year and month components present but days component is zero."""
        # start: year=1, month=3, day=15  →  end: year=3, month=7, day=15
        # years=2, months=4, days=0
        assert _format_elapsed_model_time(10315, 30715) == "2 years, 4 months"

    def test_years_and_days_no_months(self):
        """Year and day components present but months component is zero."""
        # start: year=1, month=6, day=1  →  end: year=4, month=6, day=10
        # years=3, months=0, days=9
        assert _format_elapsed_model_time(10601, 40610) == "3 years, 9 days"

    def test_months_and_days_no_years(self):
        """Month and day components present but years component is zero."""
        # start: year=1, month=2, day=10  →  end: year=1, month=5, day=15
        # years=0, months=3, days=5
        assert _format_elapsed_model_time(10210, 10515) == "3 months, 5 days"

    # ------------------------------------------------------------------
    # borrow cases
    # ------------------------------------------------------------------

    def test_day_borrow_from_month(self):
        """End day less than start day borrows the true length of Feb."""
        # start: year=1, month=2, day=5  →  end: year=1, month=3, day=1
        # raw: years=0, months=1, days=-4
        # borrow Feb (NO_LEAP → 28): days = -4 + 28 = 24, months = 0
        assert _format_elapsed_model_time(10205, 10301) == "24 days"

    def test_month_borrow_from_year(self):
        """End month less than start month triggers a 12-month borrow from years."""
        # start: year=1, month=12, day=1  →  end: year=2, month=1, day=1
        # raw: years=1, months=-11, days=0  →  months=1, years=0
        assert _format_elapsed_model_time(11201, 20101) == "1 month"

    def test_both_day_and_month_borrow(self):
        """Both day and month borrows occur in the same calculation."""
        # start: year=2, month=12, day=20  →  end: year=3, month=1, day=5
        # raw: years=1, months=-11, days=-15
        # day borrow (Dec → 31 days): days = -15 + 31 = 16, months = -12
        # month borrow: months = 0, years = 0
        # result: "16 days"
        assert _format_elapsed_model_time(21220, 30105) == "16 days"

    # ------------------------------------------------------------------
    # calendar-aware borrow cases
    # ------------------------------------------------------------------

    def test_february_borrow_no_leap(self):
        """A borrow across February on a NO_LEAP calendar uses 28 days."""
        # start: year=4, month=2, day=5  →  end: year=4, month=3, day=1
        # borrow Feb (NO_LEAP → 28): days = -4 + 28 = 24
        assert _format_elapsed_model_time(40205, 40301, "NO_LEAP") == "24 days"

    def test_february_borrow_gregorian_leap_year(self):
        """A borrow across a leap-year February on GREGORIAN uses 29 days."""
        # start: year=2000, month=2, day=5  →  end: year=2000, month=3, day=1
        # borrow Feb (GREGORIAN, 2000 is leap → 29): days = -4 + 29 = 25
        assert _format_elapsed_model_time(20000205, 20000301, "GREGORIAN") == "25 days"

    def test_february_borrow_gregorian_non_leap_year(self):
        """A borrow across a non-leap February on GREGORIAN uses 28 days."""
        # start: year=2001, month=2, day=5  →  end: year=2001, month=3, day=1
        # borrow Feb (GREGORIAN, 2001 not leap → 28): days = -4 + 28 = 24
        assert _format_elapsed_model_time(20010205, 20010301, "GREGORIAN") == "24 days"

    def test_calendar_type_is_case_insensitive(self):
        """The calendar name is matched case-insensitively."""
        assert _format_elapsed_model_time(20000205, 20000301, "gregorian") == "25 days"

    def test_calendar_defaults_to_no_leap(self):
        """Omitting the calendar defaults to NO_LEAP behavior."""
        assert _format_elapsed_model_time(40205, 40301) == "24 days"

    # ------------------------------------------------------------------
    # float input (mirrors how the coupler log stores the stamp)
    # ------------------------------------------------------------------

    def test_float_stamps_accepted(self):
        """Stamps stored as float by the coupler-log parser are handled."""
        assert (
            _format_elapsed_model_time(10102.0, 51231.0)
            == "4 years, 11 months, 29 days"
        )

    # ------------------------------------------------------------------
    # large / long-run case
    # ------------------------------------------------------------------

    def test_century_scale_run(self):
        """Stamps spanning many decades produce a sensible result."""
        # start: year=1 Jan 1  →  end: year=100 Jan 1  →  99 years
        assert _format_elapsed_model_time(10101, 1000101) == "99 years"

    # ------------------------------------------------------------------
    # multi-borrow cases (regression for single-borrow bug)
    # ------------------------------------------------------------------

    def test_multi_borrow_jan31_to_mar1_no_leap(self):
        """Jan 31 → Mar 1 requires borrowing both Feb and Jan (NO_LEAP).

        Single-borrow bug: borrowing Feb(28) leaves days = -30 + 28 = -2,
        still negative.  A second borrow of Jan(31) gives days = -2 + 31 = 29.
        months goes -2 then -3; month normalisation: months=9, years=-1 → but
        years was 0, so the loop continues; total months=-3+12=9, years=-1.
        Wait — let us re-derive:

        start = 10131 → y=1, m=1, d=31
        end   = 10301 → y=1, m=3, d=1
        raw: years=0, months=2, days=-30

        Borrow 1 (Feb=28): days=-2, months=1
        Borrow 2 (Jan=31): days=29, months=0  → loop exits
        months=0 ≥ 0, no month normalisation needed.

        Result: 0 years, 0 months, 29 days → "29 days"
        """
        assert _format_elapsed_model_time(10131, 10301) == "29 days"

    def test_multi_borrow_jan31_to_mar1_gregorian_leap(self):
        """Jan 31 → Mar 1 on GREGORIAN leap year (Feb=29) → 30 days.

        start = 20000131 → y=2000, m=1, d=31
        end   = 20000301 → y=2000, m=3, d=1
        raw: years=0, months=2, days=-30

        Borrow 1 (Feb 2000=29): days=-1, months=1
        Borrow 2 (Jan=31):      days=30, months=0  → loop exits

        Result: "30 days"
        """
        assert _format_elapsed_model_time(20000131, 20000301, "GREGORIAN") == "30 days"

    def test_multi_borrow_jan31_to_mar1_gregorian_non_leap(self):
        """Jan 31 → Mar 1 on GREGORIAN non-leap year (Feb=28) → 29 days.

        start = 20010131 → y=2001, m=1, d=31
        end   = 20010301 → y=2001, m=3, d=1
        raw: years=0, months=2, days=-30

        Borrow 1 (Feb 2001=28): days=-2, months=1
        Borrow 2 (Jan=31):      days=29, months=0  → loop exits

        Result: "29 days"
        """
        assert _format_elapsed_model_time(20010131, 20010301, "GREGORIAN") == "29 days"

    def test_multi_borrow_across_year_boundary(self):
        """Multi-borrow spanning a year boundary produces correct output.

        start = 11215 → y=1, m=12, d=15
        end   = 20210 → y=2, m=2,  d=10
        raw: years=1, months=-10, days=-5

        Borrow 1 (Jan=31): days=26, months=-11
        months < 0: months=1, years=0

        Result: "1 month, 26 days"
        """
        assert _format_elapsed_model_time(11215, 20210) == "1 month, 26 days"


# ---------------------------------------------------------------------------
# pytest-style tests for _days_in_month
# ---------------------------------------------------------------------------


class TestDaysInMonth:
    """Unit tests for the calendar-aware _days_in_month helper."""

    def test_thirty_one_day_month(self):
        """January always has 31 days."""
        assert _days_in_month(2000, 1, "GREGORIAN") == 31

    def test_thirty_day_month(self):
        """April always has 30 days."""
        assert _days_in_month(2000, 4, "GREGORIAN") == 30

    def test_february_no_leap_calendar(self):
        """February is always 28 days on a NO_LEAP calendar, even a leap year."""
        assert _days_in_month(2000, 2, "NO_LEAP") == 28

    def test_february_gregorian_leap_year(self):
        """February gains a day in a Gregorian leap year."""
        assert _days_in_month(2000, 2, "GREGORIAN") == 29

    def test_february_gregorian_non_leap_year(self):
        """February has 28 days in a Gregorian non-leap year."""
        assert _days_in_month(2001, 2, "GREGORIAN") == 28

    def test_february_gregorian_century_non_leap(self):
        """A non-400 century year is not a leap year under the Gregorian rule."""
        assert _days_in_month(1900, 2, "GREGORIAN") == 28

    def test_february_gregorian_400_year_leap(self):
        """A year divisible by 400 is a leap year under the Gregorian rule."""
        assert _days_in_month(2000, 2, "GREGORIAN") == 29

    def test_calendar_case_insensitive(self):
        """Calendar name comparison is case-insensitive."""
        assert _days_in_month(2000, 2, "gregorian") == 29

    def test_unknown_calendar_treated_as_no_leap(self):
        """Any non-GREGORIAN calendar name falls back to no-leap behavior."""
        assert _days_in_month(2000, 2, "360_day") == 28

    def test_default_calendar_is_no_leap(self):
        """Omitting the calendar defaults to no-leap February."""
        assert _days_in_month(2000, 2) == 28
