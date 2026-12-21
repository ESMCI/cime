import logging
import os
import re
from collections.abc import Sequence

from CIME.core.exceptions import CIMEError
from CIME.utils import expect

logger = logging.getLogger(__name__)

# pragma pylint: disable=unsubscriptable-object


class NotANamelistFileError(CIMEError):
    """A file's contents could not be recognized as a Fortran namelist."""


###############################################################################
def _normalize_lists(value_str):
    ###############################################################################
    """
    >>> _normalize_lists("'one two' 'three four'")
    "'one two','three four'"
    >>> _normalize_lists("'one two'   'three four'")
    "'one two','three four'"
    >>> _normalize_lists("'one two' ,  'three four'")
    "'one two','three four'"
    >>> _normalize_lists("'one two'")
    "'one two'"
    >>> _normalize_lists("1 2  3, 4 ,  5")
    '1,2,3,4,5'
    >>> _normalize_lists("2, 2*13")
    '2,2*13'
    >>> _normalize_lists("'DMS -> 1.0 * value.nc'")
    "'DMS -> 1.0 * value.nc'"
    >>> _normalize_lists("1.0* value.nc")
    '1.0*value.nc'
    >>> _normalize_lists("1.0*value.nc")
    '1.0*value.nc'
    """
    # Handle special case "value * value" which should not be treated as list
    parsed = re.match(r"^([^*=->\s]*)\s*(\*)\s*(.*)$", value_str)
    if parsed is not None:
        value_str = "".join(parsed.groups())
    result = ""
    inside_quotes = False
    idx = 0
    while idx < len(value_str):
        value_c = value_str[idx]
        if value_c == "'":
            inside_quotes = not inside_quotes
            result += value_c
            idx += 1
        elif value_c.isspace() or value_c == ",":
            if inside_quotes:
                result += value_c
                idx += 1
            else:
                result += ","
                idx += 1
                while idx < len(value_str):
                    value_c = value_str[idx]
                    if not value_c.isspace() and value_c != ",":
                        break
                    idx += 1
        else:
            result += value_c
            idx += 1

    return result


###############################################################################
def _interpret_value(value_str, filename):
    ###############################################################################
    """
    >>> _interpret_value("one", "foo")
    'one'
    >>> _interpret_value("one, two", "foo")
    ['one', 'two']
    >>> _interpret_value("3*1.0", "foo")
    ['1.0', '1.0', '1.0']
    >>> _interpret_value("'DMS -> value.nc'", "foo")
    {'DMS': 'value.nc'}
    >>> _interpret_value("'DMS -> 1.0 * value.nc'", "foo")
    {'DMS': '1.0*value.nc'}
    >>> _interpret_value("'DMS -> 1.0* value.nc'", "foo")
    {'DMS': '1.0*value.nc'}
    """
    comma_re = re.compile(r"\s*,\s*")
    dict_re = re.compile(r"^'(\S+)\s*->\s*(\S+|(?:\S+\s*\*\s*\S+))\s*'")

    value_str = _normalize_lists(value_str)

    tokens = [item.strip() for item in comma_re.split(value_str) if item.strip() != ""]
    if "->" in value_str:
        # dict
        rv = {}
        for token in tokens:
            m = dict_re.match(token)
            expect(
                m is not None,
                "In file '{}', Dict entry '{}' does not match expected format".format(
                    filename, token
                ),
            )
            k, v = m.groups()
            rv[k] = _interpret_value(v, filename)

        return rv
    else:
        new_tokens = []
        for token in tokens:
            if "*" in token:
                try:
                    # the following ensure that the following to namelist settings trigger a match
                    # nmlvalue = 1,1,1 versus nmlvalue = 3*1
                    sub_tokens = [item.strip() for item in token.split("*")]
                    expect(
                        len(sub_tokens) == 2,
                        "Incorrect usage of multiplication in token '{}'".format(token),
                    )
                    new_tokens.extend([sub_tokens[1]] * int(sub_tokens[0]))
                except Exception:
                    # User probably did not intend to use the * operator as a namelist multiplier
                    new_tokens.append(token)
            else:
                new_tokens.append(token)

        if "," in value_str or len(new_tokens) > 1:
            return new_tokens
        else:
            return new_tokens[0]


