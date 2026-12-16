import contextlib
import logging
import os
import re
from typing import Iterator, List, Optional, Tuple

import CIME.compare_namelists
import CIME.simple_compare
from CIME.baselines.performance import (
    perf_compare_memory_baseline,
    perf_compare_throughput_baseline,
    perf_write_baseline,
)
from CIME.case import Case
from CIME.test_status import (
    ALL_PHASES,
    BASELINE_PHASE,
    GENERATE_PHASE,
    MEMCOMP_PHASE,
    NAMELIST_PHASE,
    RUN_PHASE,
    SETUP_PHASE,
    TEST_FAIL_STATUS,
    TEST_PASS_STATUS,
    THROUGHPUT_PHASE,
    TestStatus,
)
from CIME.test_utils import get_create_test_generate_args, get_test_status_files
from CIME.utils import (
    CIMEError,
    EnvironmentContext,
    expect,
    find_system_test,
    get_scripts_root,
    match_any,
    parse_test_name,
    run_cmd,
)

logger = logging.getLogger(__name__)


class BlessError(Exception):
    def __init__(self, test_name, reasons):
        if isinstance(reasons, str):
            reasons = list(reasons)

        self._test_name = test_name
        self._index = 0
        self._reasons = reasons

        super().__init__()

    @property
    def test_name(self):
        return self._test_name

    def __iter__(self):
        self._index = 0

        return self

    def __next__(self):
        if self._index > len(self._reasons) - 1:
            raise StopIteration()

        item = self._reasons[self._index]

        self._index += 1

        return item

    def __len__(self):
        return len(self._reasons)

    def __str__(self):
        return f"There were {len(self)} bless errors"

    def __repr__(self):
        reason_str = ",".join(self._reasons) if len(self) > 0 else ""

        return f"BlessError(reasons=[{reason_str}])"


@contextlib.contextmanager
def _quiet(verbose: bool) -> Iterator[None]:
    """Suppress INFO and DEBUG log records unless ``verbose`` is set.

    Warnings and errors are always emitted.

    Args:
        verbose: When True, leave logging untouched.

    Yields:
        None. Logging is restored on exit.
    """
    if verbose:
        yield
        return

    previous = logging.root.manager.disable
    logging.disable(logging.INFO)
    try:
        yield
    finally:
        logging.disable(previous)


def _bless_throughput(
    case,
    test_name,
    baseline_root,
    baseline_name,
):
    success = True
    reason = None
    below_threshold = False

    baseline_dir = os.path.join(
        baseline_root, baseline_name, case.get_value("CASEBASEID")
    )

    try:
        below_threshold, comment = perf_compare_throughput_baseline(
            case, baseline_dir=baseline_dir
        )
    except FileNotFoundError as e:
        comment = f"Could not read throughput file: {e!s}"
    except Exception as e:
        comment = f"Error comparing throughput baseline: {e!s}"

    if below_threshold:
        logger.info("Throughput diff appears to have been already resolved.")
    else:
        logger.info(comment)

        try:
            perf_write_baseline(case, baseline_dir, memory=False)
        except Exception as e:
            success = False

            reason = f"Failed to write baseline throughput for {test_name!r}: {e!s}"

    return success, reason


def _bless_memory(
    case,
    test_name,
    baseline_root,
    baseline_name,
):
    success = True
    reason = None
    below_threshold = False

    baseline_dir = os.path.join(
        baseline_root, baseline_name, case.get_value("CASEBASEID")
    )

    try:
        below_threshold, comment = perf_compare_memory_baseline(
            case, baseline_dir=baseline_dir
        )
    except FileNotFoundError as e:
        comment = f"Could not read memory usage file: {e!s}"
    except Exception as e:
        comment = f"Error comparing memory baseline: {e!s}"

    if below_threshold:
        logger.info("Memory usage diff appears to have been already resolved.")
    else:
        logger.info(comment)

        try:
            perf_write_baseline(case, baseline_dir, throughput=False)
        except Exception as e:
            success = False

            reason = (
                f"Failed to write baseline memory usage for test {test_name!r}: {e!s}"
            )

    return success, reason


