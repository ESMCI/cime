import re
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from CIME.bless_test_results import (
    _bless_memory,
    _bless_throughput,
    bless_history,
    bless_namelists,
    bless_test_results,
    is_hist_bless_needed,
)
from CIME.test_status import ALL_PHASES, GENERATE_PHASE
from CIME.tests import utils as test_utils


class FakeSystemTest:
    """Stand-in for a SystemTestsCommon subclass with a custom bless hook."""

    def __init__(self, case=None, result=(True, None)):
        self.case = case
        self.result = result
        self.calls = []

    def bless_baseline_phase(self, baseline_dir, confirm):
        self.calls.append((baseline_dir, confirm()))

        return self.result


def make_bless_case(**values):
    case = mock.MagicMock()
    defaults = {
        "REALUSER": "USER",
        "CASEBASEID": "SMS.f19_g16.S",
        "TESTCASE": "SMS",
    }
    defaults.update(values)
    case.get_value.side_effect = lambda name, **_: defaults[name]

    return case


class TestUnitBlessTestResults(unittest.TestCase):
    def test_bless_history_fail(self):
        # Context
        case = make_bless_case()
        system_test = FakeSystemTest(result=(False, "Generate baseline failed: "))

        # Act
        success, comment = bless_history(
            "SMS.f19_g16.S",
            case,
            "master",
            "/tmp/baselines",
            False,
            True,
            system_test=system_test,
        )

        # Assert
        assert not success
        assert comment == "Generate baseline failed: "
        assert system_test.calls == [("/tmp/baselines/master/SMS.f19_g16.S", True)]

    def test_bless_history_force(self):
        # Context
        case = make_bless_case()
        system_test = FakeSystemTest()

        # Act
        success, comment = bless_history(
            "SMS.f19_g16.S",
            case,
            "master",
            "/tmp/baselines",
            False,
            True,
            system_test=system_test,
        )

        # Assert
        assert success
        assert comment is None
        assert system_test.calls == [("/tmp/baselines/master/SMS.f19_g16.S", True)]

    def test_bless_history_report_only(self):
        # Context
        case = make_bless_case()
        system_test = FakeSystemTest()

        # Act
        success, comment = bless_history(
            "SMS.f19_g16.S",
            case,
            "master",
            "/tmp/baselines",
            True,
            False,
            system_test=system_test,
        )

        # Assert
        assert success
        assert comment is None
        assert system_test.calls == [("/tmp/baselines/master/SMS.f19_g16.S", False)]

    @mock.patch("builtins.input")
    def test_bless_history_prompt(self, user_input):
        for answer, expected in (("y", True), ("YES", True), ("n", False)):
            with self.subTest(answer=answer):
                # Context
                case = make_bless_case()
                system_test = FakeSystemTest()

                # Mocks
                user_input.return_value = answer

                # Act
                success, _ = bless_history(
                    "SMS.f19_g16.S",
                    case,
                    "master",
                    "/tmp/baselines",
                    False,
                    False,
                    system_test=system_test,
                )

                # Assert
                assert success
                assert system_test.calls == [
                    ("/tmp/baselines/master/SMS.f19_g16.S", expected)
                ]

    @mock.patch("CIME.bless_test_results.find_system_test")
    def test_bless_history_resolves_system_test(self, find_system_test):
        # Context
        case = make_bless_case()
        created = []

        def factory(case_arg):
            created.append(FakeSystemTest(case=case_arg))

            return created[-1]

        # Mocks
        find_system_test.return_value = factory

        # Act
        success, comment = bless_history(
            "SMS.f19_g16.S", case, "master", "/tmp/baselines", False, True
        )

        # Assert
        assert success
        assert comment is None
        find_system_test.assert_called_once_with("SMS", case)
        assert len(created) == 1
        assert created[0].case is case
        assert created[0].calls == [("/tmp/baselines/master/SMS.f19_g16.S", True)]

    @mock.patch("CIME.bless_test_results.find_system_test")
    def test_bless_history_system_test_load_error(self, find_system_test):
        # Context
        case = make_bless_case()

        # Mocks
        find_system_test.side_effect = ImportError("missing dependency")

        # Act / Assert
        with self.assertRaisesRegex(
            CIMEError, "Could not load system test 'SMS'.*missing dependency"
        ):
            bless_history(
                "SMS.f19_g16.S", case, "master", "/tmp/baselines", False, True
            )

    def test_bless_namelists_report_only(self):
        success, comment = bless_namelists(
            "SMS.f19_g16.S",
            True,
            False,
            None,
            "master",
            "/tmp/baselines",
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.get_scripts_root")
    @mock.patch("CIME.bless_test_results.run_cmd")
    def test_bless_namelists_pes_file(self, run_cmd, get_scripts_root):
        get_scripts_root.return_value = "/tmp/cime"

        run_cmd.return_value = [1, None, None]

        success, comment = bless_namelists(
            "SMS.f19_g16.S",
            False,
            True,
            "/tmp/pes/new_layout.xml",
            "master",
            "/tmp/baselines",
        )

        assert not success
        assert comment == "Namelist regen failed: 'None'"

        call = run_cmd.call_args_list[0]

        assert re.match(
            r"/tmp/cime/create_test SMS.f19_g16.S --namelists-only  -g (?:-b )?master  --pesfile /tmp/pes/new_layout.xml --baseline-root /tmp/baselines -o",
            call[0][0],
        )

    @mock.patch("CIME.bless_test_results.get_scripts_root")
    @mock.patch("CIME.bless_test_results.run_cmd")
    def test_bless_namelists_new_test_id(self, run_cmd, get_scripts_root):
        get_scripts_root.return_value = "/tmp/cime"

        run_cmd.return_value = [1, None, None]

        success, comment = bless_namelists(
            "SMS.f19_g16.S",
            False,
            True,
            None,
            "master",
            "/tmp/baselines",
            new_test_root="/tmp/other-test-root",
            new_test_id="hello",
        )

        assert not success
        assert comment == "Namelist regen failed: 'None'"

        call = run_cmd.call_args_list[0]

        assert re.match(
            r"/tmp/cime/create_test SMS.f19_g16.S --namelists-only  -g (?:-b )?master  --test-root=/tmp/other-test-root --output-root=/tmp/other-test-root  -t hello --baseline-root /tmp/baselines -o",
            call[0][0],
        )

    @mock.patch("CIME.bless_test_results.get_scripts_root")
    @mock.patch("CIME.bless_test_results.run_cmd")
    def test_bless_namelists_new_test_root(self, run_cmd, get_scripts_root):
        get_scripts_root.return_value = "/tmp/cime"

        run_cmd.return_value = [1, None, None]

        success, comment = bless_namelists(
            "SMS.f19_g16.S",
            False,
            True,
            None,
            "master",
            "/tmp/baselines",
            new_test_root="/tmp/other-test-root",
        )

        assert not success
        assert comment == "Namelist regen failed: 'None'"

        call = run_cmd.call_args_list[0]

        assert re.match(
            r"/tmp/cime/create_test SMS.f19_g16.S --namelists-only  -g (?:-b )?master  --test-root=/tmp/other-test-root --output-root=/tmp/other-test-root  --baseline-root /tmp/baselines -o",
            call[0][0],
        )

    @mock.patch("CIME.bless_test_results.get_scripts_root")
    @mock.patch("CIME.bless_test_results.run_cmd")
    def test_bless_namelists_fail(self, run_cmd, get_scripts_root):
        get_scripts_root.return_value = "/tmp/cime"

        run_cmd.return_value = [1, None, None]

        success, comment = bless_namelists(
            "SMS.f19_g16.S",
            False,
            True,
            None,
            "master",
            "/tmp/baselines",
        )

        assert not success
        assert comment == "Namelist regen failed: 'None'"

        call = run_cmd.call_args_list[0]

        assert re.match(
            r"/tmp/cime/create_test SMS.f19_g16.S --namelists-only  -g (?:-b )?master  --baseline-root /tmp/baselines -o",
            call[0][0],
        )

    @mock.patch("CIME.bless_test_results.get_scripts_root")
    @mock.patch("CIME.bless_test_results.run_cmd")
    def test_bless_namelists_force(self, run_cmd, get_scripts_root):
        get_scripts_root.return_value = "/tmp/cime"

        run_cmd.return_value = [0, None, None]

        success, comment = bless_namelists(
            "SMS.f19_g16.S",
            False,
            True,
            None,
            "master",
            "/tmp/baselines",
        )

        assert success
        assert comment is None

        call = run_cmd.call_args_list[0]

        assert re.match(
            r"/tmp/cime/create_test SMS.f19_g16.S --namelists-only  -g (?:-b )?master  --baseline-root /tmp/baselines -o",
            call[0][0],
        )

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_memory_baseline")
    def test_bless_memory_force_error(
        self, perf_compare_memory_baseline, perf_write_baseline
    ):
        perf_write_baseline.side_effect = Exception

        perf_compare_memory_baseline.return_value = (False, "")

        case = mock.MagicMock()

        success, comment = _bless_memory(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert not success
        assert (
            comment
            == "Failed to write baseline memory usage for test 'SMS.f19_g16.S': "
        )
        perf_write_baseline.assert_called()

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_memory_baseline")
    def test_bless_memory_force(
        self, perf_compare_memory_baseline, perf_write_baseline
    ):
        perf_compare_memory_baseline.return_value = (False, "")

        case = mock.MagicMock()

        success, comment = _bless_memory(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert success
        assert comment is None
        perf_write_baseline.assert_called()

    @mock.patch("CIME.bless_test_results.perf_compare_memory_baseline")
    def test_bless_memory_report_only(self, perf_compare_memory_baseline):
        perf_compare_memory_baseline.return_value = (True, "")

        case = mock.MagicMock()

        success, comment = _bless_memory(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", True, False
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_memory_baseline")
    def test_bless_memory_general_error(
        self, perf_compare_memory_baseline, perf_write_baseline
    ):
        perf_compare_memory_baseline.side_effect = Exception

        case = mock.MagicMock()

        success, comment = _bless_memory(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_memory_baseline")
    def test_bless_memory_file_not_found_error(
        self, perf_compare_memory_baseline, perf_write_baseline
    ):
        perf_compare_memory_baseline.side_effect = FileNotFoundError

        case = mock.MagicMock()

        success, comment = _bless_memory(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.perf_compare_memory_baseline")
    def test_bless_memory(self, perf_compare_memory_baseline):
        perf_compare_memory_baseline.return_value = (True, "")

        case = mock.MagicMock()

        success, comment = _bless_memory(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, False
        )

        assert success

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_throughput_baseline")
    def test_bless_throughput_force_error(
        self, perf_compare_throughput_baseline, perf_write_baseline
    ):
        perf_write_baseline.side_effect = Exception

        perf_compare_throughput_baseline.return_value = (False, "")

        case = mock.MagicMock()

        success, comment = _bless_throughput(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert not success
        assert comment == "Failed to write baseline throughput for 'SMS.f19_g16.S': "
        perf_write_baseline.assert_called()

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_throughput_baseline")
    def test_bless_throughput_force(
        self, perf_compare_throughput_baseline, perf_write_baseline
    ):
        perf_compare_throughput_baseline.return_value = (False, "")

        case = mock.MagicMock()

        success, comment = _bless_throughput(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert success
        assert comment is None
        perf_write_baseline.assert_called()

    @mock.patch("CIME.bless_test_results.perf_compare_throughput_baseline")
    def test_bless_throughput_report_only(self, perf_compare_throughput_baseline):
        perf_compare_throughput_baseline.return_value = (True, "")

        case = mock.MagicMock()

        success, comment = _bless_throughput(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", True, False
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.perf_compare_throughput_baseline")
    def test_bless_throughput_general_error(self, perf_compare_throughput_baseline):
        perf_compare_throughput_baseline.side_effect = Exception

        case = mock.MagicMock()

        success, comment = _bless_throughput(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.perf_write_baseline")
    @mock.patch("CIME.bless_test_results.perf_compare_throughput_baseline")
    def test_bless_throughput_file_not_found_error(
        self,
        perf_compare_throughput_baseline,
        perf_write_baseline,
    ):
        perf_compare_throughput_baseline.side_effect = FileNotFoundError

        case = mock.MagicMock()

        success, comment = _bless_throughput(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, True
        )

        assert success
        assert comment is None

    @mock.patch("CIME.bless_test_results.perf_compare_throughput_baseline")
    def test_bless_throughput(self, perf_compare_throughput_baseline):
        perf_compare_throughput_baseline.return_value = (True, "")

        case = mock.MagicMock()

        success, comment = _bless_throughput(
            case, "SMS.f19_g16.S", "/tmp/baselines", "master", False, False
        )

        assert success

    @mock.patch("CIME.bless_test_results._bless_throughput")
    @mock.patch("CIME.bless_test_results._bless_memory")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_perf(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        _bless_memory,
        _bless_throughput,
    ):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "FAIL", "FAIL", "FAIL"]

        case = Case.return_value.__enter__.return_value

        _bless_memory.return_value = (True, "")

        _bless_throughput.return_value = (True, "")

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            bless_perf=True,
        )

        assert success
        _bless_memory.assert_called()
        _bless_throughput.assert_called()

    @mock.patch("CIME.bless_test_results._bless_throughput")
    @mock.patch("CIME.bless_test_results._bless_memory")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_memory_only(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        _bless_memory,
        _bless_throughput,
    ):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("DIFF", "MEMCOMP")
        ts.get_status.side_effect = ["PASS", "PASS", "FAIL", "FAIL"]

        case = Case.return_value.__enter__.return_value

        _bless_memory.return_value = (True, "")

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            bless_mem=True,
        )

        assert success
        _bless_memory.assert_called()
        _bless_throughput.assert_not_called()

    @mock.patch("CIME.bless_test_results._bless_throughput")
    @mock.patch("CIME.bless_test_results._bless_memory")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_throughput_only(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        _bless_memory,
        _bless_throughput,
    ):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("DIFF", "TPUTCOMP")
        ts.get_status.side_effect = ["PASS", "PASS", "FAIL", "FAIL"]

        case = Case.return_value.__enter__.return_value

        _bless_throughput.return_value = (True, "")

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            bless_tput=True,
        )

        assert success
        _bless_memory.assert_not_called()
        _bless_throughput.assert_called()

    @mock.patch("CIME.bless_test_results.bless_namelists")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_namelists_only(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_namelists,
    ):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["FAIL", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value

        bless_namelists.return_value = (True, "")

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            namelists_only=True,
        )

        assert success
        bless_namelists.assert_called()

    @mock.patch("CIME.bless_test_results.bless_history")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_hist_only(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_history,
    ):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "FAIL"]

        case = Case.return_value.__enter__.return_value

        bless_history.return_value = (True, "")

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            hist_only=True,
        )

        assert success
        bless_history.assert_called()

    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_specific(self, get_test_status_files, TestStatus, Case):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
            "/tmp/cases/PET.f19_g16.S.docker-gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS"] * 10

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            bless_tests=["SMS"],
        )

        assert success

    @mock.patch("CIME.bless_test_results.find_system_test")
    @mock.patch("CIME.bless_test_results.bless_namelists")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_tests_results_custom_bless_fail(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_namelists,
        find_system_test,
    ):
        # Context
        system_test = FakeSystemTest(
            result=(False, "HOMME tests cannot be blessed with bless_test_results")
        )

        # Mocks
        bless_namelists.return_value = (True, None)

        find_system_test.return_value = lambda _case: system_test

        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.HOMME.docker_gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.HOMME.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value
        case.get_value.side_effect = make_bless_case(
            CASEBASEID="SMS.f19_g16.HOMME.docker_gnu", TESTCASE="HOMME"
        ).get_value.side_effect

        # Act
        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            no_skip_pass=True,
        )

        # Assert
        assert not success
        find_system_test.assert_called_once_with("HOMME", case)
        assert system_test.calls == [
            ("/tmp/baseline/master/SMS.f19_g16.HOMME.docker_gnu", True)
        ]

    @mock.patch("CIME.bless_test_results.find_system_test")
    @mock.patch("CIME.bless_test_results.bless_namelists")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_tests_results_custom_bless(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_namelists,
        find_system_test,
    ):
        # Context
        system_test = FakeSystemTest()

        # Mocks
        bless_namelists.return_value = (True, None)

        find_system_test.return_value = lambda _case: system_test

        get_test_status_files.return_value = [
            "/tmp/cases/RCS.ne4pg2_ne4pg2.F2010-SCREAMv1.docker_gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "RCS.ne4pg2_ne4pg2.F2010-SCREAMv1.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value
        case.get_value.side_effect = make_bless_case(
            CASEBASEID="RCS.ne4pg2_ne4pg2.F2010-SCREAMv1.docker_gnu", TESTCASE="RCS"
        ).get_value.side_effect

        # Act
        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            report_only=True,
            no_skip_pass=True,
        )

        # Assert
        assert success
        find_system_test.assert_called_once_with("RCS", case)
        assert system_test.calls == [
            ("/tmp/baseline/master/RCS.ne4pg2_ne4pg2.F2010-SCREAMv1.docker_gnu", False)
        ]

    @mock.patch("CIME.bless_test_results._bless_memory")
    @mock.patch("CIME.bless_test_results._bless_throughput")
    @mock.patch("CIME.bless_test_results.bless_history")
    @mock.patch("CIME.bless_test_results.bless_namelists")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_tests_results_fail(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_namelists,
        bless_history,
        _bless_throughput,
        _bless_memory,
    ):
        _bless_memory.return_value = (False, "")

        _bless_throughput.return_value = (False, "")

        bless_history.return_value = (False, "")

        bless_namelists.return_value = (False, "")

        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
            "/tmp/cases/PET.f19_g16.S.docker-gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            no_skip_pass=True,
        )

        assert not success

    @mock.patch("CIME.bless_test_results._bless_memory")
    @mock.patch("CIME.bless_test_results._bless_throughput")
    @mock.patch("CIME.bless_test_results.bless_history")
    @mock.patch("CIME.bless_test_results.bless_namelists")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_no_skip_pass(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_namelists,
        bless_history,
        _bless_throughput,
        _bless_memory,
    ):
        _bless_memory.return_value = (True, "")

        _bless_throughput.return_value = (True, "")

        bless_history.return_value = (True, "")

        bless_namelists.return_value = (True, "")

        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
            "/tmp/cases/PET.f19_g16.S.docker-gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            no_skip_pass=True,
        )

        assert success

    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_baseline_root_none(self, get_test_status_files, TestStatus, Case):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
            "/tmp/cases/PET.f19_g16.S.docker-gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["FAIL"] + ["PASS"] * 9

        case = Case.return_value.__enter__.return_value
        case.get_value.side_effect = [None, None]

        success = bless_test_results(
            "master",
            None,
            "/tmp/cases",
            "gnu",
            force=True,
        )

        assert not success

    @mock.patch("CIME.utils.get_current_branch")
    @mock.patch("CIME.bless_test_results.bless_namelists")
    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_baseline_name_none(
        self,
        get_test_status_files,
        TestStatus,
        Case,
        bless_namelists,
        get_current_branch,
    ):
        get_current_branch.return_value = "master"

        bless_namelists.return_value = (True, "")

        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["FAIL"] + ["PASS"] * 9

        case = Case.return_value.__enter__.return_value
        case.get_value.side_effect = [None, None]

        success = bless_test_results(
            None,
            "/tmp/baselines",
            "/tmp/cases",
            "gnu",
            force=True,
        )

        assert success

    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_exclude(self, get_test_status_files, TestStatus, Case):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
            "/tmp/cases/PET.f19_g16.S.docker-gnu.12345/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            exclude="SMS",
        )

        assert success

    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_multiple_files(self, get_test_status_files, TestStatus, Case):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu.12345/TestStatus",
            "/tmp/cases/SMS.f19_g16.S.docker-gnu.23456/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
        )

        assert success

    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_tests_no_match(self, get_test_status_files, TestStatus, Case):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
            "/tmp/cases/PET.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS"] * 10

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
            bless_tests=["SEQ"],
        )

        assert success

    # TODO should update all tests to use mock_case
    def test_bless_results_invalid_case(self):
        with ExitStack() as stack:
            tempdir = stack.enter_context(tempfile.TemporaryDirectory())
            tests = [
                (
                    "SMS.T62_oQU120_ais20.A",
                    "PASS {0} CREATE_NEWCASE\nPASS {0} XML\nPASS {0} SETUP",
                ),
                (
                    "SMS.f19_g16.X",
                    "PASS {0} CREATE_NEWCASE\nPASS {0} XML\nPASS {0} SETUP",
                ),
            ]

            # call outer function with None to return mocked objects
            cases = [
                test_utils.mock_case(
                    casename=f"{x[0]}.dane_oneapi-ifx.20251219_120951_epolnk",
                    tempdir=tempdir,
                )(None)
                for x in tests
            ]

            caseroots = [Path(x[2]) for x in cases]

            # write a simple test status file
            for i, x in enumerate(caseroots):
                x.mkdir(parents=True, exist_ok=True)
                with (x / "TestStatus").open("w") as f:
                    f.write(tests[i][1].format(tests[i][0]))

            success = bless_test_results(
                "master", "/tmp/baseline", str(caseroots[0].parent), "oneapi-ifx"
            )

            self.assertFalse(success)

    @mock.patch("CIME.bless_test_results.Case")
    @mock.patch("CIME.bless_test_results.TestStatus")
    @mock.patch("CIME.bless_test_results.get_test_status_files")
    def test_bless_all(self, get_test_status_files, TestStatus, Case):
        get_test_status_files.return_value = [
            "/tmp/cases/SMS.f19_g16.S.docker_gnu/TestStatus",
        ]

        ts = TestStatus.return_value
        ts.get_name.return_value = "SMS.f19_g16.S.docker_gnu"
        ts.get_overall_test_status.return_value = ("PASS", "RUN")
        ts.get_status.side_effect = ["PASS", "PASS", "PASS", "PASS", "PASS"]

        case = Case.return_value.__enter__.return_value

        success = bless_test_results(
            "master",
            "/tmp/baseline",
            "/tmp/cases",
            "gnu",
            force=True,
        )

        assert success

    def test_is_bless_needed_no_skip_fail(self):
        ts = mock.MagicMock()
        ts.get_status.side_effect = [
            "PASS",
        ]

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "PASS", True, "RUN"
        )

        assert needed
        assert broken_blesses == []

    def test_is_bless_needed_overall_fail(self):
        ts = mock.MagicMock()

        # get_status() calls in is_hist_bless_needed()
        ts.get_status.side_effect = [
            "PASS",  # Check of RUN_PHASE at top of function
            "PASS",  # Check of GENERATE_PHASE
        ]

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "FAIL", False, "RUN"
        )

        assert not needed
        assert broken_blesses == [("SMS.f19_g16.A", "test did not pass (SKIP)")]

    def test_is_bless_needed_generate_fail(self):
        ts = mock.MagicMock()

        # First two get_status() calls in is_hist_bless_needed()
        side_effect = [
            "PASS",  # Check of RUN_PHASE at top of function
            "FAIL",  # Check of GENERATE_PHASE
        ]
        # Checks in `for p in ALL_PHASES` loop
        side_effect += ["PASS" for p in ALL_PHASES if p != GENERATE_PHASE]
        # Save
        ts.get_status.side_effect = side_effect

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "FAIL", False, "RUN"
        )

        assert needed

    def test_is_bless_needed_baseline_fail(self):
        ts = mock.MagicMock()
        ts.get_status.side_effect = ["PASS", "FAIL"]

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "PASS", False, "RUN"
        )

        assert needed
        assert broken_blesses == []

    def test_is_bless_needed_run_phase_fail(self):
        ts = mock.MagicMock()
        ts.get_status.side_effect = [
            "FAIL",
        ]

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "PASS", False, "RUN"
        )

        assert not needed
        assert broken_blesses == [("SMS.f19_g16.A", "run phase did not pass (SKIP)")]

    def test_is_bless_needed_no_run_phase(self):
        ts = mock.MagicMock()
        ts.get_status.side_effect = [None]

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "PASS", False, "RUN"
        )

        assert not needed
        assert broken_blesses == [("SMS.f19_g16.A", "no run phase (SKIP)")]

    def test_is_bless_needed(self):
        ts = mock.MagicMock()
        ts.get_status.side_effect = ["PASS", "PASS"]

        broken_blesses = []

        needed = is_hist_bless_needed(
            "SMS.f19_g16.A", ts, broken_blesses, "PASS", False, "RUN"
        )

        assert not needed