###############################################################################
def _parse_namelists(namelist_lines, filename):
    ###############################################################################
    """
    Return data in form: {namelist -> {key -> value} }.
      value can be an int, string, list, or dict

    >>> teststr = '''&nml
    ...   val = 'foo'
    ...   aval = 'one','two', 'three'
    ...   maval = 'one', 'two',
    ...       'three', 'four'
    ...   dval = 'one->two', 'three -> four'
    ...   mdval = 'one   -> two',
    ...           'three -> four',
    ...           'five -> six'
    ...   nval = 1850
    ... /
    ...
    ... # Hello
    ...
    ...   &nml2
    ...   val2 = .false.
    ... /
    ... '''
    >>> _parse_namelists(teststr.splitlines(), 'foo')
    {'nml': {'val': "'foo'", 'aval': ["'one'", "'two'", "'three'"], 'maval': ["'one'", "'two'", "'three'", "'four'"], 'dval': {'one': 'two', 'three': 'four'}, 'mdval': {'one': 'two', 'three': 'four', 'five': 'six'}, 'nval': '1850'}, 'nml2': {'val2': '.false.'}}

    >>> teststr = '''&fire_emis_nl
    ... fire_emis_factors_file = 'fire_emis_factors_c140116.nc'
    ... fire_emis_specifier = 'bc_a1 = BC', 'pom_a1 = 1.4*OC', 'pom_a2 = A*B*C', 'SO2 = SO2'
    ... /
    ... '''
    >>> _parse_namelists(teststr.splitlines(), 'foo')
    {'fire_emis_nl': {'fire_emis_factors_file': "'fire_emis_factors_c140116.nc'", 'fire_emis_specifier': ["'bc_a1 = BC'", "'pom_a1 = 1.4*OC'", "'pom_a2 = A*B*C'", "'SO2 = SO2'"]}}

    >>> _parse_namelists('blah', 'foo') # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
        ...
    NotANamelistFileError: ERROR: File 'foo' does not appear to be a Fortran namelist file (YAML and TOML files are recognized only by a .yaml, .yml, .toml or _toml filename suffix)

    >>> teststr = '''&nml
    ... val = 'one', 'two',
    ... val2 = 'three'
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo') # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
        ...
    CIMEError: ERROR: In file 'foo', Incomplete multiline variable: 'val'

    >>> teststr = '''&nml
    ... val = 'one', 'two',
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo') # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
        ...
    CIMEError: ERROR: In file 'foo', Incomplete multiline variable: 'val'

    >>> teststr = '''&nml
    ... val = 'one', 'two',
    ...       'three -> four'
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo') # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
        ...
    CIMEError: ERROR: In file 'foo', multiline list variable 'val' had dict entries

    >>> teststr = '''&nml
    ... val = 2, 2*13
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo')
    {'nml': {'val': ['2', '13', '13']}}

    >>> teststr = '''&nml
    ... val = 2 2 3
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo')
    {'nml': {'val': ['2', '2', '3']}}

    >>> teststr = '''&nml
    ... val =  'a brown cow' 'a red hen'
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo')
    {'nml': {'val': ["'a brown cow'", "'a red hen'"]}}

    >>> teststr = '''&nml
    ... val = 1
    ... /
    ... &nml
    ... val = 2
    ... /
    ... &nml
    ... val = 3
    ... /'''
    >>> _parse_namelists(teststr.splitlines(), 'foo')
    {'nml': {'val': '1'}, 'nml__2': {'val': '2'}, 'nml__3': {'val': '3'}}
    """

    comment_re = re.compile(r"^[#!]")
    namelist_re = re.compile(r"^&(\S+)$")
    name_re = re.compile(r"^([^\s=']+)\s*=\s*(.+)$")
    rcline_re = re.compile(r"^([^&\s':]+)\s*:\s*(.+)$")

    rv = {}
    current_namelist = None
    multiline_variable = None  # (name, value)
    for line in namelist_lines:

        line = line.strip()
        line = line.replace('"', "'")

        logger.debug("Parsing line: '{}'".format(line))

        if line == "" or comment_re.match(line) is not None:
            logger.debug("  Line was whitespace or comment, skipping.")
            continue

        rcline = rcline_re.match(line)
        if rcline is not None:
            # Defining a variable (AKA name)
            name, value = rcline.groups()

            logger.debug("  Parsing variable '{}' with data '{}'".format(name, value))

            if "seq_maps.rc" not in rv:
                rv["seq_maps.rc"] = {}

            expect(
                name not in rv["seq_maps.rc"],
                "In file '{}', Duplicate name: '{}'".format(filename, name),
            )
            rv["seq_maps.rc"][name] = value

        elif current_namelist is None:
            # Must start a namelist
            expect(
                multiline_variable is None,
                "In file '{}', Incomplete multiline variable: '{}'".format(
                    filename,
                    multiline_variable[0] if multiline_variable is not None else "",
                ),
            )

            # Unfortunately, other tools were using the old compare_namelists.pl script
            # to compare files that are not namelist files. We need a special error
            # to signify this event
            if namelist_re.match(line) is None:
                expect(
                    rv != {},
                    "File '{}' does not appear to be a Fortran namelist file "
                    "(YAML and TOML files are recognized only by a .yaml, .yml, .toml "
                    "or _toml filename suffix)".format(filename),
                    exc_type=NotANamelistFileError,
                )
                expect(
                    False,
                    "In file '{}', Line '{}' did not begin a namelist as expected".format(
                        filename, line
                    ),
                )

            current_namelist = namelist_re.match(line).groups()[0]
            # The Fortran standard allows multiple namelist groups with the
            # same name (read sequentially). Use positional suffixes to
            # distinguish them while preserving order for comparison.
            if current_namelist in rv:
                count = 2
                while "{}__{}".format(current_namelist, count) in rv:
                    count += 1
                current_namelist = "{}__{}".format(current_namelist, count)

            rv[current_namelist] = {}

            logger.debug("  Starting namelist '{}'".format(current_namelist))

        elif line == "/":
            # Ends a namelist
            logger.debug("  Ending namelist '{}'".format(current_namelist))

            expect(
                multiline_variable is None,
                "In file '{}', Incomplete multiline variable: '{}'".format(
                    filename,
                    multiline_variable[0] if multiline_variable is not None else "",
                ),
            )

            current_namelist = None

        elif name_re.match(line):
            # Defining a variable (AKA name)
            name, value_str = name_re.match(line).groups()

            logger.debug(
                "  Parsing variable '{}' with data '{}'".format(name, value_str)
            )

            expect(
                multiline_variable is None,
                "In file '{}', Incomplete multiline variable: '{}'".format(
                    filename,
                    multiline_variable[0] if multiline_variable is not None else "",
                ),
            )
            expect(
                name not in rv[current_namelist],
                "In file '{}', Duplicate name: '{}'".format(filename, name),
            )

            real_value = _interpret_value(value_str, filename)

            rv[current_namelist][name] = real_value
            logger.debug("    Adding value: {}".format(real_value))

            if line.endswith(","):
                # Value will continue on in subsequent lines
                multiline_variable = (name, real_value)

                logger.debug("    Var is multiline...")

        elif multiline_variable is not None:
            # Continuation of list or dict variable
            current_value = multiline_variable[1]
            logger.debug(
                "  Continuing multiline variable '{}' with data '{}'".format(
                    multiline_variable[0], line
                )
            )

            real_value = _interpret_value(line, filename)
            if type(current_value) is list:
                expect(
                    type(real_value) is not dict,
                    "In file '{}', multiline list variable '{}' had dict entries".format(
                        filename, multiline_variable[0]
                    ),
                )
                real_value = real_value if type(real_value) is list else [real_value]
                current_value.extend(real_value)

            elif type(current_value) is dict:
                expect(
                    type(real_value) is dict,
                    "In file '{}', multiline dict variable '{}' had non-dict entries".format(
                        filename, multiline_variable[0]
                    ),
                )
                current_value.update(real_value)

            else:
                expect(
                    False,
                    "In file '{}', Continuation should have been for list or dict, instead it was: '{}'".format(
                        filename, type(current_value)
                    ),
                )

            logger.debug("    Adding value: {}".format(real_value))

            if not line.endswith(","):
                # Completed
                multiline_variable = None

                logger.debug("    Terminating multiline variable")

        else:
            expect(
                False, "In file '{}', Unrecognized line: '{}'".format(filename, line)
            )

    return rv


