# Unit tests for CIME.compare_namelists: normalized_dict_compare and TOML comparison.
from CIME.compare_namelists import (
    compare_namelist_files,
    is_namelist_file,
    normalized_dict_compare,
)


###############################################################################
# normalized_dict_compare
###############################################################################

CASE = "ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2"


def test_normalized_dict_compare_identical():
    # Context
    data = {"a": 1, "b": {"c": "x"}, "d": [1, 2, 3]}

    # Act
    output = normalized_dict_compare("top-level", data, dict(data), CASE)

    # Assert
    assert output == ""


def test_normalized_dict_compare_value_mismatch():
    # Context
    data1 = {"output_control": {"frequency": 9}}
    data2 = {"output_control": {"frequency": 8}}

    # Act
    output = normalized_dict_compare("top-level", data1, data2, CASE)

    # Assert
    assert output == "frequency had mismatched values, baseline=9, case=8\n"


def test_normalized_dict_compare_key_missing_in_case():
    # Context
    data1 = {"fields": {"physics_gll": {}, "constant_fields": {}}}
    data2 = {"fields": {"physics_gll": {}}}

    # Act
    output = normalized_dict_compare("top-level", data1, data2, CASE)

    # Assert
    assert "fields baseline has keys not in case: {'constant_fields'}\n" == output


def test_normalized_dict_compare_key_missing_in_baseline():
    # Context
    data1 = {"fields": {"physics_gll": {}}}
    data2 = {"fields": {"physics_gll": {}, "constant_fields": {}}}

    # Act
    output = normalized_dict_compare("top-level", data1, data2, CASE)

    # Assert
    assert "fields case has keys not in baseline: {'constant_fields'}\n" == output


def test_normalized_dict_compare_mismatched_types():
    # Context
    data1 = {"a": 1}
    data2 = {"a": "1"}

    # Act
    output = normalized_dict_compare("top-level", data1, data2, CASE)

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
    output = normalized_dict_compare("top-level", data1, data2, CASE)

    # Assert
    assert "field_names baseline has list items not in case: {'p_int'}\n" in output
    assert "field_names case has list items not in baseline: {'p_mid'}\n" in output


def test_normalized_dict_compare_list_order_insensitive():
    # Context
    data1 = {"field_names": ["T_mid", "p_int", "tracers"]}
    data2 = {"field_names": ["p_int", "tracers", "T_mid"]}

    # Act
    output = normalized_dict_compare("top-level", data1, data2, CASE)

    # Assert
    assert output == ""


def test_normalized_dict_compare_string_mismatch():
    # Context
    data1 = {"averaging_type": "average"}
    data2 = {"averaging_type": "instant"}

    # Act
    output = normalized_dict_compare("top-level", data1, data2, CASE)

    # Assert
    assert (
        output
        == "averaging_type had mismatched values, baseline='average', case='instant'\n"
    )


###############################################################################
# TOML comparison through compare_namelist_files and is_namelist_file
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


def test_underscore_toml_extension(tmp_path):
    """Verify TOML files ending in _toml (such as mizuroute_toml) are recognized as namelist files, so NLCOMP routes them to _compare_tomls."""
    # Context
    content = "[route_opt]\nvalue = 5\n"
    golden_file, _ = _write_golden_and_test_tomls(tmp_path, content, content)

    # Act / Assert
    assert is_namelist_file(golden_file)
