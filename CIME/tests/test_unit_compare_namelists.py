# Unit tests for CIME.compare_namelists: normalized_dict_compare, TOML comparison
# and is_namelist_file.
import sys

import pytest

from CIME.compare_namelists import (
    compare_namelist_files,
    is_namelist_file,
    normalized_dict_compare,
)
from CIME.core.exceptions import CIMEError

###############################################################################
# normalized_dict_compare
###############################################################################

CASE = "ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2"


@pytest.mark.parametrize("enable_ordered_seq_compare", [False, True])
def test_normalized_dict_compare_identical(enable_ordered_seq_compare):
    # Context
    data = {"a": 1, "b": {"c": "x"}, "d": [1, 2, 3]}

    # Act
    output = normalized_dict_compare(
        "top-level",
        data,
        dict(data),
        CASE,
        enable_ordered_seq_compare=enable_ordered_seq_compare,
    )

    # Assert
    assert output == ""


@pytest.mark.parametrize("enable_ordered_seq_compare", [False, True])
def test_normalized_dict_compare_value_mismatch(enable_ordered_seq_compare):
    # Context
    data1 = {"output_control": {"frequency": 9}}
    data2 = {"output_control": {"frequency": 8}}

    # Act
    output = normalized_dict_compare(
        "top-level",
        data1,
        data2,
        CASE,
        enable_ordered_seq_compare=enable_ordered_seq_compare,
    )

    # Assert
    assert output == "frequency had mismatched values, baseline=9, case=8\n"


@pytest.mark.parametrize("enable_ordered_seq_compare", [False, True])
def test_normalized_dict_compare_key_missing_in_case(enable_ordered_seq_compare):
    # Context
    data1 = {"fields": {"physics_gll": {}, "constant_fields": {}}}
    data2 = {"fields": {"physics_gll": {}}}

    # Act
    output = normalized_dict_compare(
        "top-level",
        data1,
        data2,
        CASE,
        enable_ordered_seq_compare=enable_ordered_seq_compare,
    )

    # Assert
    assert "fields baseline has keys not in case: {'constant_fields'}\n" == output


@pytest.mark.parametrize("enable_ordered_seq_compare", [False, True])
def test_normalized_dict_compare_key_missing_in_baseline(enable_ordered_seq_compare):
    # Context
    data1 = {"fields": {"physics_gll": {}}}
    data2 = {"fields": {"physics_gll": {}, "constant_fields": {}}}

    # Act
    output = normalized_dict_compare(
        "top-level",
        data1,
        data2,
        CASE,
        enable_ordered_seq_compare=enable_ordered_seq_compare,
    )

    # Assert
    assert "fields case has keys not in baseline: {'constant_fields'}\n" == output


@pytest.mark.parametrize("enable_ordered_seq_compare", [False, True])
def test_normalized_dict_compare_mismatched_types(enable_ordered_seq_compare):
    # Context
    data1 = {"a": 1}
    data2 = {"a": "1"}

    # Act
    output = normalized_dict_compare(
        "top-level",
        data1,
        data2,
        CASE,
        enable_ordered_seq_compare=enable_ordered_seq_compare,
    )

    # Assert
    assert output == (
        "For a, data does not have the same type. "
        "Baseline=<class 'int'>, case=<class 'str'>\n"
    )


def test_normalized_dict_compare_list_items():
    # Context
    data1 = {"field_names": ["T_mid", "p_int"]}
    data2 = {"field_names": ["T_mid", "p_mid"]}

    # Act
    output = normalized_dict_compare(
        "top-level", data1, data2, CASE, enable_ordered_seq_compare=False
    )

    # Assert
    assert "field_names baseline has list items not in case: {'p_int'}\n" in output
    assert "field_names case has list items not in baseline: {'p_mid'}\n" in output


def test_normalized_dict_compare_list_order_insensitive():
    # Context
    data1 = {"field_names": ["T_mid", "p_int", "tracers"]}
    data2 = {"field_names": ["p_int", "tracers", "T_mid"]}

    # Act
    output = normalized_dict_compare(
        "top-level", data1, data2, CASE, enable_ordered_seq_compare=False
    )

    # Assert
    assert output == ""


@pytest.mark.parametrize("enable_ordered_seq_compare", [False, True])
def test_normalized_dict_compare_string_mismatch(enable_ordered_seq_compare):
    # Context
    data1 = {"averaging_type": "average"}
    data2 = {"averaging_type": "instant"}

    # Act
    output = normalized_dict_compare(
        "top-level",
        data1,
        data2,
        CASE,
        enable_ordered_seq_compare=enable_ordered_seq_compare,
    )

    # Assert
    assert (
        output
        == "averaging_type had mismatched values, baseline='average', case='instant'\n"
    )


def test_normalized_dict_compare_ordered_tuple():
    """Verify that ordered comparison covers tuples as well as lists."""
    # Context
    data1 = {"levels": (1, 2)}
    data2 = {"levels": (2, 1)}

    # Act
    output = normalized_dict_compare(
        "top-level", data1, data2, CASE, enable_ordered_seq_compare=True
    )

    # Assert
    assert "levels[0] had mismatched values" in output


###############################################################################
# TOML comparison through compare_namelist_files
###############################################################################