###############################################################################
def _normalize_string_value(name, value, case):
    ###############################################################################
    """
    Some of the string in namelists will contain data that's inherently prone
    to diffs, like file paths, etc. This function attempts to normalize that
    data so that it will not cause diffs.
    """
    # Any occurance of case must be normalized because test-ids might not match
    if case is not None:
        case_re = re.compile(r"{}[.]([GC]+)[.]([^./\s]+)".format(case))
        value = case_re.sub("{}.ACTION.TESTID".format(case), value)

    if name in ["runid", "model_version", "username", "logfile"]:
        # Don't even attempt to diff these, we don't care
        return name.upper()
    elif ":" in value:
        items = value.split(":")
        items = [_normalize_string_value(name, item, case) for item in items]
        return ":".join(items)
    elif "/" in value:
        # Handle special format scale*path, normalize the path and reconstruct
        parsed = re.match(r"^([^*]+\*)(/[^/]+)*", value)
        if parsed is not None and len(parsed.groups()) == 2:
            items = list(parsed.groups())
            items[1] = os.path.basename(items[1])
            return "".join(items)

        # File path, just return the basename unless its a seq_maps.rc mapping
        # mapname or maptype
        if "mapname" not in name and "maptype" not in name:
            return os.path.basename(value)
        else:
            return value
    else:
        return value


