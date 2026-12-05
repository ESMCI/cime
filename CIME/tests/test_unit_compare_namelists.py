# Unit tests for CIME.compare_namelists TOML comparison functions.
import unittest
import tempfile
import os

from CIME.compare_namelists import compare_namelist_files, is_namelist_file


class TestCompareNamelists(unittest.TestCase):
    def _write_golden_and_test_tomls(self, golden_text, test_text):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        golden_file = os.path.join(tmp_dir.name, "golden_toml")
        test_file = os.path.join(tmp_dir.name, "test_toml")
        with open(golden_file, "w") as f:
            f.write(golden_text)
        with open(test_file, "w") as f:
            f.write(test_text)
        return golden_file, test_file

    def test_toml_whitespace_handling(self):
        """Verify that TOML comparison ignores arbitrary whitespace and comments when matching key-value pairs."""
        golden_file, test_file = self._write_golden_and_test_tomls(
            "[route_opt]\nvalue = 5\n# a comment\n",
            "   [ route_opt ]    \n        value      =       5\n",
        )

        is_equal, diff_report = compare_namelist_files(golden_file, test_file)
        # tomllib discards "# a comment" while parsing, so it cannot cause a mismatch.
        self.assertTrue(is_equal, diff_report)

    def test_toml_compare_diff(self):
        """Verify that TOML comparison correctly detects and reports mismatched key-value values."""
        golden_file, test_file = self._write_golden_and_test_tomls(
            '[route_opt]\nvalue = 5\n\n[physics]\nmethod = "IRF"\n',
            '[route_opt]\nvalue = 5\n\n[physics]\nmethod = "MC"\n',
        )

        is_equal, diff_report = compare_namelist_files(golden_file, test_file)
        self.assertFalse(is_equal)
        self.assertIn("method had mismatched values", diff_report)

    def test_underscore_toml_extension(self):
        """Verify TOML files ending in _toml (such as mizuroute_toml) are recognized as namelist files, so NLCOMP routes them to _compare_tomls."""
        content = "[route_opt]\nvalue = 5\n"
        golden_file, _ = self._write_golden_and_test_tomls(content, content)

        self.assertTrue(is_namelist_file(golden_file))
