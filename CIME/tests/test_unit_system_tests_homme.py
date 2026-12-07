#!/usr/bin/env python3

import re
from unittest import mock

from CIME.SystemTests.hommebaseclass import HommeBase


def create_homme_test():
    # Skip __init__, the bless hook only needs the case
    homme = HommeBase.__new__(HommeBase)
    homme._case = mock.MagicMock()
    homme._case.get_value.side_effect = {
        "CASEBASEID": "SMS.ne4_ne4.HOMME.docker_gnu",
    }.__getitem__

    return homme


class TestUnitHommeBase:
    @mock.patch("CIME.SystemTests.hommebaseclass.get_create_test_generate_args")
    @mock.patch("CIME.SystemTests.hommebaseclass.get_scripts_root")
    @mock.patch("CIME.SystemTests.hommebaseclass.run_cmd")
    def test_bless_baseline_phase(
        self, run_cmd, get_scripts_root, get_create_test_generate_args
    ):
        # Context
        homme = create_homme_test()

        # Mocks
        get_scripts_root.return_value = "/tmp/cime"
        get_create_test_generate_args.return_value = "-g -b master"
        run_cmd.return_value = (0, "", "")

        # Act
        success, reason = homme.bless_baseline_phase("/tmp/baselines", "master")

        # Assert
        assert success
        assert reason is None
        get_create_test_generate_args.assert_called_once_with("master")
        run_cmd.assert_called_once()
        assert re.fullmatch(
            r"/tmp/cime/create_test SMS\.ne4_ne4\.HOMME\.docker_gnu -g -b master"
            r" --baseline-root /tmp/baselines -o --wait",
            run_cmd.call_args[0][0],
        )
        assert run_cmd.call_args[1] == {"combine_output": True}

    @mock.patch("CIME.SystemTests.hommebaseclass.get_create_test_generate_args")
    @mock.patch("CIME.SystemTests.hommebaseclass.get_scripts_root")
    @mock.patch("CIME.SystemTests.hommebaseclass.run_cmd")
    def test_bless_baseline_phase_fail(
        self, run_cmd, get_scripts_root, get_create_test_generate_args
    ):
        # Context
        homme = create_homme_test()

        # Mocks
        get_scripts_root.return_value = "/tmp/cime"
        get_create_test_generate_args.return_value = "-g -b master"
        run_cmd.return_value = (1, "RUN FAIL for HOMME", "")

        # Act
        success, reason = homme.bless_baseline_phase("/tmp/baselines", "master")

        # Assert
        assert not success
        assert reason == "HOMME baseline regen failed: 'RUN FAIL for HOMME'"