###############################################################################
def _compare_values(name, gold_value, comp_value, case):
    ###############################################################################
    """
    Compare values for a specific variable in a namelist.

    Returns comments

    Note there will only be comments if values did not match
    """
    comments = ""
    if type(gold_value) != type(comp_value):
        comments += "  variable '{}' did not have expected type '{}', instead is type '{}'\n".format(
            name, type(gold_value), type(comp_value)
        )
        return comments

    if type(gold_value) is list:
        # Note, list values remain order sensitive
        for idx, gold_value_list_item in enumerate(gold_value):
            if idx < len(comp_value):
                comments += _compare_values(
                    "{} list item {:d}".format(name, idx),
                    gold_value_list_item,
                    comp_value[idx],
                    case,
                )
            else:
                comments += "  list variable '{}' missing value {}\n".format(
                    name, gold_value_list_item
                )

        if len(comp_value) > len(gold_value):
            for comp_value_list_item in comp_value[len(gold_value) :]:
                comments += "  list variable '{}' has extra value {}\n".format(
                    name, comp_value_list_item
                )

    elif type(gold_value) is dict:
        for key, gold_value_dict_item in gold_value.items():
            if key in comp_value:
                comments += _compare_values(
                    "{} dict item {}".format(name, key),
                    gold_value_dict_item,
                    comp_value[key],
                    case,
                )
            else:
                comments += (
                    "  dict variable '{}' missing key {} with value {}\n".format(
                        name, key, gold_value_dict_item
                    )
                )

        for key in comp_value:
            if key not in gold_value:
                comments += (
                    "  dict variable '{}' has extra key {} with value {}\n".format(
                        name, key, comp_value[key]
                    )
                )

    else:
        expect(
            isinstance(gold_value, str),
            "Unexpected type found: '{}'".format(type(gold_value)),
        )
        norm_gold_value = _normalize_string_value(name, gold_value, case)
        norm_comp_value = _normalize_string_value(name, comp_value, case)

        if norm_gold_value != norm_comp_value:
            comments += "  BASE: {} = {}\n".format(name, norm_gold_value)
            comments += "  COMP: {} = {}\n".format(name, norm_comp_value)

    return comments