def _write_golden_and_test_tomls(tmp_path, golden_text, test_text):
    golden_file = tmp_path / "golden_toml"
    test_file = tmp_path / "test_toml"
    golden_file.write_text(golden_text)
    test_file.write_text(test_text)
    return str(golden_file), str(test_file)


def test_toml_whitespace_handling(tmp_path):
    """Verify that TOML comparison ignores arbitrary whitespace and comments when matching key-value pairs."""
    # Context
    golden_file, test_file = _write_golden_and_test_tomls(
        tmp_path,
        "[route_opt]\nvalue = 5\n# a comment\n",
        "   [ route_opt ]    \n        value      =       5\n",
    )

    # Act
    is_equal, diff_report = compare_namelist_files(golden_file, test_file)

    # Assert
    # tomllib discards "# a comment" while parsing, so it cannot cause a mismatch.
    assert is_equal, diff_report


def test_toml_compare_diff(tmp_path):
    """Verify that TOML comparison correctly detects and reports mismatched key-value values."""
    # Context
    golden_file, test_file = _write_golden_and_test_tomls(
        tmp_path,
        '[route_opt]\nvalue = 5\n\n[physics]\nmethod = "IRF"\n',
        '[route_opt]\nvalue = 5\n\n[physics]\nmethod = "MC"\n',
    )

    # Act
    is_equal, diff_report = compare_namelist_files(golden_file, test_file)

    # Assert
    assert not is_equal
    assert "method had mismatched values" in diff_report


# Each tuple is one test run: TOML array literals for the golden and test files.
@pytest.mark.parametrize(
    ("golden_toml_array", "test_toml_array"),
    [
        ("[1, 2]", "[2, 1]"),  # order changed
        ("[1]", "[1, 1]"),  # item repeated
        ("[1]", '["1"]'),  # same text, different type
    ],
)
def test_toml_array_order_count_and_type(tmp_path, golden_toml_array, test_toml_array):
    """Verify that TOML arrays are compared in order, by length and by item type, not as sets of strings."""
    # Context
    golden_file, test_file = _write_golden_and_test_tomls(
        tmp_path, f"outputs = {golden_toml_array}\n", f"outputs = {test_toml_array}\n"
    )

    # Act
    is_equal, diff_report = compare_namelist_files(golden_file, test_file)

    # Assert
    assert not is_equal
    assert "outputs" in diff_report


###############################################################################
# is_namelist_file
###############################################################################


def test_is_namelist_file_fortran_namelist(tmp_path):
    """Verify that a Fortran namelist file is recognized as a namelist file."""
    # Context
    nml_file = tmp_path / "drv_in"
    nml_file.write_text("&nml\n  val = 1\n/\n")

    # Act / Assert
    assert is_namelist_file(str(nml_file))


def test_is_namelist_file_underscore_toml(tmp_path):
    """Verify TOML files ending in _toml (such as mizuroute_toml) are recognized as namelist files, so NLCOMP routes them to _compare_tomls."""
    # Context
    toml_file = tmp_path / "mizuroute_toml"
    toml_file.write_text("[route_opt]\nvalue = 5\n")

    # Act / Assert
    assert is_namelist_file(str(toml_file))


def test_is_namelist_file_toml_extension(tmp_path):
    """Verify TOML files with a toml extension (such as mizuroute.toml) are recognized as namelist files, so NLCOMP routes them to _compare_tomls."""
    # Context
    toml_file = tmp_path / "mizuroute.toml"
    toml_file.write_text("[route_opt]\nvalue = 5\n")

    # Act / Assert
    assert is_namelist_file(str(toml_file))


def test_is_namelist_file_not_a_namelist(tmp_path):
    """Verify that a file that does not start like a namelist is not a namelist file."""
    # Context
    text_file = tmp_path / "some_file"
    text_file.write_text("just some text\n")

    # Act / Assert
    assert not is_namelist_file(str(text_file))


def test_is_namelist_file_malformed_namelist(tmp_path):
    """Verify that a parse error after a namelist group is raised, not reported as 'not a namelist'."""
    # Context
    nml_file = tmp_path / "drv_in"
    nml_file.write_text("&nml\n  val = 1\n/\njunk\n")

    # Act / Assert
    with pytest.raises(CIMEError, match="did not begin a namelist"):
        is_namelist_file(str(nml_file))


def test_is_namelist_file_missing_file(tmp_path):
    """Verify that a missing file raises a CIMEError rather than an AssertionError."""
    # Context
    missing_file = tmp_path / "does_not_exist"

    # Act / Assert
    with pytest.raises(CIMEError, match="File not found"):
        is_namelist_file(str(missing_file))


def test_is_namelist_file_toml_without_parser(tmp_path, monkeypatch):
    """Verify that a _toml file raises a CIMEError, not an AssertionError, when no TOML parser is available."""
    # Context
    toml_file = tmp_path / "mizuroute_toml"
    toml_file.write_text("[route_opt]\nvalue = 5\n")

    # Mocks
    # A None entry in sys.modules makes the import raise ImportError.
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)

    # Act / Assert
    with pytest.raises(CIMEError, match="neither tomllib nor tomli is available"):
        is_namelist_file(str(toml_file))
