"""
Library for case.setup.
case_setup is a member of class Case from file case.py
"""

import errno
import logging
import os
import shutil
import re

from CIME.BuildTools.configure import (
    copy_depends_files,
    generate_env_mach_specific,
)
from CIME.config import Config
from CIME.gitinterface import GitInterface
from CIME.locked_files import check_lockedfiles, lock_file, is_locked, unlock_file
from CIME.status import append_case_status, run_and_log_case_status
from CIME.test_status import (
    SETUP_PHASE,
    TEST_FAIL_STATUS,
    TEST_PASS_STATUS,
    TEST_PEND_STATUS,
    TestStatus,
)
from CIME.user_mod_support import SHELL_COMMANDS_POST_SETUP
from CIME.utils import (
    CIMEError,
    batch_jobid,
    copy_local_macros_to_dir,
    expect,
    file_contains_python_function,
    get_batch_script_for_job,
    import_from_file,
    run_cmd_no_fail,
    safe_copy,
)
from CIME.XML.machines import Machines

logger = logging.getLogger(__name__)


###############################################################################
def _get_cmake_includes(cmake_file_path):
    """
    Extract include() statements from a cmake file.

    Args:
        cmake_file_path: Path to the cmake file to parse.

    Returns:
        List of include file paths found in the cmake file.
    """
    includes = []
    if not os.path.isfile(cmake_file_path):
        return includes

    try:
        with open(cmake_file_path, "r") as f:
            content = f.read()
    except (IOError, OSError):
        return includes

    # Match include() statements
    # Handles: include(filename), include(${VAR}/filename), include(${VAR}), etc.
    # We look for patterns like: include(...)
    pattern = r"include\s*\(\s*([^)]+)\s*\)"
    matches = re.findall(pattern, content, re.IGNORECASE)

    for m in matches:
        # Remove quotes if present
        include_path = m.strip().strip('"').strip("'")

        # Skip variable-only references (like ${CMAKE_MODULE_PATH})
        # but keep mixed references (like ${VAR}/filename.cmake)
        if "${" in include_path and not any(
            include_path.endswith(ext) for ext in [".cmake", ".txt"]
        ):
            continue

        # Replace simple variable references we can handle
        include_path = include_path.replace("${CMAKE_CURRENT_SOURCE_DIR}", ".")
        include_path = include_path.replace("${CMAKE_CURRENT_LIST_DIR}", ".")

        includes.append(include_path)

    return includes


###############################################################################
def _copy_cmake_includes_recursive(source_file_path, dest_dir, visited=None):
    """
    Recursively copy a cmake file and all its includes to the destination directory.

    Args:
        source_file_path: Path to the cmake file to copy (full path).
        dest_dir: Destination directory for copied files.
        visited: Set of already processed files to avoid infinite recursion.
    """
    if visited is None:
        visited = set()

    # Normalize the path
    source_dir = os.path.dirname(source_file_path)
    source_file_path = os.path.abspath(source_file_path)

    # Check if already visited to avoid infinite recursion
    if source_file_path in visited:
        return

    visited.add(source_file_path)

    # Copy the current file if it exists and isn't already in destination
    if os.path.isfile(source_file_path):
        dest_file_path = os.path.join(dest_dir, os.path.basename(source_file_path))
        if not os.path.exists(dest_file_path):
            safe_copy(source_file_path, dest_dir)

        # Get includes from this file
        includes = _get_cmake_includes(source_file_path)

        # Recursively process each include
        for include in includes:
            # Handle relative paths
            if include.startswith("./"):
                include = include[2:]

            include_path = os.path.abspath(os.path.join(source_dir, include))
            if (
                not os.path.isfile(include_path)
                and not os.path.splitext(include_path)[1]
            ):
                include_path += ".cmake"

            # Check if file exists and is within or related to source_dir
            if os.path.isfile(include_path):
                _copy_cmake_includes_recursive(include_path, dest_dir, visited)