###############################################################################
def bless_namelists(
    test_name,
    pes_file,
    baseline_name,
    baseline_root,
    new_test_root=None,
    new_test_id=None,
):
    ###############################################################################
    # Be aware that restart test will overwrite the original namelist files
    # with versions of the files that should not be blessed. This forces us to
    # re-run create_test.

    # Update namelist files
    logger.debug("Test '{}' had namelist diff".format(test_name))
    create_test_gen_args = " {} ".format(get_create_test_generate_args(baseline_name))

    if new_test_root is not None:
        create_test_gen_args += " --test-root={0} --output-root={0} ".format(
            new_test_root
        )
    if new_test_id is not None:
        create_test_gen_args += " -t {}".format(new_test_id)

    if pes_file is not None:
        create_test_gen_args += " --pesfile {}".format(pes_file)

    stat, out, _ = run_cmd(
        "{}/create_test {} --namelists-only {} --baseline-root {} -o".format(
            get_scripts_root(), test_name, create_test_gen_args, baseline_root
        ),
        combine_output=True,
    )
    if stat != 0:
        return False, "Namelist regen failed: '{}'".format(out)

    return True, None


def _load_system_test(case):
    """Instantiate the case's system test so its bless hook can be used.

    Args:
        case: Case of the test being blessed.

    Returns:
        SystemTestsCommon instance for the case's TESTCASE.

    Raises:
        CIMEError: If the test class cannot be found, imported or
            instantiated. Any failure is converted so ``bless_test_results``
            reports it as a per-test bless failure instead of aborting the
            whole run.
    """
    testcase = case.get_value("TESTCASE")

    try:
        return find_system_test(testcase, case)(case)
    except Exception as e:
        raise CIMEError(
            "Could not load system test {!r} for custom bless: {}".format(testcase, e)
        ) from e


def bless_history(
    test_name,
    case,
    baseline_name,
    baseline_root,
    system_test=None,
):
    """Bless the history-file baseline of a test.

    The work is delegated to the system test's ``bless_baseline_phase`` so
    that tests with non-standard baselines can customize the behavior.

    Args:
        test_name: Full name of the test being blessed.
        case: Case of the test being blessed.
        baseline_name: Name of the baseline, e.g. ``master``.
        baseline_root: Root directory of the baselines.
        system_test: Provides ``bless_baseline_phase``; resolved from case when None.

    Returns:
        Tuple of (success, reason). ``reason`` is None unless ``success``
        is False.
    """
    real_user = case.get_value("REALUSER")
    with EnvironmentContext(USER=real_user):

        if system_test is None:
            system_test = _load_system_test(case)

        success, reason = system_test.bless_baseline_phase(baseline_root, baseline_name)

        if not success:
            logger.warning("Hist file bless FAILED for test {}".format(test_name))

        return success, reason