###############################################################################
def _compare_namelists(gold_namelists, comp_namelists, case):
    ###############################################################################
    """
    Compare two namelists. Print diff information if any.
    Returns comments
    Note there will only be comments if the namelists were not an exact match

    Expect args in form: {namelist -> {key -> value} }.
      value can be an int, string, list, or dict

    >>> teststr = '''&nml
    ...   val = 'foo'
    ...   aval = 'one','two', 'three'
    ...   maval = 'one', 'two', 'three', 'four'
    ...   dval = 'one -> two', 'three -> four'
    ...   mdval = 'one -> two', 'three -> four', 'five -> six'
    ...   nval = 1850
    ... /
    ... &nml2
    ...   val2 = .false.
    ... /
    ... '''
    >>> _compare_namelists(_parse_namelists(teststr.splitlines(), 'foo'), _parse_namelists(teststr.splitlines(), 'bar'), None)
    ''
    >>> teststr1 = '''&nml1
    ...   val11 = 'foo'
    ... /
    ... &nml2
    ...   val21 = 'foo'
    ...   val22 = 'foo', 'bar', 'baz'
    ...   val23 = 'baz'
    ...   val24 = '1 -> 2', '2 -> 3', '3 -> 4'
    ... /
    ... &nml3
    ...   val3 = .false.
    ... /'''
    >>> teststr2 = '''&nml01
    ...   val11 = 'foo'
    ... /
    ... &nml2
    ...   val21 = 'foo0'
    ...   val22 = 'foo', 'bar0', 'baz'
    ...   val230 = 'baz'
    ...   val24 = '1 -> 20', '2 -> 3', '30 -> 4'
    ... /
    ... &nml3
    ...   val3 = .false.
    ... /'''
    >>> comments = _compare_namelists(_parse_namelists(teststr1.splitlines(), 'foo'), _parse_namelists(teststr2.splitlines(), 'bar'), None)
    >>> print(comments)
    Missing namelist: nml1
    Differences in namelist 'nml2':
      BASE: val21 = 'foo'
      COMP: val21 = 'foo0'
      BASE: val22 list item 1 = 'bar'
      COMP: val22 list item 1 = 'bar0'
      missing variable: 'val23'
      BASE: val24 dict item 1 = 2
      COMP: val24 dict item 1 = 20
      dict variable 'val24' missing key 3 with value 4
      dict variable 'val24' has extra key 30 with value 4
      found extra variable: 'val230'
    Found extra namelist: nml01
    <BLANKLINE>

    >>> teststr1 = '''&rad_cnst_nl
    ... icecldoptics           = 'mitchell'
    ... logfile                = 'cpl.log.150514-001533'
    ... case_name              = 'ERB.f19_g16.B1850C5.sandiatoss3_intel.C.150513-230221'
    ... runid                  = 'FOO'
    ... model_version          = 'cam5_3_36'
    ... username               = 'jgfouca'
    ... iceopticsfile          = '/projects/ccsm/inputdata/atm/cam/physprops/iceoptics_c080917.nc'
    ... liqcldoptics           = 'gammadist'
    ... liqopticsfile          = '/projects/ccsm/inputdata/atm/cam/physprops/F_nwvl200_mu20_lam50_res64_t298_c080428.nc'
    ... mode_defs              = 'mam3_mode1:accum:=', 'A:num_a1:N:num_c1:num_mr:+',
    ...   'A:so4_a1:N:so4_c1:sulfate:/projects/ccsm/inputdata/atm/cam/physprops/sulfate_rrtmg_c080918.nc:+', 'A:pom_a1:N:pom_c1:p-organic:/projects/ccsm/inputdata/atm/cam/physprops/ocpho_rrtmg_c101112.nc:+',
    ...   'A:soa_a1:N:soa_c1:s-organic:/projects/ccsm/inputdata/atm/cam/physprops/ocphi_rrtmg_c100508.nc:+', 'A:bc_a1:N:bc_c1:black-c:/projects/ccsm/inputdata/atm/cam/physprops/bcpho_rrtmg_c100508.nc:+',
    ...   'A:dst_a1:N:dst_c1:dust:/projects/ccsm/inputdata/atm/cam/physprops/dust4_rrtmg_c090521.nc:+', 'A:ncl_a1:N:ncl_c1:seasalt:/projects/ccsm/inputdata/atm/cam/physprops/ssam_rrtmg_c100508.nc',
    ...   'mam3_mode2:aitken:=', 'A:num_a2:N:num_c2:num_mr:+',
    ...   'A:so4_a2:N:so4_c2:sulfate:/projects/ccsm/inputdata/atm/cam/physprops/sulfate_rrtmg_c080918.nc:+', 'A:soa_a2:N:soa_c2:s-organic:/projects/ccsm/inputdata/atm/cam/physprops/ocphi_rrtmg_c100508.nc:+',
    ...   'A:ncl_a2:N:ncl_c2:seasalt:/projects/ccsm/inputdata/atm/cam/physprops/ssam_rrtmg_c100508.nc', 'mam3_mode3:coarse:=',
    ...   'A:num_a3:N:num_c3:num_mr:+', 'A:dst_a3:N:dst_c3:dust:/projects/ccsm/inputdata/atm/cam/physprops/dust4_rrtmg_c090521.nc:+',
    ...   'A:ncl_a3:N:ncl_c3:seasalt:/projects/ccsm/inputdata/atm/cam/physprops/ssam_rrtmg_c100508.nc:+', 'A:so4_a3:N:so4_c3:sulfate:/projects/ccsm/inputdata/atm/cam/physprops/sulfate_rrtmg_c080918.nc'
    ... rad_climate            = 'A:Q:H2O', 'N:O2:O2', 'N:CO2:CO2',
    ...   'N:ozone:O3', 'N:N2O:N2O', 'N:CH4:CH4',
    ...   'N:CFC11:CFC11', 'N:CFC12:CFC12', 'M:mam3_mode1:/projects/ccsm/inputdata/atm/cam/physprops/mam3_mode1_rrtmg_c110318.nc',
    ...   'M:mam3_mode2:/projects/ccsm/inputdata/atm/cam/physprops/mam3_mode2_rrtmg_c110318.nc', 'M:mam3_mode3:/projects/ccsm/inputdata/atm/cam/physprops/mam3_mode3_rrtmg_c110318.nc'
    ... /'''
    >>> teststr2 = '''&rad_cnst_nl
    ... icecldoptics           = 'mitchell'
    ... logfile                = 'cpl.log.150514-2398745'
    ... case_name              = 'ERB.f19_g16.B1850C5.sandiatoss3_intel.C.150513-1274213'
    ... runid                  = 'BAR'
    ... model_version          = 'cam5_3_36'
    ... username               = 'hudson'
    ... iceopticsfile          = '/something/else/inputdata/atm/cam/physprops/iceoptics_c080917.nc'
    ... liqcldoptics           = 'gammadist'
    ... liqopticsfile          = '/something/else/inputdata/atm/cam/physprops/F_nwvl200_mu20_lam50_res64_t298_c080428.nc'
    ... mode_defs              = 'mam3_mode1:accum:=', 'A:num_a1:N:num_c1:num_mr:+',
    ...   'A:so4_a1:N:so4_c1:sulfate:/something/else/inputdata/atm/cam/physprops/sulfate_rrtmg_c080918.nc:+', 'A:pom_a1:N:pom_c1:p-organic:/something/else/inputdata/atm/cam/physprops/ocpho_rrtmg_c101112.nc:+',
    ...   'A:soa_a1:N:soa_c1:s-organic:/something/else/inputdata/atm/cam/physprops/ocphi_rrtmg_c100508.nc:+', 'A:bc_a1:N:bc_c1:black-c:/something/else/inputdata/atm/cam/physprops/bcpho_rrtmg_c100508.nc:+',
    ...   'A:dst_a1:N:dst_c1:dust:/something/else/inputdata/atm/cam/physprops/dust4_rrtmg_c090521.nc:+', 'A:ncl_a1:N:ncl_c1:seasalt:/something/else/inputdata/atm/cam/physprops/ssam_rrtmg_c100508.nc',
    ...   'mam3_mode2:aitken:=', 'A:num_a2:N:num_c2:num_mr:+',
    ...   'A:so4_a2:N:so4_c2:sulfate:/something/else/inputdata/atm/cam/physprops/sulfate_rrtmg_c080918.nc:+', 'A:soa_a2:N:soa_c2:s-organic:/something/else/inputdata/atm/cam/physprops/ocphi_rrtmg_c100508.nc:+',
    ...   'A:ncl_a2:N:ncl_c2:seasalt:/something/else/inputdata/atm/cam/physprops/ssam_rrtmg_c100508.nc', 'mam3_mode3:coarse:=',
    ...   'A:num_a3:N:num_c3:num_mr:+', 'A:dst_a3:N:dst_c3:dust:/something/else/inputdata/atm/cam/physprops/dust4_rrtmg_c090521.nc:+',
    ...   'A:ncl_a3:N:ncl_c3:seasalt:/something/else/inputdata/atm/cam/physprops/ssam_rrtmg_c100508.nc:+', 'A:so4_a3:N:so4_c3:sulfate:/something/else/inputdata/atm/cam/physprops/sulfate_rrtmg_c080918.nc'
    ... rad_climate            = 'A:Q:H2O', 'N:O2:O2', 'N:CO2:CO2',
    ...   'N:ozone:O3', 'N:N2O:N2O', 'N:CH4:CH4',
    ...   'N:CFC11:CFC11', 'N:CFC12:CFC12', 'M:mam3_mode1:/something/else/inputdata/atm/cam/physprops/mam3_mode1_rrtmg_c110318.nc',
    ...   'M:mam3_mode2:/something/else/inputdata/atm/cam/physprops/mam3_mode2_rrtmg_c110318.nc', 'M:mam3_mode3:/something/else/inputdata/atm/cam/physprops/mam3_mode3_rrtmg_c110318.nc'
    ... /'''
    >>> _compare_namelists(_parse_namelists(teststr1.splitlines(), 'foo'), _parse_namelists(teststr2.splitlines(), 'bar'), 'ERB.f19_g16.B1850C5.sandiatoss3_intel')
    ''
    >>> teststr1 = '''&nml
    ... csw_specifier = 'DMS -> 1.0 * value.nc'
    ... /'''
    >>> _compare_namelists(_parse_namelists(teststr1.splitlines(), 'foo'),\
    _parse_namelists(teststr1.splitlines(), 'foo'), "case")
    ''
    >>> teststr2 = '''&nml
    ... csw_specifier = 'DMS -> 2.0 * value.nc'
    ... /'''
    >>> comments = _compare_namelists(_parse_namelists(teststr1.splitlines(), 'foo'),\
    _parse_namelists(teststr2.splitlines(), 'foo'), "case")
    >>> print(comments)
      BASE: csw_specifier dict item DMS = 1.0*value.nc
      COMP: csw_specifier dict item DMS = 2.0*value.nc
    <BLANKLINE>
    >>> teststr2 = '''&nml
    ... csw_specifier = 'DMS -> 1.0 * other.nc'
    ... /'''
    >>> comments = _compare_namelists(_parse_namelists(teststr1.splitlines(), 'foo'),\
    _parse_namelists(teststr2.splitlines(), 'foo'), "case")
    >>> print(comments)
      BASE: csw_specifier dict item DMS = 1.0*value.nc
      COMP: csw_specifier dict item DMS = 1.0*other.nc
    <BLANKLINE>

    >>> gold = '''&nml
    ... val = 1
    ... /
    ... &nml
    ... val = 2
    ... /
    ... &nml
    ... val = 3
    ... /'''
    >>> comp = '''&nml
    ... val = 1
    ... /
    ... &nml
    ... val = 20
    ... /'''
    >>> comments = _compare_namelists(_parse_namelists(gold.splitlines(), 'g'),\
    _parse_namelists(comp.splitlines(), 'c'), None)
    >>> print(comments)
      BASE: val = 2
      COMP: val = 20
    Missing namelist: nml (occurrence 3)
    <BLANKLINE>
    """

    def _display_name(namelist):
        """Translate internal 'nml__3' to 'nml (occurrence 3)'."""
        if "__" in namelist:
            parts = namelist.rsplit("__", 1)
            if parts[1].isdigit():
                return "{} (occurrence {})".format(parts[0], parts[1])
        return namelist

    different_namelists = {}
    for namelist, gold_names in gold_namelists.items():
        if namelist not in comp_namelists:
            different_namelists[namelist] = [
                "Missing namelist: {}\n".format(_display_name(namelist))
            ]
        else:
            comp_names = comp_namelists[namelist]
            for name, gold_value in gold_names.items():
                if name not in comp_names:
                    different_namelists.setdefault(namelist, []).append(
                        "  missing variable: '{}'\n".format(name)
                    )
                else:
                    comp_value = comp_names[name]
                    comments = _compare_values(name, gold_value, comp_value, case)
                    if comments != "":
                        different_namelists.setdefault(namelist, []).append(comments)

            for name in comp_names:
                if name not in gold_names:
                    different_namelists.setdefault(namelist, []).append(
                        "  found extra variable: '{}'\n".format(name)
                    )

    for namelist in comp_namelists:
        if namelist not in gold_namelists:
            different_namelists[namelist] = [
                "Found extra namelist: {}\n".format(_display_name(namelist))
            ]

    comments = ""
    for namelist, nlcomment in different_namelists.items():
        if len(nlcomment) == 1:
            comments += nlcomment[0]
        else:
            comments += "Differences in namelist '{}':\n".format(
                _display_name(namelist)
            )
            comments += "".join(nlcomment)

    return comments