###############################################################################
def _build_usernl_files(case, model, comp):
    ###############################################################################
    """
    Create user_nl_xxx files, expects cwd is caseroot
    """
    model = model.upper()
    if model == "DRV":
        model_file = case.get_value("CONFIG_CPL_FILE")
    else:
        model_file = case.get_value("CONFIG_{}_FILE".format(model))
    expect(
        model_file is not None,
        "Could not locate CONFIG_{}_FILE in config_files.xml".format(model),
    )
    model_dir = os.path.dirname(model_file)

    expect(
        os.path.isdir(model_dir),
        "cannot find cime_config directory {} for component {}".format(model_dir, comp),
    )
    comp_interface = case.get_value("COMP_INTERFACE")
    multi_driver = case.get_value("MULTI_DRIVER")
    ninst = 1

    if multi_driver:
        ninst_max = case.get_value("NINST_MAX")
        if comp_interface != "nuopc" and model not in ("DRV", "CPL", "ESP"):
            ninst_model = case.get_value("NINST_{}".format(model))
            expect(
                ninst_model == ninst_max,
                "MULTI_DRIVER mode, all components must have same NINST value.  NINST_{} != {}".format(
                    model, ninst_max
                ),
            )
    if comp == "cpl":
        if not os.path.exists("user_nl_cpl"):
            safe_copy(os.path.join(model_dir, "user_nl_cpl"), ".")
    else:
        if comp_interface == "nuopc":
            ninst = case.get_value("NINST")
        elif ninst == 1:
            ninst = case.get_value("NINST_{}".format(model))
        default_nlfile = "user_nl_{}".format(comp)
        model_nl = os.path.join(model_dir, default_nlfile)
        user_nl_list = _get_user_nl_list(case, default_nlfile, model_dir)

        # Note that, even if there are multiple elements of user_nl_list (i.e., we are
        # creating multiple user_nl files for this component with different names), all of
        # them will start out as copies of the single user_nl_comp file in the model's
        # source tree - unless the file has _stream in its name
        for nlfile in user_nl_list:
            if ninst > 1:
                for inst_counter in range(1, ninst + 1):
                    inst_nlfile = "{}_{:04d}".format(nlfile, inst_counter)
                    if not os.path.exists(inst_nlfile):
                        # If there is a user_nl_foo in the case directory, copy it
                        # to user_nl_foo_INST; otherwise, copy the original
                        # user_nl_foo from model_dir
                        if os.path.exists(nlfile):
                            safe_copy(nlfile, inst_nlfile)
                        elif "_stream" in nlfile:
                            safe_copy(os.path.join(model_dir, nlfile), inst_nlfile)
                        elif os.path.exists(model_nl):
                            safe_copy(model_nl, inst_nlfile)
            else:
                # ninst = 1
                if not os.path.exists(nlfile):
                    if "_stream" in nlfile:
                        safe_copy(os.path.join(model_dir, nlfile), nlfile)
                    elif os.path.exists(model_nl):
                        safe_copy(model_nl, nlfile)


###############################################################################
def _get_user_nl_list(case, default_nlfile, model_dir):
    """Get a list of user_nl files needed by this component

    Typically, each component has a single user_nl file: user_nl_comp. However, some
    components use multiple user_nl files. These components can define a function in
    cime_config/buildnml named get_user_nl_list, which returns a list of user_nl files
    that need to be staged in the case directory. For example, in a run where CISM is
    modeling both Antarctica and Greenland, its get_user_nl_list function will return
    ['user_nl_cism', 'user_nl_cism_ais', 'user_nl_cism_gris'].

    If that function is NOT defined in the component's buildnml, then we return the given
    default_nlfile.

    """
    # Check if buildnml is present in the expected location, and if so, whether it
    # contains the function "get_user_nl_list"; if so, we'll import the module and call
    # that function; if not, we'll fall back on the default value.
    buildnml_path = os.path.join(model_dir, "buildnml")
    has_function = False
    if os.path.isfile(buildnml_path) and file_contains_python_function(
        buildnml_path, "get_user_nl_list"
    ):
        has_function = True

    if has_function:
        comp_buildnml = import_from_file("comp_buildnml", buildnml_path)
        return comp_buildnml.get_user_nl_list(case)
    else:
        return [default_nlfile]