def bless_test_results(
    baseline_name,
    baseline_root,
    test_root,
    compiler,
    test_id=None,
    namelists_only=False,
    hist_only=False,
    pes_file=None,
    bless_tests=None,
    no_skip_pass=False,
    lock_baselines=False,
    new_test_root=None,
    new_test_id=None,
    exclude=None,
    bless_tput=False,
    bless_mem=False,
    bless_perf=False,
    dry_run=False,
    verbose=False,
    **_,  # Capture all for extra
):
    if bless_perf:
        bless_mem = True
        bless_tput = True

    bless_all_non_perf = not (namelists_only | hist_only | bless_tput | bless_mem)
    is_perf_bless = bless_mem or bless_tput

    expect(
        not (is_perf_bless and hist_only) and not (is_perf_bless and namelists_only),
        "Do not mix performance and non-performance blesses",
    )

    test_status_files = get_test_status_files(test_root, compiler, test_id=test_id)

    # auto-adjust test-id if multiple rounds of tests were matched
    timestamps = set()
    for test_status_file in test_status_files:
        timestamp = os.path.basename(os.path.dirname(test_status_file)).split(".")[-1]
        timestamps.add(timestamp)

    if len(timestamps) > 1:
        logger.warning(
            "Multiple sets of tests were matched! Selected only most recent tests."
        )

    most_recent = sorted(timestamps)[-1]
    logger.info("Matched test batch is {}".format(most_recent))

    bless_tests_counts = []
    if bless_tests:
        bless_tests_counts = dict([(bless_test, 0) for bless_test in bless_tests])

    # compile excludes into single regex
    if exclude is not None:
        exclude = re.compile("|".join([f"({x})" for x in exclude]))

    broken_blesses = []
    for test_status_file in test_status_files:
        if not most_recent in test_status_file:
            logger.info("Skipping {}".format(test_status_file))
            continue

        test_dir = os.path.dirname(test_status_file)
        ts = TestStatus(test_dir=test_dir)
        test_name = ts.get_name()
        testopts = parse_test_name(test_name)[1]
        testopts = [] if testopts is None else testopts
        build_only = "B" in testopts
        # TODO test_name will never be None otherwise `parse_test_name` would raise an error
        if test_name is None:
            case_dir = os.path.basename(test_dir)
            test_name = CIME.utils.normalize_case_id(case_dir)
            if not bless_tests or match_any(test_name, bless_tests_counts):
                broken_blesses.append(
                    (
                        "unknown",
                        "test had invalid TestStatus file: '{}'".format(
                            test_status_file
                        ),
                    )
                )
                continue
            else:
                continue

        # Must pass tests to continue
        has_no_tests = bless_tests in [[], None]
        match_test_name = match_any(test_name, bless_tests_counts)
        excluded = exclude.search(test_name) if exclude else False

        if (not has_no_tests and not match_test_name) or excluded:
            logger.debug("Skipping {!r}".format(test_name))
            continue

        overall_result, phase = ts.get_overall_test_status(
            ignore_namelists=True,
            ignore_memleak=True,
            ignore_diffs=is_perf_bless,
            check_throughput=bless_tput,
            check_memory=bless_mem,
        )

        # See if we need to bless namelist
        if namelists_only or bless_all_non_perf:
            nl_bless = is_namelist_bless_needed(
                test_name, ts, broken_blesses, no_skip_pass, verbose
            )
        else:
            nl_bless = False

        hist_bless, tput_bless, mem_bless = [False] * 3

        # Skip if test is build only i.e. testopts contains "B"
        if not build_only:
            hist_bless = is_hist_bless_needed(
                test_name,
                ts,
                broken_blesses,
                overall_result,
                no_skip_pass,
                phase,
                verbose,
            ) and (hist_only or bless_all_non_perf)
            tput_bless = (
                bless_tput and ts.get_status(THROUGHPUT_PHASE) != TEST_PASS_STATUS
            )
            mem_bless = bless_mem and ts.get_status(MEMCOMP_PHASE) != TEST_PASS_STATUS

        expect(
            not ((nl_bless or hist_bless) and (tput_bless or mem_bless)),
            "Do not mix performance and non-performance blessing",
        )

        if not nl_bless and not hist_bless and not tput_bless and not mem_bless:
            # Only very minimal output is needed for no-op cases
            logger.info(
                f"NOTHING to bless for test: {test_name}, most recent result: {overall_result}"
            )

        else:
            # Report that we have discovered a blessable case
            logger.info(
                f"BLESSing results for test: {test_name}, most recent result: {overall_result}"
            )
            logger.info(f"  Case dir: {test_dir}")

            # Now, do the bless
            logger.debug("Determined blesses for {!r}".format(test_name))
            logger.debug("nl_bless     = {}".format(nl_bless))
            logger.debug("hist_bless   = {}".format(hist_bless))
            logger.debug("tput_bless   = {}".format(tput_bless))
            logger.debug("mem_bless    = {}".format(mem_bless))

            if dry_run:
                bless_types = []
                if nl_bless:
                    bless_types.append("namelists")
                if hist_bless:
                    bless_types.append("history")
                if tput_bless:
                    bless_types.append("throughput")
                if mem_bless:
                    bless_types.append("memory")
                logger.info(
                    "  DRY-RUN: would bless {} for test: {}".format(
                        ", ".join(bless_types), test_name
                    )
                )
            else:
                try:
                    _bless_test(
                        test_name,
                        test_dir,
                        baseline_name,
                        baseline_root,
                        nl_bless,
                        hist_bless,
                        tput_bless,
                        mem_bless,
                        lock_baselines,
                        pes_file,
                        new_test_root,
                        new_test_id,
                        verbose=verbose,
                    )
                except BlessError as e:
                    for reason in e:
                        broken_blesses.append((e.test_name, reason))
                except CIMEError as e:
                    broken_blesses.append((test_name, str(e)))

    # Emit a warning if items in bless_tests did not match anything
    if bless_tests:
        for bless_test, bless_count in bless_tests_counts.items():
            if bless_count == 0:
                logger.warning(
                    """
bless test arg '{}' did not match any tests in test_root {} with
compiler {} and test_id {}. It's possible that one of these arguments
had a mistake (likely compiler or testid).""".format(
                        bless_test, test_root, compiler, test_id
                    )
                )

    # Make sure user knows that some tests were not blessed
    success = True
    if broken_blesses:
        logger.warning(
            "###############################################################################"
        )
        logger.warning("THERE WERE FAILED ATTEMPTS TO BLESS TESTS:")

    for broken_bless, reason in broken_blesses:
        logger.warning(
            "  FAILED TO BLESS TEST: {}, reason {}".format(broken_bless, reason)
        )

        # If the user specifically requested this test be blessed OR
        # if not but the reason was not a SKIP
        if bless_tests or "(SKIP)" not in reason:
            success = False

    return success