###############################################################################
def _is_non_string_sequence(value):
    ###############################################################################
    """
    True for lists, tuples and other sequences; False for str and bytes, which
    are sequences too but are compared as single values.
    """
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes))


###############################################################################
def normalized_dict_compare(keyname, data1, data2, case, enable_ordered_seq_compare):
    ###############################################################################
    r"""
    Recursively compare contents of dicts, normalize values (but not keys)

    keyname: label for data1/data2 in the returned report; the recursion
    passes each dict key, and top-level callers pass "top-level"
    enable_ordered_seq_compare: compare sequences element by element (order,
    length and item types matter) instead of as sets of normalized strings

    >>> data1 = {'averaging_type': 'average', 'fields': {'physics_gll': {'field_names': ['T_mid', 'tracers', 'horiz_winds', 'p_int', 'pseudo_density', 'p_mid']}}, 'filename_prefix': 'ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2.G.20250922_110259_eeywbj.scream.phys.h', 'output_control': {'frequency': 9, 'frequency_units': 'nsteps', 'skip_t0_output': False}, 'skip_t0_output': False}
    >>> data2 = {'averaging_type': 'average', 'fields': {'physics_gll': {'field_names': ['T_mid', 'p_int', 'tracers', 'horiz_winds', 'pseudo_density', 'p_mid']}}, 'filename_prefix': 'ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2.C.20250922_110260_easdfa.scream.phys.h', 'output_control': {'frequency': 9, 'frequency_units': 'nsteps', 'skip_t0_output': False}, 'skip_t0_output': False}
    >>> normalized_dict_compare("top-level", data1, data2, 'ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2', False)
    ''
    >>> data2 = {'averaging_type': 'average', 'fields': {'physics_gll': {'field_names': ['T_mid', 'p_int', 'tracers', 'horiz_winds', 'pseudo_density', 'p_mid']}}, 'filename_prefix': 'ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2.C.20250922_110260_easdfa.scream.phys.h', 'output_control': {'frequency': 8, 'frequency_units': 'nsteps', 'skip_t0_output': False}, 'skip_t0_output': False}
    >>> normalized_dict_compare("top-level", data1, data2, 'ERS_Ln9.ne4_ne4.F2000-SCREAMv1-AQP1.mappy_gnu.eamxx-output-preset-2', False)
    'frequency had mismatched values, baseline=9, case=8\n'
    >>>
    """
    # if data1 and data2 aren't even the same type, we must stop
    if type(data1) != type(data2):
        return f"For {keyname}, data does not have the same type. Baseline={type(data1)}, case={type(data2)}\n"

    comments = ""
    if isinstance(data1, dict):
        keys1 = set(data1.keys())
        keys2 = set(data2.keys())
        one_not_two = keys1.difference(keys2)
        two_not_one = keys2.difference(keys1)
        if one_not_two:
            comments += f"{keyname} baseline has keys not in case: {one_not_two}\n"
        if two_not_one:
            comments += f"{keyname} case has keys not in baseline: {two_not_one}\n"

        # Keys in only one dict are reported above; recurse into the shared ones.
        for key in data1:
            if key in data2:
                comments += normalized_dict_compare(
                    key, data1[key], data2[key], case, enable_ordered_seq_compare
                )

    elif _is_non_string_sequence(data1) and enable_ordered_seq_compare:
        if len(data1) != len(data2):
            comments += f"{keyname} had mismatched lengths, baseline={len(data1)}, case={len(data2)}\n"
        else:
            # Recurse into each pair of elements, labeled keyname[index] in the report.
            for index, (item1, item2) in enumerate(zip(data1, data2)):
                comments += normalized_dict_compare(
                    f"{keyname}[{index}]",
                    item1,
                    item2,
                    case,
                    enable_ordered_seq_compare,
                )

    elif _is_non_string_sequence(data1):
        list1 = set(
            [_normalize_string_value(keyname, str(item), case) for item in data1]
        )
        list2 = set(
            [_normalize_string_value(keyname, str(item), case) for item in data2]
        )

        one_not_two = list1.difference(list2)
        two_not_one = list2.difference(list1)
        if one_not_two:
            comments += (
                f"{keyname} baseline has list items not in case: {one_not_two}\n"
            )
        if two_not_one:
            comments += (
                f"{keyname} case has list items not in baseline: {two_not_one}\n"
            )

    elif isinstance(data1, str):
        norm1 = _normalize_string_value(keyname, data1, case)
        norm2 = _normalize_string_value(keyname, data2, case)
        if norm1 != norm2:
            comments += (
                f"{keyname} had mismatched values, baseline='{norm1}', case='{norm2}'\n"
            )

    else:
        if data1 != data2:
            comments += (
                f"{keyname} had mismatched values, baseline={data1}, case={data2}\n"
            )

    return comments