###############################################################################
def _create_macros_cmake(
    caseroot, cmake_macros_dir, mach_obj, compiler, case_cmake_path
):
    ###############################################################################
    macros_cmake_path = os.path.join(caseroot, "Macros.cmake")
    if not os.path.isfile(macros_cmake_path):
        safe_copy(os.path.join(cmake_macros_dir, "Macros.cmake"), caseroot)

    if not os.path.exists(case_cmake_path):
        os.mkdir(case_cmake_path)

    # This impl is coupled to contents of Macros.cmake
    os_ = mach_obj.get_value("OS")
    mach = mach_obj.get_machine_name()
    deprecated = "{}_{}.cmake".format(compiler, mach)
    macros = [
        "universal.cmake",
        os_ + ".cmake",
        compiler + ".cmake",
        "{}_{}.cmake".format(os_, compiler),
        mach + ".cmake",
        "{}_{}.cmake".format(mach, compiler),
        deprecated,
        "CMakeLists.txt",
    ]
    for macro in macros:
        repo_macro = os.path.join(cmake_macros_dir, macro)
        mach_repo_macro = os.path.join(cmake_macros_dir, "..", mach, macro)
        case_macro = os.path.join(case_cmake_path, macro)
        if not os.path.exists(case_macro):
            copied = False
            copied_path = None
            if os.path.exists(mach_repo_macro):
                safe_copy(mach_repo_macro, case_cmake_path)
                copied = True
                copied_path = mach_repo_macro
            elif os.path.exists(repo_macro):
                safe_copy(repo_macro, case_cmake_path)
                copied = True
                copied_path = repo_macro

            if copied and macro == deprecated:
                logger.warning(
                    "\nWARNING: Macros of the form COMPILER_MACHINE.cmake are deprecated "
                    "and should be replaced with the form MACHINE_COMPILER.cmake\n"
                )

            # Recursively copy any includes from the copied file
            if copied and copied_path and copied_path.endswith(".cmake"):
                _copy_cmake_includes_recursive(copied_path, case_cmake_path)

    copy_depends_files(mach, mach_obj.machines_dir, caseroot, compiler, os_)


###############################################################################
def _create_macros(
    case, mach_obj, caseroot, compiler, mpilib, debug, comp_interface, sysos
):
    ###############################################################################
    """
    creates the Macros.make, Depends.compiler, Depends.machine, Depends.machine.compiler
    and env_mach_specific.xml if they don't already exist.
    """
    reread = not os.path.isfile("env_mach_specific.xml")
    new_cmake_macros_dir = case.get_value("CMAKE_MACROS_DIR")

    if reread:
        case.flush()
        generate_env_mach_specific(
            caseroot,
            mach_obj,
            compiler,
            mpilib,
            debug,
            comp_interface,
            sysos,
            False,
            threaded=case.get_build_threaded(),
            noenv=True,
        )
        case.read_xml()

    case_cmake_path = os.path.join(caseroot, "cmake_macros")

    _create_macros_cmake(
        caseroot, new_cmake_macros_dir, mach_obj, compiler, case_cmake_path
    )
    copy_local_macros_to_dir(
        case_cmake_path, extra_machdir=case.get_value("EXTRA_MACHDIR")
    )


###############################################################################
def _run_post_setup_shell_commands(case, caseroot, reset=False, test_mode=False):
    ###############################################################################
    """Run user_mods shell_commands_post_setup after case.setup completes.

    The commands run the first time case.setup completes and again on every
    reset (case.setup --reset, including the resets system tests perform
    internally). A plain re-run of case.setup skips them. The executed file is
    copied to LockedFiles as the record of having run; remove that copy to force
    the commands to run on the next plain case.setup. create_clone copies the
    hook but not that record, so each clone runs the commands on its own setup.
    """
    sc_file = os.path.join(caseroot, SHELL_COMMANDS_POST_SETUP)
    if not os.path.isfile(sc_file):
        return

    if not reset and is_locked(SHELL_COMMANDS_POST_SETUP, caseroot):
        logger.info(
            "{} has already been run for this case, skipping (use case.setup --reset to run it again)".format(
                SHELL_COMMANDS_POST_SETUP
            )
        )
        return

    # The commands may change xml files via xmlchange, so write out pending
    # changes first and re-read everything afterwards.
    case.flush()
    unlock_file(SHELL_COMMANDS_POST_SETUP, caseroot)
    run_cmd_no_fail(sc_file, from_dir=caseroot, verbose=True)
    lock_file(SHELL_COMMANDS_POST_SETUP, caseroot)
    case.read_xml()

    # The commands may have changed inputs to the namelists, so regenerate them
    # (and CaseDocs), as case.setup did before running the commands
    if (
        test_mode or Config.instance().case_setup_generate_namelist
    ) and not case.get_value("NONLOCAL"):
        case.create_namelists()