def _bless_test(
    test_name,
    test_dir,
    baseline_name,
    baseline_root,
    nl_bless,
    hist_bless,
    tput_bless,
    mem_bless,
    lock_baselines,
    pes_file,
    new_test_root,
    new_test_id,
    verbose=False,
):
    with Case(test_dir) as case, _quiet(verbose):
        # Resolve baseline_name and baseline_root
        if baseline_name is None:
            baseline_name_resolved = case.get_value("BASELINE_NAME_CMP")
            if not baseline_name_resolved:
                cime_root = CIME.utils.get_cime_root()
                baseline_name_resolved = CIME.utils.get_current_branch(repo=cime_root)
        else:
            baseline_name_resolved = baseline_name

        if baseline_root is None:
            baseline_root_resolved = case.get_value("BASELINE_ROOT")
        else:
            baseline_root_resolved = baseline_root

        if baseline_name_resolved is None:
            raise BlessError(test_name, "Could not determine baseline name")

        if baseline_root_resolved is None:
            raise BlessError(test_name, "Could not determine baseline root")

        bless_errors = []

        # Bless namelists
        if nl_bless:
            success, reason = bless_namelists(
                test_name,
                pes_file,
                baseline_name_resolved,
                baseline_root_resolved,
                new_test_root=new_test_root,
                new_test_id=new_test_id,
            )
            if not success:
                bless_errors.append(reason)
            else:
                _report(verbose, "namelists", test_name)

        # Bless hist files
        if hist_bless:
            success, reason = bless_history(
                test_name,
                case,
                baseline_name_resolved,
                baseline_root_resolved,
            )

            if not success:
                bless_errors.append(reason)
            else:
                _report(verbose, "history", test_name)

        if tput_bless:
            success, reason = _bless_throughput(
                case,
                test_name,
                baseline_root_resolved,
                baseline_name_resolved,
            )

            if not success:
                bless_errors.append(reason)
            else:
                _report(verbose, "throughput", test_name)

        if mem_bless:
            success, reason = _bless_memory(
                case,
                test_name,
                baseline_root_resolved,
                baseline_name_resolved,
            )

            if not success:
                bless_errors.append(reason)
            else:
                _report(verbose, "memory", test_name)

        if lock_baselines:
            baseline_full_dir = os.path.join(
                baseline_root_resolved,
                baseline_name_resolved,
                case.get_value("CASEBASEID"),
            )
            stat, out, _ = run_cmd(
                f"chmod -R g-w {baseline_full_dir}", combine_output=True
            )
            if stat != 0:
                msg = f"Failed to lock baselines for {baseline_full_dir}:\n{out}"
                logger.warning(msg)

        if len(bless_errors) > 0:
            raise BlessError(test_name, bless_errors)


