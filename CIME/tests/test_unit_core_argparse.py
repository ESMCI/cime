"""Unit tests for CIME.core.argparse."""

import argparse

import pytest

from CIME import utils
from CIME.core import argparse as core_argparse


def test_deprecate_action_legacy_export() -> None:
    assert utils.deprecate_action is core_argparse.deprecate_action


def test_deprecate_action_argparse_behavior() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--old", choices=["valid"], action=core_argparse.deprecate_action("!")
    )

    assert parser.parse_args([]).old is None
    with pytest.raises(DeprecationWarning, match=r"^--old is deprecated!$"):
        parser.parse_args(["--old", "valid"])
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--old", "invalid"])
    assert exc.value.code == 2