###############################################################################
def _case_setup_impl(
    case, caseroot, clean=False, test_mode=False, reset=False, keep=None
):
    ###############################################################################
    os.chdir(caseroot)

    non_local = case.get_value("NONLOCAL")

    models = case.get_values("COMP_CLASSES")
    mach = case.get_value("MACH")
    compiler = case.get_value("COMPILER")
    debug = case.get_value("DEBUG")
    mpilib = case.get_value("MPILIB")
    sysos = case.get_value("OS")
    comp_interface = case.get_value("COMP_INTERFACE")
    extra_machines_dir = case.get_value("EXTRA_MACHDIR")

    expect(mach is not None, "xml variable MACH is not set")

    mach_obj = Machines(machine=mach, extra_machines_dir=extra_machines_dir)

    # Check that $DIN_LOC_ROOT exists or can be created:
    if not non_local:
        din_loc_root = case.get_value("DIN_LOC_ROOT")
        testcase = case.get_value("TESTCASE")

        if not os.path.isdir(din_loc_root):
            try:
                os.makedirs(din_loc_root)
            except OSError as e:
                if e.errno == errno.EACCES:
                    logger.info("Invalid permissions to create {}".format(din_loc_root))

        expect(
            not (not os.path.isdir(din_loc_root) and testcase != "SBN"),
            "inputdata root is not a directory or is not readable: {}".format(
                din_loc_root
            ),
        )

    # Remove batch scripts
    if reset or clean:
        # clean setup-generated files
        batch_script = get_batch_script_for_job(case.get_primary_job())
        files_to_clean = [
            batch_script,
            "env_mach_specific.xml",
            "Macros.make",
            "Macros.cmake",
            "cmake_macros",
        ]
        for file_to_clean in files_to_clean:
            if os.path.exists(file_to_clean) and not (keep and file_to_clean in keep):
                if os.path.isdir(file_to_clean):
                    shutil.rmtree(file_to_clean)
                else:
                    os.remove(file_to_clean)
                logger.info("Successfully cleaned {}".format(file_to_clean))

        if not test_mode:
            # rebuild the models (even on restart)
            case.set_value("BUILD_COMPLETE", False)

        # Cannot leave case in bad state (missing env_mach_specific.xml)
        if clean and not os.path.isfile("env_mach_specific.xml"):
            case.flush()
            generate_env_mach_specific(
                caseroot,
                mach_obj,
                compiler,
                mpilib,
                debug,
                comp_interface,
                sysos,
                False,
                threaded=case.get_build_threaded(),
                noenv=True,
            )
            case.read_xml()

    if not clean:
        if not non_local:
            case.load_env()

        _create_macros(
            case, mach_obj, caseroot, compiler, mpilib, debug, comp_interface, sysos
        )

        # Set tasks to 1 if mpi-serial library
        if mpilib == "mpi-serial":
            case.set_value("NTASKS", 1)

        # Check ninst.
        # In CIME there can be multiple instances of each component model (an ensemble) NINST is the instance of that component.
        comp_interface = case.get_value("COMP_INTERFACE")
        if comp_interface == "nuopc":
            ninst = case.get_value("NINST")
        else:
            ninst = 1

        multi_driver = case.get_value("MULTI_DRIVER")
        for comp in models:
            ntasks = case.get_value("NTASKS_{}".format(comp))
            if comp == "CPL":
                continue
            if comp_interface != "nuopc":
                ninst = case.get_value("NINST_{}".format(comp))

            if multi_driver:
                if comp_interface != "nuopc":
                    expect(
                        case.get_value("NINST_LAYOUT_{}".format(comp)) == "concurrent",
                        "If multi_driver is TRUE, NINST_LAYOUT_{} must be concurrent".format(
                            comp
                        ),
                    )
                case.set_value("NTASKS_PER_INST_{}".format(comp), ntasks)
            else:
                if ninst > ntasks:
                    if ntasks == 1:
                        case.set_value("NTASKS_{}".format(comp), ninst)
                        ntasks = ninst
                    else:
                        expect(
                            False,
                            "NINST_{comp} value {ninst} greater than NTASKS_{comp} {ntasks}".format(
                                comp=comp, ninst=ninst, ntasks=ntasks
                            ),
                        )

                case.set_value(
                    "NTASKS_PER_INST_{}".format(comp), max(1, int(ntasks / ninst))
                )

        if os.path.exists(get_batch_script_for_job(case.get_primary_job())):
            logger.info(
                "Machine/Decomp/Pes configuration has already been done ...skipping"
            )

            case.initialize_derived_attributes()

            case.set_value("BUILD_THREADED", case.get_build_threaded())

        else:
            caseroot = case.get_value("CASEROOT")

            unlock_file("env_build.xml", caseroot)

            unlock_file("env_batch.xml", caseroot)

            case.flush()

            check_lockedfiles(case, skip=["env_build", "env_mach_pes"])

            case.initialize_derived_attributes()

            cost_per_node = case.get_value("COSTPES_PER_NODE")
            case.set_value("COST_PES", case.num_nodes * cost_per_node)
            threaded = case.get_build_threaded()
            case.set_value("BUILD_THREADED", threaded)
            # TOTALPES counts cores.  With ESMF-aware threading every OpenMP
            # thread is already counted as an MPI task in case.total_tasks, so
            # the thread count used here is 1 and threads are not counted twice.
            thread_count = case.get_env("mach_pes").get_batch_thread_count(
                case.thread_count
            )
            if threaded and case.total_tasks * thread_count > cost_per_node:
                smt_factor = max(
                    1.0, int(case.get_value("MAX_TASKS_PER_NODE") / cost_per_node)
                )
                case.set_value(
                    "TOTALPES",
                    case.iotasks
                    + int(
                        (case.total_tasks - case.iotasks)
                        * max(1.0, float(thread_count) / smt_factor)
                    ),
                )
            else:
                case.set_value(
                    "TOTALPES",
                    (case.total_tasks - case.iotasks) * thread_count + case.iotasks,
                )

            # ----------------------------------------------------------------------------------------------------------
            # Sanity check for a GPU run:
            #        1. GPU_TYPE and GPU_OFFLOAD must both be defined to use GPUs
            #        2. If the NGPUS_PER_NODE XML variable in the env_mach_pes.xml file is larger than
            #           the value of MAX_GPUS_PER_NODE, set it to MAX_GPUS_PER_NODE automatically.
            #        3. If the NGPUS_PER_NODE XML variable is equal to 0, it will be updated to 1 automatically.
            # ----------------------------------------------------------------------------------------------------------
            max_gpus_per_node = case.get_value("MAX_GPUS_PER_NODE")
            gpu_type = case.get_value("GPU_TYPE")
            openacc_gpu_offload = case.get_value("OPENACC_GPU_OFFLOAD")
            openmp_gpu_offload = case.get_value("OPENMP_GPU_OFFLOAD")
            kokkos_gpu_offload = case.get_value("KOKKOS_GPU_OFFLOAD")
            gpu_offload = (
                openacc_gpu_offload or openmp_gpu_offload or kokkos_gpu_offload
            )
            ngpus_per_node = case.get_value("NGPUS_PER_NODE")
            if gpu_type and str(gpu_type).lower() != "none":
                if max_gpus_per_node <= 0:
                    raise CIMEError(
                        f"MAX_GPUS_PER_NODE must be larger than 0 for machine={mach} and compiler={compiler} in order to configure a GPU run"
                    )
                if not gpu_offload:
                    raise CIMEError(
                        "GPU_TYPE is defined but none of the GPU OFFLOAD options are enabled"
                    )
                case.gpu_enabled = True
                if ngpus_per_node >= 0:
                    case.set_value(
                        "NGPUS_PER_NODE",
                        (
                            max(1, ngpus_per_node)
                            if ngpus_per_node <= max_gpus_per_node
                            else max_gpus_per_node
                        ),
                    )
            elif gpu_offload:
                raise CIMEError(
                    "GPU_TYPE is not defined but at least one GPU OFFLOAD option is enabled"
                )
            elif ngpus_per_node and ngpus_per_node != 0:
                raise CIMEError(
                    f"ngpus_per_node is expected to be 0 for a pure CPU run ; {ngpus_per_node} is provided instead ;"
                )

            # May need to select new batch settings if pelayout changed (e.g. problem is now too big for prev-selected queue)
            env_batch = case.get_env("batch")
            env_batch.set_job_defaults([(case.get_primary_job(), {})], case)

            # create batch files
            env_batch.make_all_batch_files(case)

            if Config.instance().make_case_run_batch_script and not case.get_value(
                "TEST"
            ):
                input_batch_script = os.path.join(
                    case.get_value("MACHDIR"), "template.case.run.sh"
                )
                env_batch.make_batch_script(
                    input_batch_script,
                    "case.run",
                    case,
                    outfile=get_batch_script_for_job("case.run.sh"),
                )

            # Make a copy of env_mach_pes.xml in order to be able
            # to check that it does not change once case.setup is invoked
            case.flush()

            logger.debug("at copy TOTALPES = {}".format(case.get_value("TOTALPES")))

            caseroot = case.get_value("CASEROOT")

            lock_file("env_mach_pes.xml", caseroot)

            lock_file("env_batch.xml", caseroot)

        # Create user_nl files for the required number of instances
        if not os.path.exists("user_nl_cpl"):
            logger.info("Creating user_nl_xxx files for components and cpl")

        # loop over models
        for model in models:
            comp = case.get_value("COMP_{}".format(model))
            logger.debug("Building {} usernl files".format(model))
            _build_usernl_files(case, model, comp)
            if comp == "cism":
                glcroot = case.get_value("COMP_ROOT_DIR_GLC")
                run_cmd_no_fail(
                    "{}/cime_config/cism.template {}".format(glcroot, caseroot)
                )
            if comp == "cam":
                camroot = case.get_value("COMP_ROOT_DIR_ATM")
                if os.path.exists(
                    os.path.join(camroot, "cime_config/cam.case_setup.py")
                ):
                    logger.info("Running cam.case_setup.py")
                    run_cmd_no_fail(
                        "python {cam}/cime_config/cam.case_setup.py {cam} {case} {non_local}".format(
                            cam=camroot, case=caseroot, non_local=str(non_local)
                        )
                    )

        _build_usernl_files(case, "drv", "cpl")

        # Create needed directories for case
        case.create_dirs()

        logger.info(
            "If an old case build already exists, might want to run 'case.build --clean' before building"
        )

        # Some tests need namelists created here (ERP) - so do this if we are in test mode
        if (
            test_mode or Config.instance().case_setup_generate_namelist
        ) and not non_local:
            logger.info("Generating component namelists as part of setup")
            case.create_namelists()

        # Record env information
        env_module = case.get_env("mach_specific")
        if mach == "zeus":
            overrides = env_module.get_overrides_nodes(case)
            logger.debug("Updating Zeus nodes {}".format(overrides))
        env_module.make_env_mach_specific_file("sh", case)
        env_module.make_env_mach_specific_file("csh", case)
        if not non_local:
            env_module.save_all_env_info("software_environment.txt")

        _run_post_setup_shell_commands(case, caseroot, reset=reset, test_mode=test_mode)

        logger.info(
            "You can now run './preview_run' to get more info on how your case will be run"
        )