def _report(verbose: bool, what: str, test_name: str) -> None:
    """Emit the single summary line for a successful bless.

    Logging is normally silenced inside ``_bless_test`` when not verbose, so
    the line is emitted past that filter.

    Args:
        verbose: Whether verbose output is on; it then already has full detail.
        what: Kind of bless performed, e.g. ``namelists``.
        test_name: Test that was blessed.
    """
    if verbose:
        logger.info("  Blessed %s for test: %s", what, test_name)
        return

    previous = logging.root.manager.disable
    logging.disable(logging.NOTSET)
    try:
        logger.info("  Blessed %s for test: %s", what, test_name)
    finally:
        logging.disable(previous)


def is_namelist_bless_needed(
    test_name: str,
    ts: TestStatus,
    broken_blesses: List[Tuple[str, str]],
    no_skip_pass: bool,
    verbose: bool = False,
) -> bool:
    """Decide whether a test's namelists should be blessed.

    Namelists are generated by the SETUP phase, so a test whose SETUP phase
    did not pass is skipped and recorded in ``broken_blesses``.

    Args:
        test_name: Full name of the test.
        ts: Status of the test.
        broken_blesses: List of (test name, reason) updated when skipped.
        no_skip_pass: Bless even if the namelist comparison passed.
        verbose: Include the full phase status dump in the skip warning.

    Returns:
        True if the namelists should be blessed.
    """
    setup_result = ts.get_status(SETUP_PHASE)

    if setup_result != TEST_PASS_STATUS:
        reason = (
            "no setup phase (SKIP)"
            if setup_result is None
            else "setup phase did not pass (SKIP)"
        )
        broken_blesses.append((test_name, reason))
        _warn_skipped(test_name, "setup", ts, verbose)
        return False

    if no_skip_pass:
        return True

    return ts.get_status(NAMELIST_PHASE) != TEST_PASS_STATUS


def _warn_skipped(
    test_name: str, phase_name: str, ts: TestStatus, verbose: bool
) -> None:
    """Warn that a bless was skipped, with detail only when verbose."""
    if verbose:
        logger.warning(
            "Test '{}' {} phase did not pass, not safe to bless, test status = ...\n{}".format(
                test_name, phase_name, ts.phase_statuses_dump()
            )
        )
    else:
        logger.debug(
            "Test '{}' skipped: {} phase did not pass".format(test_name, phase_name)
        )


def is_hist_bless_needed(
    test_name: str,
    ts: TestStatus,
    broken_blesses: List[Tuple[str, str]],
    overall_result: Optional[str],
    no_skip_pass: bool,
    phase: Optional[str],
    verbose: bool = False,
) -> bool:
    needed = False

    run_result = ts.get_status(RUN_PHASE)

    if run_result is None:
        broken_blesses.append((test_name, "no run phase (SKIP)"))
        logger.debug("Test '{}' did not make it to run phase".format(test_name))
        needed = False
    elif run_result != TEST_PASS_STATUS:
        broken_blesses.append((test_name, "run phase did not pass (SKIP)"))
        _warn_skipped(test_name, "run", ts, verbose)
        needed = False
    elif overall_result == TEST_FAIL_STATUS:
        # Sometimes a test might fail only during the generate phase; e.g., if the user doesn't have
        # write permissions in the baseline directory. We still want to bless those tests.
        only_failed_generate = False
        if ts.get_status(GENERATE_PHASE) == TEST_FAIL_STATUS:
            only_failed_generate = True
            for p in ALL_PHASES:
                if p == GENERATE_PHASE:
                    continue
                phase_result = ts.get_status(p)
                if phase_result is TEST_FAIL_STATUS:
                    only_failed_generate = False
                    break
        if only_failed_generate:
            needed = True
        else:
            broken_blesses.append((test_name, "test did not pass (SKIP)"))
            if verbose:
                logger.warning(
                    "Test '{}' did not pass due to phase {}, not safe to bless, test status = ...\n{}".format(
                        test_name, phase, ts.phase_statuses_dump()
                    )
                )
            needed = False

    elif no_skip_pass:
        needed = True
    else:
        needed = ts.get_status(BASELINE_PHASE) != TEST_PASS_STATUS

    return needed