class Array(list):
    def __init__(self, vals, t):
        super().__init__(t(v) for v in vals)


class Bools(Array):
    def __init__(self, vals):
        Array.__init__(self, vals, bool)


class Ints(Array):
    def __init__(self, vals):
        Array.__init__(self, vals, int)


class Floats(Array):
    def __init__(self, vals):
        Array.__init__(self, vals, float)


class Strings(Array):
    def __init__(self, vals):
        Array.__init__(self, vals, str)


###############################################################################
def array_constructor(loader, node):
    ###############################################################################
    entries = loader.construct_sequence(node)
    if node.tag == "!bools":
        return Bools(entries)
    elif node.tag == "!ints":
        return Ints(entries)
    elif node.tag == "!floats":
        return Floats(entries)
    elif node.tag == "!strings":
        return Strings(entries)
    else:
        raise ValueError(f"Invalid node tag={node.tag} for array constructor.")


###############################################################################
def _compare_yamls(gold_file, compare_file, case):
    ###############################################################################
    """
    Compare contents of two YAML files
    """
    # If we have cases producing YAML files, we can probably safely assume we have
    # pyyaml available to us.
    import yaml

    # Add array parsing knowledge to yaml loader
    loader = yaml.SafeLoader
    loader.add_constructor("!bools", array_constructor)
    loader.add_constructor("!ints", array_constructor)
    loader.add_constructor("!floats", array_constructor)
    loader.add_constructor("!strings", array_constructor)

    with open(gold_file, "r") as f1, open(compare_file, "r") as f2:
        data1 = yaml.load(f1, Loader=loader)
        data2 = yaml.load(f2, Loader=loader)

    return normalized_dict_compare(
        keyname="top-level",
        data1=data1,
        data2=data2,
        case=case,
        enable_ordered_seq_compare=False,
    )


