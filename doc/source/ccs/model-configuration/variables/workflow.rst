.. _model_config_workflow:

WORKFLOW_SPEC_FILE
==================

.. contents::
   :local:

Overview
--------
Provides CIME with a models various ``workflows``.

Entry
-----

This is an example entry for ``config_files.xml``.

.. code-block:: xml

   <entry id="WORKFLOW_SPEC_FILE">
      <type>char</type>
      <default_value>$SRCROOT/cime_config/machines/config_workflow.xml</default_value>
      <group>case_last</group>
      <file>env_case.xml</file>
      <desc>file containing workflow (for documentation only - DO NOT EDIT)</desc>
      <schema>$CIMEROOT/CIME/data/config/xml_schemas/config_workflow.xsd</schema>
   </entry>

Schema Definition
-----------------

======================= ==================================
Element/Attributes      Description
======================= ==================================
workflow_jobs           Describe jobs in a workflow.
id                      Workflow identifier.
prepend                 Workflow to prepend to current workflow.
append                  Workflow to append to current workflow.
job                     Describe the job.
name                    Name of the job.
template                Template file for job submission.
hidden                  
queue                   Optional queue name for batch submission (at job level).
dependency              Job dependencies.
prereq                  Job pre-requirements.
runtime_parameters      Describe runtime parameters for the job.
MACH                    Which machine these runtime parameters should be used on.
task_count              Task count for the job.
tasks_per_node          Number of tasks per node.
mem_per_task            Memory per task for the job.
walltime                Walltime for the job.
queue                   Optional queue name for batch submission (machine-specific).
======================= ==================================

.. code-block:: xml

    <!-- Generated with doc/generate_xmlschema.py CIME/data/config/xml_schemas/config_workflow.xsd config_workflow on 2025-02-11 -->

    <!-- Attributes 'version' is required-->
    <!-- Occurences min: 1 max: 1-->
    <config_workflow version="">
        <!-- Attributes 'id' is required,'prepend' is optional,'append' is optional-->
        <!-- Occurences min: 1 max: Unlimited-->
        <workflow_jobs id="" prepend="" append="">
            <!-- Attributes 'name' is required-->
            <!-- Occurences min: 1 max: Unlimited-->
            <job name="">
                <!-- Occurences min: 1 max: 1-->
                <template></template>
                <!-- Occurences min: 0 max: 1-->
                <hidden></hidden>
                <!-- Occurences min: 0 max: 1-->
                <queue></queue>
                <!-- Occurences min: 0 max: 1-->
                <dependency></dependency>
                <!-- Occurences min: 1 max: 1-->
                <prereq></prereq>
                <!-- Attributes 'MACH' is optional-->
                <!-- Occurences min: 0 max: Unlimited-->
                <runtime_parameters MACH="">
                    <!-- Occurences min: 0 max: 1-->
                    <task_count></task_count>
                    <!-- Occurences min: 0 max: 1-->
                    <tasks_per_node></tasks_per_node>
                    <!-- Occurences min: 0 max: 1-->
                    <mem_per_task></mem_per_task>
                    <!-- Occurences min: 0 max: 1-->
                    <walltime></walltime>
                    <!-- Occurences min: 0 max: 1-->
                    <queue></queue>
                </runtime_parameters>
            </job>
        </workflow_jobs>
    </config_workflow>

Usage
-----

The ``queue`` element allows you to specify which batch queue should be used for a specific job in the workflow. This is particularly useful for jobs like batched builds that may not require GPU nodes.

**Example:**
To specify a debug queue for the ``case.build`` job while other jobs use their default queues:

.. code-block:: xml

    <workflow_jobs id="default">
        <job name="case.build">
            <template>template.case.build</template>
            <prereq>TRUE</prereq>
            <queue>debug</queue>
        </job>
        <job name="case.run">
            <template>template.case.run</template>
            <prereq>TRUE</prereq>
        </job>
    </workflow_jobs>

**Machine-specific queues:**
You can also specify different queues for different machines using runtime_parameters:

.. code-block:: xml

    <job name="case.build">
        <template>template.case.build</template>
        <prereq>TRUE</prereq>
        <runtime_parameters MACH="machine1">
            <queue>debug</queue>
        </runtime_parameters>
        <runtime_parameters MACH="machine2">
            <queue>short</queue>
        </runtime_parameters>
    </job>

**Integration with config_batch.xml:**
Once a queue is specified for a job, the batch system configuration (``config_batch.xml``) can use queue-specific settings:

.. code-block:: xml

    <!-- In config_batch.xml -->
    <directives queue="debug">
      <directive>--gres=none</directive>
    </directives>
    <directives queue="gpu">
      <directive>--gres=gpu:1</directive>
    </directives>
    <directives workflow="case.build">
      <directive>--hint=nomultithread</directive>
    </directives>

This allows you to:
1. Specify in the workflow that ``case.build`` uses the ``debug`` queue
2. Configure batch system directives/arguments in ``config_batch.xml`` for each queue
3. Let the batch system apply the appropriate settings based on the selected queue

**Notes:**
- The queue specified in the workflow configuration must exist on the target system. If the queue is not available, a warning is logged and the default queue selection is used.
- Queue names vary by machine and batch system (e.g., slurm, PBS, LSF).
- The queue element is optional and defaults to the regular queue selection process if not specified.
- Queue-specific batch directives and arguments in ``config_batch.xml`` (using ``queue`` attribute) apply regardless of how the queue is selected (workflow config, xmlchange, or default).
- ``workflow`` can be used as a selector in ``config_batch.xml`` to target a specific workflow job (for example ``workflow="case.build"``).
- A ``walltime`` given in ``runtime_parameters`` is used as the job's ``JOB_WALLCLOCK_TIME`` unless ``USER_REQUESTED_WALLTIME`` is set (for example by ``create_newcase --walltime``).
  If queue selection succeeds only after retrying without walltime, the workflow-configured walltime is retained with a warning, even for test cases.
  For test cases, a walltime from ``USER_REQUESTED_WALLTIME`` is instead replaced with that queue's maximum, including explicit user requests and ``create_test`` estimates.
  If no queue meets the other job requirements, the existing fallback to the default queue and its maximum walltime still applies.
