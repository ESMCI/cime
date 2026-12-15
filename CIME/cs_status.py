"""
Implementation of the cs.status script, which prints the status of all
of the tests in one or more test suites
"""

from __future__ import print_function

import os
import sys
from collections import defaultdict
from typing import Optional

from CIME.expected_fails import EXPECTED_FAILURE_COMMENT, ExpectedFails
from CIME.test_status import (
    SHAREDLIB_BUILD_PHASE,
    TEST_FAIL_STATUS,
    TEST_PASS_STATUS,
    TEST_PEND_STATUS,
    TestStatus,
)
from CIME.utils import expect
from CIME.XML.expected_fails_file import ExpectedFailsFile


def cs_status(
    test_paths,
    summary=False,
    fails_only=False,
    count_fails_phase_list=None,
    check_throughput=False,
    check_memory=False,
    expected_fails_filepath=None,
    force_rebuild=False,
    out=sys.stdout,
):
    """Print the test statuses of all tests in test_paths. The default
    is to print to stdout, but this can be overridden with the 'out'
    argument.

    If summary is True, then only the overall status of each test is printed

    If fails_only is True, then only test failures are printed (this
    includes PENDs as well as FAILs).

    If count_fails_phase_list is provided, it should be a list of phases
    (from the phases given by test_status.ALL_PHASES). For each phase in
    this list: do not give line-by-line output; instead, just report the
    total number of tests that have not PASSed this phase (this includes
    PENDs and FAILs). (This is typically used with the fails_only
    option, but it can also be used without that option.)

    If expected_fails_filepath is provided, it should be a string giving
    the full path to a file listing expected failures for this test
    suite. Expected failures are then labeled as such in the output. In
    addition, if every FAILed phase of a test is an expected failure, then
    the test's overall status is reported as "EXPECTED FAILURE".
    """
    expect(not (summary and fails_only), "Cannot have both summary and fails_only")
    expect(
        not (summary and count_fails_phase_list),
        "Cannot have both summary and count_fails_phase_list",
    )
    if count_fails_phase_list is None:
        count_fails_phase_list = []
    non_pass_counts = dict.fromkeys(count_fails_phase_list, 0)
    xfails = _get_xfails(expected_fails_filepath)
    test_id_output = defaultdict(str)
    test_id_counts = defaultdict(int)
    for test_path in test_paths:
        test_dir = os.path.dirname(test_path)
        ts = TestStatus(test_dir=test_dir)

        if force_rebuild:
            with ts:
                ts.set_status(SHAREDLIB_BUILD_PHASE, TEST_PEND_STATUS)

        test_id = os.path.basename(test_dir).split(".")[-1]
        test_xfails = xfails.get(ts.get_name())
        if summary:
            output = _overall_output(
                ts,
                "  {status} {test_name}\n",
                check_throughput,
                check_memory,
                xfails=test_xfails,
            )
        else:
            if fails_only:
                output = ""
            else:
                output = _overall_output(
                    ts,
                    "  {test_name} (Overall: {status}) details:\n",
                    check_throughput,
                    check_memory,
                    xfails=test_xfails,
                )
            output += ts.phase_statuses_dump(
                prefix="    ",
                skip_passes=fails_only,
                skip_phase_list=count_fails_phase_list,
                xfails=test_xfails,
            )
            if count_fails_phase_list:
                ts.increment_non_pass_counts(non_pass_counts)

        test_id_output[test_id] += output
        test_id_counts[test_id] += 1

    for test_id in sorted(test_id_output):
        count = test_id_counts[test_id]
        print(
            "{}: {} test{}".format(test_id, count, "s" if count > 1 else ""), file=out
        )
        print(test_id_output[test_id], file=out)
        print(" ", file=out)

    if count_fails_phase_list:
        print(72 * "=", file=out)
        print("Non-PASS results for select phases:", file=out)
        for phase in count_fails_phase_list:
            print("{} non-passes: {}".format(phase, non_pass_counts[phase]), file=out)


def _get_xfails(expected_fails_filepath):
    """Returns a dictionary of ExpectedFails objects, where the keys are test names

    expected_fails_filepath should be either a string giving the path to
    the file containing expected failures, or None. If None, then this
    returns an empty dictionary (as if expected_fails_filepath were
    pointing to a file with no expected failures listed).
    """
    if expected_fails_filepath is not None:
        expected_fails_file = ExpectedFailsFile(expected_fails_filepath)
        xfails = expected_fails_file.get_expected_fails()
    else:
        xfails = {}
    return xfails


def _overall_output(
    ts: TestStatus,
    format_str: str,
    check_throughput: bool,
    check_memory: bool,
    xfails: Optional[ExpectedFails] = None,
) -> str:
    """Returns a string giving the overall test status

    Args:
    ts: TestStatus object
    format_str (string): string giving the format of the output; must
        contain place-holders for status and test_name
    xfails: ExpectedFails object for this test, or None. If the test did
        not pass, and every FAILed phase is listed as an expected failure,
        then the overall status is reported as "EXPECTED FAILURE".
    """
    test_name = ts.get_name()
    status = ts.get_overall_test_status(
        check_throughput=check_throughput,
        check_memory=check_memory,
    )[0]
    if (
        xfails is not None
        and status not in (TEST_PASS_STATUS, TEST_PEND_STATUS)
        and _all_fails_expected(ts, xfails)
    ):
        status = "EXPECTED FAILURE"
    return format_str.format(status=status, test_name=test_name)


def _all_fails_expected(ts: TestStatus, xfails: ExpectedFails) -> bool:
    """Returns True if ts has at least one FAILed phase, and every FAILed
    phase is listed in xfails (an ExpectedFails object) with a FAIL status.

    Note that this is conservative: a FAIL in a phase that does not affect
    the overall status (e.g., TPUTCOMP by default) but that is not listed as
    an expected failure still causes this to return False.
    """
    failed_phases = [phase for phase, status in ts if status == TEST_FAIL_STATUS]
    return bool(failed_phases) and all(
        xfails.expected_fails_comment(phase, TEST_FAIL_STATUS)
        == EXPECTED_FAILURE_COMMENT
        for phase in failed_phases
    )