###############################################################################
def _compare_tomls(gold_file, compare_file, case):
    ###############################################################################
    """
    Compare contents of two TOML files
    """
    # Note tomllib is part of Python 3.11+, and Python 3.10 reached end-of-life in Oct 2026.
    # Don't remove this tomli backport until CIME requires Python 3.11+.
    # Imported here so only TOML comparisons need it (see setup.py install_requires).
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib
        except ImportError:
            raise CIMEError(
                "Cannot compare TOML files because neither tomllib nor tomli is available. "
                "Please install tomli or upgrade to Python 3.11+ for TOML support."
            ) from None

    with open(gold_file, "rb") as f1, open(compare_file, "rb") as f2:
        data1 = tomllib.load(f1)
        data2 = tomllib.load(f2)

    return normalized_dict_compare(
        keyname="top-level",
        data1=data1,
        data2=data2,
        case=case,
        enable_ordered_seq_compare=True,
    )


###############################################################################
def compare_namelist_files(gold_file, compare_file, case=None):
    ###############################################################################
    """
    Returns (is_match, comments)
    """
    expect(os.path.exists(gold_file), "File not found: {}".format(gold_file))
    expect(os.path.exists(compare_file), "File not found: {}".format(compare_file))

    if gold_file.endswith(".yaml") or gold_file.endswith(".yml"):
        comments = _compare_yamls(gold_file, compare_file, case)
    elif gold_file.endswith("_toml") or gold_file.endswith(".toml"):
        comments = _compare_tomls(gold_file, compare_file, case)
    else:
        gold_namelists = _parse_namelists(open(gold_file, "r").readlines(), gold_file)
        comp_namelists = _parse_namelists(
            open(compare_file, "r").readlines(), compare_file
        )
        comments = _compare_namelists(gold_namelists, comp_namelists, case)

    return comments == "", comments


###############################################################################
def is_namelist_file(file_path: str) -> bool:
    ###############################################################################
    """Check whether a file is a "namelist" file that compare_namelist_files can compare.

    Args:
        file_path: Path to the file to check.

    Returns:
        True if the file is a file that compare_namelist_files can compare;
        False otherwise.

    Raises:
        Exception: Any error from compare_namelist_files other than
            NotANamelistFileError; for example, if the file does not exist,
            or appears to be a namelist file but cannot be parsed.
    """
    try:
        # Compare the file with itself, so that it is parsed by exactly the
        # same code that NLCOMP will use to compare it.
        compare_namelist_files(file_path, file_path)
    except NotANamelistFileError:
        return False
    return True
