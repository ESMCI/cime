# Unit tests for CIME.compare_namelists TOML comparison functions.
from CIME.compare_namelists import compare_namelist_files, is_namelist_file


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