###############################################################################
def case_setup(
    self, clean=False, test_mode=False, reset=False, keep=None, disable_git=False
):
    ###############################################################################
    caseroot, casebaseid = self.get_value("CASEROOT"), self.get_value("CASEBASEID")
    phase = "setup.clean" if clean else "case.setup"
    functor = lambda: _case_setup_impl(
        self, caseroot, clean=clean, test_mode=test_mode, reset=reset, keep=keep
    )

    is_batch = self.get_value("BATCH_SYSTEM") is not None
    msg_func = None

    if is_batch:
        jobid = batch_jobid()
        msg_func = lambda *args: jobid if jobid is not None else ""

    if self.get_value("TEST") and not test_mode:
        test_name = casebaseid if casebaseid is not None else self.get_value("CASE")
        with TestStatus(test_dir=caseroot, test_name=test_name) as ts:
            try:
                run_and_log_case_status(
                    functor,
                    phase,
                    custom_starting_msg_functor=msg_func,
                    custom_success_msg_functor=msg_func,
                    caseroot=caseroot,
                    is_batch=is_batch,
                )
            except BaseException:  # Want to catch KeyboardInterrupt too
                ts.set_status(SETUP_PHASE, TEST_FAIL_STATUS)
                raise
            else:
                if clean:
                    ts.set_status(SETUP_PHASE, TEST_PEND_STATUS)
                else:
                    ts.set_status(SETUP_PHASE, TEST_PASS_STATUS)
    else:
        run_and_log_case_status(
            functor,
            phase,
            custom_starting_msg_functor=msg_func,
            custom_success_msg_functor=msg_func,
            caseroot=caseroot,
            is_batch=is_batch,
        )
        if not disable_git and not reset:
            self._create_case_repo(caseroot)


def _create_case_repo(self, caseroot):
    self._gitinterface = GitInterface(caseroot, logger, branch=self.get_value("CASE"))
    if self._gitinterface and not os.path.exists(os.path.join(caseroot, ".gitignore")):
        safe_copy(
            os.path.join(
                self.get_value("CIMEROOT"),
                "CIME",
                "data",
                "templates",
                "gitignore.template",
            ),
            os.path.join(caseroot, ".gitignore"),
        )
        append_case_status(
            "", "", "local git repository created", gitinterface=self._gitinterface
        )
    elif not self._gitinterface:
        append_case_status(
            "",
            "",
            "Local git version too old for cime git interface, version 2.28 or newer required.",
        )
