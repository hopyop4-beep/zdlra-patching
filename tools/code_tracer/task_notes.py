"""What each Ansible file, play and task is for, in plain English.

Shown by the code tracer (docs/code-tracer.html and its trainer copy):

- ROLES: "Part of the role ...", on every file inside the role, and on every task that
  imports or includes it.
- FILES: "What this file is for", on every line of the file (a playbook's overall
  purpose, or a role task file's job in the run).
- PLAYS: "What this play is for", on every line of the play. Keyed by the play's name.
- TASKS: "What this task is for", on every line of the task or block. Keyed by the
  task's name exactly as written (Jinja included). Two tasks with the same name in one
  file share the entry, unless one is given as "<name>#2" (the second one), etc.

Say what the task achieves and why the run needs it, not what each keyword does (the
line notes in line_notes.py do that). Rebuild after editing:

    python3 tools/code_tracer/build.py

The build warns about an entry whose file, play or task no longer exists.
"""

ROLES = {}
FILES = {}
PLAYS = {}
TASKS = {}


FILES.update({
    "ansible/zdlra_patch.yml":
        "The playbook you run to patch one ZDLRA from start to end. It checks the appliance name, sets up the run, "
        "runs Oracle's precheck and waits for your APPROVE, starts the OEM blackout and suspends the backup jobs, then "
        "runs every patch phase in order (quiesce, snapshot, ra_preinstall, ra_alter, ra_update, cells, compute, "
        "switches, admin_switches, postcheck, resume, report). At the end it resumes the jobs, ends the blackout and "
        "checks that backups arrive again (verify). It is a dry run unless you add `-e zdlra_execute=true`, and running "
        "it again with the same run id carries on where it stopped.",
    "ansible/zdlra_status.yml":
        "The playbook you run to look at a patch run without changing anything: its status, the phases done and "
        "skipped, the approval, and the last lines of the log of the step running now (or the report, with `-e show=report`). "
        "Use it from a second terminal while zdlra_patch.yml is running, or after it stopped.",
    "ansible/check_appliance.yml":
        "A safety check that the other playbooks import first. It fails the run straight away when the appliance "
        "named with `-e zdlra=` is not in the inventory. Without it, a wrong name would match no host and Ansible "
        "would report success having done nothing.",
    "ansible/oem.yml":
        "The playbook for the OEM side on its own: find EM targets, start, check or end the blackout, and suspend or "
        "resume the appliance's OEM backup jobs. zdlra_patch.yml does all of this by itself during a run; use oem.yml "
        "when you need one of these steps by hand, for example to finish a run started with zdlra_keep_blackout.",
})

PLAYS["ansible/zdlra_patch.yml"] = {
    "Check the appliance first":
        "Runs check_appliance.yml before anything else, so a mistyped appliance name stops the run with an error.",
    "Patch a ZDLRA":
        "The whole patch run. It runs on the appliance's patch node (the first compute node); the compute passes and "
        "the OEM steps are sent to other machines from here.",
}
PLAYS["ansible/zdlra_status.yml"] = {
    "Check the appliance first":
        "Runs check_appliance.yml first, so a mistyped appliance name gives an error, not an empty success.",
    "Status of a ZDLRA patch run":
        "Reads the run's files on the patch node and prints them. It changes nothing. The role is loaded only for its "
        "defaults (where runs are kept), none of its tasks run.",
}
PLAYS["ansible/check_appliance.yml"] = {
    "Check the appliance is in the inventory":
        "Runs on the controller (localhost), which always exists, so this check always runs, even when the "
        "appliance name matches no host.",
}
PLAYS["ansible/oem.yml"] = {
    "OEM blackout and backup jobs":
        "Runs one OEM action (`-e oem_action=`) for one appliance, from the controller, where emcli is.",
}

TASKS["ansible/check_appliance.yml"] = {
    "Check the appliance was named, and is an inventory group with hosts":
        "Stops the run if `-e zdlra=` is missing, badly formed, or not an inventory group with hosts. The error lists "
        "the groups that do exist, so a typo is easy to spot.",
    "Check the patch node given is one of its hosts":
        "When you pick the patch node yourself with `-e zdlra_patch_host=`, it must belong to that appliance, so the "
        "run cannot patch from a node of another appliance.",
}
TASKS["ansible/oem.yml"] = {
    "Check the appliance and the action":
        "Stops with the usage line if the appliance is not in the inventory or the action is not one oem.yml knows.",
    "Load the appliance's settings":
        "This play runs on localhost, so the appliance's own settings (its blackout targets and OEM jobs name) are "
        "copied from the appliance's first host for the OEM role to use.",
    "Blackout":
        "Does the blackout actions (targets, check, start, status, stop) through the oem role's blackout.yml.",
    "Suspend the OEM jobs":
        "Suspends the appliance's OEM backup jobs, as the patch run does before it changes anything.",
    "Resume the OEM jobs":
        "Resumes the appliance's OEM backup jobs (for resume_jobs, and as the first half of finish).",
    "End the blackout":
        "The second half of finish: ends the blackout once the jobs are resumed, the same order the patch run uses.",
}
TASKS["ansible/zdlra_status.yml"] = {
    "Show the run":
        "A small shell script on the patch node that finds the run (the one you named, or the latest), and prints "
        "its status, the phases done and skipped, the approval, whether a step is running, and the end of its log.",
    "Status":
        "Prints what the previous task found, one line per output line.",
}
TASKS["ansible/zdlra_patch.yml"] = {
    "Set up the run":
        "Settles which run this is (new or picked up), reads the staged record and the conf file, and copies the helper "
        "scripts to the nodes. Tagged always, so it runs whatever --tags you choose.",
    "The patch":
        "Everything after setup, in one block, so that any failure jumps to the rescue section below, which records "
        "where the run stopped and how to carry on.",
    "OEM: check the blackout settings and the emcli login":
        "Checks the OEM side before anything changes: emcli is logged in, the blackout reason is valid and the targets "
        "are set. A problem here stops the run before the precheck, not halfway through.",
    "OEM: refuse a run whose blackout was already ended":
        "Stops a run that is picked up after its blackout was ended and its jobs resumed while patching was not "
        "finished; patching again without a blackout must start as a new run.",
    "Read the controller's record of the run":
        "Reads what the controller recorded about this run's blackout and OEM jobs.",
    "Refuse":
        "Fails with the reason when the blackout was already ended and the main patch phases are not all done.",
    "OEM: is there anything for the blackout to cover?":
        "Works out, before any phase runs, which phases are still to do. If none are, no blackout is started and the "
        "jobs are left alone; it also notes whether a blackout or suspended jobs were left behind and must be undone.",
    "OEM: nothing to cover":
        "Tells you why no blackout will be started on a run that has nothing left to do.",
    "Phase precheck":
        "Runs the precheck phase: health checks, Oracle's precheck and a look ahead, then waits for you to type APPROVE. "
        "Nothing that changes the appliance can run before this is approved.",
    "OEM: blackout and backup jobs":
        "After approval and before any change: starts the blackout and suspends the OEM backup jobs, recording each, "
        "so OEM raises no alerts and no backups are scheduled while the appliance is patched.",
    "OEM: starts":
        "Sets the current phase name, so a failure here is reported as the OEM step.",
    "OEM: the precheck must be approved first":
        "The blackout only starts once the precheck is approved, so a run that stops at approval leaves OEM untouched.",
    "OEM: check the appliance's jobs db is set":
        "A real run needs the appliance's OEM jobs name to suspend the right jobs; stop now if it is missing.",
    "OEM: start the blackout":
        "Starts the blackout, or keeps the one this run already started if it is still on.",
    "OEM: record the blackout":
        "Saves the blackout's name in the controller's record, so a picked-up run reuses it and the finish ends it.",
    "OEM: suspend the backup jobs":
        "Suspends the appliance's OEM backup jobs, unless this run already did.",
    "OEM: record the suspended jobs":
        "Saves that the jobs are suspended, so the finish knows to resume them, even after a stop and a pick-up.",
    "Phase quiesce":
        "Pauses replication and waits for incoming backups to finish, so nothing is writing when patching starts.",
    "Phase snapshot":
        "Saves the appliance's configuration and state, to compare with after patching (in postcheck).",
    "Phase ra_preinstall":
        "Runs racli run preinstall with the new ZDLRA software.",
    "Phase ra_alter":
        "Runs racli alter appliance, which installs the new grid and database homes from the gold images.",
    "Phase ra_update":
        "Runs racli update appliance, which patches the appliance software (about 2 hours).",
    "Phase cells":
        "Patches the storage cells with patchmgr.",
    "Phase compute":
        "Upgrades the compute nodes one at a time with patchmgr; each node reboots. Runs only when compute is enabled.",
    "Phase switches":
        "Upgrades the RoCE switches with patchmgr (skipped with a warning on an InfiniBand rack).",
    "Phase admin_switches":
        "The admin switch phase; a placeholder that a real run skips with a warning until it is enabled.",
    "Phase postcheck":
        "Checks the appliance after patching: snapshot again and compare, Oracle's precheck again, and the version table.",
    "Phase resume":
        "Resumes the replication servers that quiesce paused, and only those.",
    "Phase report":
        "Writes the run's report with the version table.",
    "OEM: resume the backup jobs and end the blackout":
        "At the end: resumes the OEM backup jobs, then ends the blackout, and records both, unless you asked to keep "
        "them (zdlra_keep_blackout). Also undoes a blackout or suspended jobs an earlier attempt left behind.",
    "OEM: finishing":
        "Sets the current phase name, so a failure here is reported as the OEM finish.",
    "OEM: resume the backup jobs":
        "Resumes the jobs first, so backups are running again before the blackout ends.",
    "OEM: end the blackout":
        "Ends the blackout this run started.",
    "OEM: record that both are undone":
        "Records that the jobs are resumed and the blackout ended, and when.",
    "OEM: left as they are":
        "With zdlra_keep_blackout set, says that the blackout and jobs were left on, and gives the commands to finish later.",
    "Phase verify":
        "Waits for new backups (and replication, if this run paused it) to arrive, to show the appliance works again. "
        "Skipped while the jobs are kept suspended.",
    "The run completed":
        "Marks the run as completed and shows the report and anything that needs attention.",
    "The run failed":
        "The rescue: records where the run failed and prints how to carry on once the problem is fixed. The blackout "
        "and suspended jobs are left on while you investigate.",
}


def role_of(path):
    parts = path.split("/")
    return parts[2] if len(parts) > 3 and parts[0] == "ansible" and parts[1] == "roles" else None


ROLES = {
    "zdlra_patch":
        "The patching itself. The playbooks only set the order; this role holds the work: one task file per phase "
        "(phase_precheck.yml, phase_cells.yml, phase_compute.yml, ...), the shared helpers every phase uses "
        "(run_phase.yml for the safety checks around a phase, detached.yml to run long commands that must never be cut "
        "short, approval, the run's records, versions), its settings in defaults/main.yml, the helper scripts in files/ "
        "that are copied to the nodes, and the report template in templates/.",
    "oem":
        "Everything Oracle Enterprise Manager: the emcli login, the blackout that stops OEM alerting while the "
        "appliance is patched, and suspending and resuming the appliance's OEM backup jobs. It runs on the controller "
        "(where emcli is). zdlra_patch.yml uses it during a run, and oem.yml on its own.",
}

FILES.update({
    "ansible/ansible.cfg":
        "Ansible's settings for this folder: where the inventory, roles and the custom filter and test plugins are, "
        "and that every run's output is also written to logs/ansible.log as change-control evidence. Run "
        "ansible-playbook from this folder so these settings apply.",
    "ansible/.ansible-lint":
        "Settings for ansible-lint, the style and mistake checker for the playbooks. It does not affect a run.",
    "ansible/.yamllint":
        "Settings for yamllint, the YAML style checker (longer lines allowed, only true/false as booleans). It does "
        "not affect a run.",
    "ansible/README.md":
        "How to set up and run the Ansible version: inventory, vault, a dry run, a real run, picking a run up again.",
    "ansible/inventory/hosts.yml.example":
        "The example inventory. Copy it to hosts.yml: each appliance is a group whose hosts are its compute nodes (the "
        "first one is the patch node), plus the controller that runs emcli.",
    "ansible/inventory/group_vars/all/main.yml":
        "Settings for every appliance: the place to change a role default for your site without editing the role. "
        "Per-appliance values (blackout targets, OEM jobs name) go in that appliance's own group vars.",
    "ansible/inventory/group_vars/all/vault.yml.example":
        "The example for the secrets (the raAutomation connect string and the like). Copy to vault.yml, fill in, and "
        "encrypt it with ansible-vault, so no password is stored in plain text.",
    "ansible/filter_plugins/zdlra.py":
        "Custom Jinja filters (`| zdlra_kv`, `| zdlra_table`, ...) that turn command output into data the tasks can "
        "use: KEY=VALUE files into dicts, version output into tables, precheck summaries into lists. Doing this in Python "
        "keeps the YAML readable and the parsing the same as in the shell scripts.",
    "ansible/test_plugins/zdlra.py":
        "A custom Jinja test, `is zdlra_has_version`, used in `when:` and `assert:` to check that output shows a "
        "version as a whole version.",
    "ansible/roles/zdlra_patch/defaults/main.yml":
        "Every setting of the patching role with its default: paths on the nodes, timeouts, which checks are fatal, "
        "the SQL used, and so on. Override them in the inventory's group vars, or with -e for one run.",
    "ansible/roles/oem/defaults/main.yml":
        "Every setting of the OEM role with its default: the emcli command, the blackout reason and length, the OEM jobs "
        "commands and where they run.",
    "ansible/roles/zdlra_patch/files/zdlra_detached.sh":
        "Copied to the compute nodes. Runs one long command (patchmgr, a racli step, Oracle's precheck) in a detached "
        "screen session and records its exit status, so a dropped ssh connection or a stopped playbook can never cut "
        "it short. detached.yml starts it and waits for the result.",
    "ansible/roles/zdlra_patch/files/zdlra_sql.sh":
        "Copied to the patch node. Runs SQL as raAutomation, reading the connect string from stdin so the password "
        "never shows in the process list or the logs. sql.yml uses it.",
    "ansible/roles/zdlra_patch/templates/report.txt.j2":
        "The template for the run's report (report.txt): what ran, the version table and anything to follow up. "
        "phase_report.yml fills it in.",
    "ansible/tests/standins/make_fake_appliance.sh":
        "For testing only: builds a fake appliance on one Linux box (stand-ins for racli, patchmgr, dcli, emcli ...) so "
        "the playbooks' logic can be run end to end without real hardware.",
    "ansible/tests/standins/run_with_answers.py":
        "For testing only: runs ansible-playbook and types the answers to its prompts (APPROVE, YES), so a test run "
        "needs no one at the keyboard.",
    "README.md":
        "The repository's front page: what the patching automation does, its two versions (shell and Ansible), and "
        "where to start.",
    "docs/known-bugs.md":
        "Bugs known in the automated run, with their status.",
    "docs/testing-notes.md":
        "What to test before and during a first real run, and what the fake-appliance tests can and cannot show.",
    "zdlra_patch.sh":
        "The shell version of the patching, run on the patch node: every phase from precheck to verify, with the same "
        "safety rules as the Ansible version (approval, never cutting a long step short, picking a run up again).",
    "zdlra_patch.conf.example":
        "The example settings for zdlra_patch.sh. Copy to zdlra_patch.conf and edit; the script sources it.",
    "jump/zdlra_patch_run.sh":
        "The shell version's driver, run on the jump server (OMS): it starts zdlra_patch.sh on the patch node over ssh, "
        "handles the blackout and OEM jobs, runs the compute passes, and watches the run to the end.",
    "jump/ssh_askpass.sh":
        "A small helper ssh runs when it needs the root password (only with SSH_PASSWORD_CMD set): it runs that command, "
        "for example the CyberArk script, and hands ssh the first line, so the password is never stored or typed.",
    "jump/oem_blackout.sh":
        "Creates, checks and ends the OEM blackout for one appliance with emcli. zdlra_patch_run.sh calls it; you can "
        "also run it by hand.",
    "jump/zdlra_jump.conf.example":
        "The example settings for the two jump server scripts: blackout targets and reason, the OEM jobs commands, the "
        "patch node and the compute pass settings.",
    "staging/zdlra_stage.sh":
        "Run before patching: copies patches.zip to every compute node of the appliances, checks its SHA-256, unzips it, "
        "fills in the conf file with each appliance's node, cell and switch names, puts the patch files where the "
        "patching expects them, and writes the staged record the patching reads.",
    "staging/zdlra_stage.conf.example":
        "Optional settings for zdlra_stage.sh. Copy to zdlra_stage.conf to change a default.",
    "staging/appliances.conf.example":
        "Lists each appliance's compute nodes for zdlra_stage.sh (and the jump script). Copy to appliances.conf.",
    "staging/components/example.conf":
        "Optional per-appliance override of the component values staging would otherwise ask the appliance for.",
    "staging/manifests/example.txt":
        "The list of files that must be in the patch folder before it is zipped, so nothing is missing from patches.zip.",
    "staging/Copy-ZdlraPatches.ps1":
        "A Windows PowerShell helper that copies the downloaded patch files into the folder layout that becomes "
        "patches.zip.",
})

TASKS["ansible/filter_plugins/zdlra.py"] = {
    "zdlra_kv()": "Turns KEY=VALUE text (the staged record, the patch conf file) into a dict, quotes removed, the way the shell scripts read them.",
    "zdlra_image_versions()": "Turns `host: version` lines from `dcli ... imageinfo -ver` into a dict of host to version, to compare cells and nodes with their target.",
    "zdlra_has_version()": "True if the text shows this version as a whole version, so 10.2 does not match 10.25.",
    "zdlra_version_line()": "Picks the one line worth showing from a switch's version output.",
    "zdlra_lines()": "The non-empty, trimmed lines of a text, such as a group file's host names.",
    "zdlra_fill()": "Fills `{name}` placeholders in a command's arguments, such as `{jobs_db}` in the OEM jobs command.",
    "zdlra_summary_items()": "Picks the [FAIL] or [WARN] lines out of Oracle's precheck summary, with their names, to decide whether the precheck passed.",
    "zdlra_waived()": "The precheck failures or warnings that a waiver you configured covers, so they do not stop the run.",
    "zdlra_switch_results()": "Turns the results of the switch version loop into a simple list of name, ok and text per switch.",
    "zdlra_row()": "Builds one row of the version table and decides its result: OK, CHECK, MISMATCH, NO TARGET or UNREAD.",
    "zdlra_table()": "Formats the version table as text, the same layout as the shell version's versions.txt.",
}
TASKS["ansible/test_plugins/zdlra.py"] = {
    "zdlra_has_version()": "The test behind `is zdlra_has_version`: does the text show this version as a whole version.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/setup.yml":
        "The first thing every run does. It decides dry run or real run, checks the node can be driven (Python, user, "
        "racli, screen), copies the helper scripts to the nodes, starts a new run or picks up the one you named, and "
        "reads what staging prepared. Every later file relies on the facts set here.",
    "ansible/roles/zdlra_patch/tasks/run_phase.yml":
        "The wrapper around every phase. Each `Phase ...` task in zdlra_patch.yml comes through here, so the safety "
        "rules are applied the same way to all of them: approval first, no patching after resume, nothing started over "
        "a running long command. Then it runs the phase file and records the phase as done or skipped.",
    "ansible/roles/zdlra_patch/tasks/read_state.yml":
        "Reads, from the patch node, everything the phases decide on: the staged record, the patch conf file and the "
        "run's own records of what is already done. Run at setup and again whenever those records may have changed.",
    "ansible/roles/zdlra_patch/tasks/mark_phase.yml":
        "Keeps the run's list of finished and skipped phases up to date. That list is what lets a run be picked up "
        "again without repeating finished work.",
    "ansible/roles/zdlra_patch/tasks/set_status.yml":
        "Writes the run's one-line status file and a log line. zdlra_status.yml and the shell's --status read that "
        "file, so you can see where a run is from another terminal.",
    "ansible/roles/zdlra_patch/tasks/controller_state.yml":
        "Reads or updates the controller's own record of the run: the blackout, the OEM jobs and the finished compute "
        "passes. These live on the controller, not on the patch node, because the patch node reboots in the last "
        "compute pass and the OEM steps run on the controller.",
})

TASKS["ansible/roles/zdlra_patch/tasks/setup.yml"] = {
    "Check the appliance was named":
        "Stops at once if `-e zdlra=` is missing or malformed, before anything reads or writes.",
    "Settle dry run or real run":
        "Decides once whether this is a dry run, and sets the names every later task uses (the nodes, the helper "
        "scripts' paths).",
    "Read the node's Python version":
        "Asks the node for its Python version without needing Python, because a too-new ansible-core fails on "
        "the nodes' Python 3.6 with an unclear error.",
    "Check this ansible-core can run on it":
        "Stops with a clear message when this ansible-core cannot run modules on the node's Python.",
    "Check the user on the node":
        "Makes sure the play is connected as the user the patching needs (root), before anything is attempted.",
    "Check racli is there":
        "Makes sure this host really is a ZDLRA compute node, with racli installed.",
    "Copy the helper scripts to every compute node":
        "Puts zdlra_detached.sh and zdlra_sql.sh on every compute node, since the phases run the long commands and the "
        "SQL through them, on any node.",
    "Check screen is on every compute node":
        "Long steps run only inside screen sessions; finding screen missing now is better than in the middle of "
        "the patch window.",
    "Use the run given":
        "With `-e zdlra_run_id=`, picks up that run so finished phases are skipped.",
    "Check the run folder exists":
        "A run id that has no folder on the node is a mistake (a typo or the wrong appliance); stop.",
    "Continue run {{ zdlra_run_id }}":
        "Uses the given run id for this run.",
    "Start a new run":
        "Without a run id, starts a new run with a new id.",
    "Make a run id from the node's clock":
        "The run id is the date and time on the node, so the run folders sort in time order.",
    "Remember the new run id":
        "Keeps the new id for the rest of the play, and prints how to pick it up again.",
    "Set the run folder":
        "Sets the run's folder on the node, where every record and log of the run is kept.",
    "Create the run folder":
        "Creates the run's folder (a dry run needs it too, for its logs).",
    "Note how this run is driven":
        "Writes a log line saying the run is driven by Ansible, whether it is a dry run, and which tags were chosen.",
    "Record that this run upgrades the compute nodes":
        "Leaves a marker so the version table treats compute nodes off target as a failure (this run upgrades them), "
        "not only a warning.",
    "Create the controller folders":
        "Creates the folders on the controller for the run's records and the copies of logs.",
    "Show the run":
        "Prints which run this is, its folder, and whether it is a dry run.",
    "Read the staged record and the run's records":
        "Reads what staging prepared and what this run already did (read_state.yml).",
}
TASKS["ansible/roles/zdlra_patch/tasks/run_phase.yml"] = {
    "{{ zdlra_phase }}: would it do nothing, as things are set?":
        "Works out whether the phase has nothing to do with the current settings (switches on an InfiniBand rack, "
        "admin_switches not enabled). Such a phase skips the checks below, since it will change nothing.",
    "{{ zdlra_phase }}: checks before it starts":
        "The safety checks every phase gets before it starts. A refusal here changes nothing and leaves the run's "
        "status as it was.",
    "{{ zdlra_phase }}: needs an approved precheck":
        "A phase that changes the appliance needs a precheck that you approved, that is recent, and whose results have "
        "not changed since.",
    "{{ zdlra_phase }}: refuse once resume has run":
        "Once replication has been resumed, patching must not start again: it would patch with replication running.",
    "{{ zdlra_phase }}: refuse while a long command runs":
        "Never starts a patchmgr, racli step or precheck while another one is still running on the node.",
    "{{ zdlra_phase }}: starts":
        "Notes which phase is running, for the status, the log and the failure message.",
    "{{ zdlra_phase }}: set the run's status":
        "Sets the run's status to this phase running.",
    "Phase {{ zdlra_phase }}":
        "Runs the phase itself (phase_<name>.yml).",
    "{{ zdlra_phase }}: record it as done":
        "Records the phase as done, or as skipped when it did nothing, so a picked-up run does not repeat it.",
}
TASKS["ansible/roles/zdlra_patch/tasks/read_state.yml"] = {
    "Read the staged record":
        "Reads ZDLRA_STAGED.txt, which staging wrote: which archive was staged, its checksum, the conf file and the "
        "patch file locations.",
    "Parse the staged record":
        "Turns the record's KEY=VALUE lines into a dict (zdlra_staged).",
    "Read the conf file staging set up":
        "Reads patch.conf_<SR>: the target versions, the switch type and the patch files.",
    "Parse the conf file":
        "Turns the conf file into a dict (zdlra_conf).",
    "Read the run's records":
        "Reads the lists of phases done and skipped, the steps that must not run twice, and when resume ran.",
    "Parse the run's records":
        "Turns those files into lists (zdlra_done, zdlra_skipped, zdlra_steps) and the resume time.",
}
TASKS["ansible/roles/zdlra_patch/tasks/mark_phase.yml"] = {
    "Record {{ zdlra_phase }} as done":
        "Adds the phase to the finished list (a real run only), so it is skipped when the run is picked up.",
    "Add {{ zdlra_phase }} to phases_done":
        "Writes the phase into phases_done.",
    "Take {{ zdlra_phase }} off phases_skipped":
        "A phase that is done now is no longer skipped, even if an earlier attempt skipped it.",
    "Mark the result of {{ zdlra_phase }} as used":
        "For a racli phase: marks its step's result as used, so a later run of the phase starts the step again "
        "rather than taking this old result.",
    "Record {{ zdlra_phase }} as skipped":
        "Records that the phase ran but had nothing to do, so the report can say so.",
    "Record {{ zdlra_phase }} as not done":
        "Takes a phase off the finished list, so it runs again (used when a phase must be repeated).",
    "Update the list of finished phases":
        "Updates zdlra_done in memory too, so the rest of this play sees the change.",
}
TASKS["ansible/roles/zdlra_patch/tasks/set_status.yml"] = {
    "Status: {{ zdlra_status }}":
        "Writes the run's status file.",
    "Log the status":
        "Adds the status change to the run's log, with the time.",
}
TASKS["ansible/roles/zdlra_patch/tasks/controller_state.yml"] = {
    "Read the controller's record of the run":
        "Reads the run's JSON record on the controller (empty when there is none yet).",
    "Parse it":
        "Turns it into zdlra_cstate for the tasks that called this file.",
    "Save the change":
        "Only when the caller passed changes: merges them in and saves the record.",
    "Merge the change":
        "Combines the changes with what was recorded.",
    "Write the record":
        "Saves the record on the controller.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/approve.yml":
        "The human checkpoint at the end of the precheck. You read the results and type APPROVE; nothing that changes "
        "the appliance can run until you do. The approval is saved with a fingerprint, so it only covers what you saw.",
    "ansible/roles/zdlra_patch/tasks/confirm.yml":
        "An extra YES prompt before a step that changes the appliance, so nothing big starts by accident. Off in a dry "
        "run, and can be turned off with zdlra_confirm_steps=false.",
    "ansible/roles/zdlra_patch/tasks/require_approval.yml":
        "The gate in front of every phase that changes the appliance: is there an approval for this run, recent enough, "
        "and does it still match the precheck results and the staged archive?",
    "ansible/roles/zdlra_patch/tasks/fingerprint.yml":
        "Works out a checksum of the precheck results and the staged archive. approve.yml saves it with the approval and "
        "require_approval.yml compares it, so a changed archive or new results need a new approval.",
    "ansible/roles/zdlra_patch/tasks/refuse_if_running.yml":
        "Makes sure two long commands never run at once on the node. If the command running is this run's own step from "
        "an earlier attempt, the phase waits for it rather than starting it again.",
    "ansible/roles/zdlra_patch/tasks/failed.yml":
        "What happens when anything in the run fails (the rescue section of zdlra_patch.yml): it records where, tells "
        "you how to carry on once it is fixed, or how to undo the run, and stops.",
    "ansible/roles/zdlra_patch/tasks/finish.yml":
        "The end of a run that worked: records it as completed and shows the report.",
    "ansible/roles/zdlra_patch/tasks/step_mark_done.yml":
        "Records a step that must never run twice once it has worked (the cell patch, a switch upgrade), so a picked-up "
        "run skips it even though its phase is not finished yet.",
    "ansible/roles/zdlra_patch/tasks/node_ready.yml":
        "Waits for a node to come back after a reboot, with its database up, before the run moves on.",
    "ansible/roles/zdlra_patch/tasks/patch_location.yml":
        "Finds the folder where staging unzipped the cell or switch patch. Its name changes with every release, so it "
        "is looked up, not configured.",
})
TASKS["ansible/roles/zdlra_patch/tasks/approve.yml"] = {
    "Work out the fingerprint of what is approved":
        "Fingerprints the precheck results and the archive you are about to approve.",
    "Ask for approval":
        "Shows where the results are and waits for you to type APPROVE.",
    "Check the answer":
        "Anything other than APPROVE, or no answer, stops the run.",
    "Find who approved it":
        "Notes the user who approved, for the record.",
    "Save the approval":
        "Writes precheck_approval.txt: who, when and the fingerprint. Later phases and picked-up runs check it.",
    "Approved":
        "Confirms the approval was saved.",
}
TASKS["ansible/roles/zdlra_patch/tasks/confirm.yml"] = {
    "Confirm": "Asks only in a real run with confirmations on.",
    "Confirm: {{ zdlra_confirm_text }}": "Says what is about to happen and waits for YES.",
    "Check the answer": "Anything but YES stops the run before the step starts.",
}
TASKS["ansible/roles/zdlra_patch/tasks/require_approval.yml"] = {
    "Check the precheck approval":
        "Done unless approval is turned off (zdlra_precheck_require_approval).",
    "Read the approval":
        "Reads the saved approval of this run.",
    "Work out the fingerprint of the precheck results now":
        "Fingerprints the results and the archive as they are now, to compare.",
    "Read the approval's fields":
        "Gets the approval's run, dry-run flag, time and fingerprint.",
    "Check it covers this run as it is now":
        "Stops unless the approval is for this run, from a real precheck for a real run, recent enough, and with the "
        "same fingerprint.",
}
TASKS["ansible/roles/zdlra_patch/tasks/fingerprint.yml"] = {
    "Fingerprint the precheck results and the staged archive":
        "Checksums the precheck result files and the staged archive's checksum together, the same way zdlra_patch.sh does.",
    "Remember the fingerprint":
        "Keeps it as zdlra_fingerprint for the caller.",
}
TASKS["ansible/roles/zdlra_patch/tasks/refuse_if_running.yml"] = {
    "{{ zdlra_phase }}: look for this run's own command":
        "Is this run's own step for this phase still running from an earlier attempt?",
    "{{ zdlra_phase }}: look for any long command on the node":
        "Is any patchmgr, racli upgrade step or Oracle precheck running on the node?",
    "{{ zdlra_phase }}: refuse":
        "Stops if something else is running, since two at once could damage the appliance.",
    "{{ zdlra_phase }}: picking up this run's own command":
        "Says the phase will wait for its own running step instead of starting a new one.",
}
TASKS["ansible/roles/zdlra_patch/tasks/failed.yml"] = {
    "Record where it failed":
        "Sets the run's status to failed at this phase, unless the failure was a refusal that changed nothing.",
    "Read the controller's record of the run":
        "Reads whether the blackout and suspended jobs are on, to mention them.",
    "Read which replication servers are still paused":
        "Reads which replication servers are still paused, to list them.",
    "How to go on":
        "Prints the command that carries on with this run, and what is still left on (blackout, jobs, paused servers).",
    "Stop":
        "Fails the play, so the run ends as failed.",
}
TASKS["ansible/roles/zdlra_patch/tasks/finish.yml"] = {
    "Record the run as completed": "Sets the run's status to completed.",
    "Read the report": "Reads the report written by the report phase.",
    "Show the report": "Prints it at the end of the output.",
    "Done": "Says the run completed, with anything to repeat (such as OEM jobs that could not be resumed).",
}
TASKS["ansible/roles/zdlra_patch/tasks/step_mark_done.yml"] = {
    "Record {{ zdlra_step }} in steps_done": "Adds the step to steps_done in the run folder.",
    "Mark the result of {{ zdlra_step }} as used": "So a later attempt does not take this old result as its own.",
    "Update the list of finished steps": "Updates zdlra_steps for the rest of the play.",
}
TASKS["ansible/roles/zdlra_patch/tasks/node_ready.yml"] = {
    "{{ zdlra_ready_node }}: wait for ssh": "Waits until the node answers on ssh again.",
    "{{ zdlra_ready_node }}: wait until it is ready": "Repeats the ready check (a database pmon process running) until it passes or the time is up.",
    "{{ zdlra_ready_node }}: not ready": "Stops the run when the node is not ready in time, since the next pass would patch from or to it.",
    "{{ zdlra_ready_node }}: ready": "Says the node is back.",
}
TASKS["ansible/roles/zdlra_patch/tasks/patch_location.yml"] = {
    "Find the {{ zdlra_loc_var }} patch folder": "Finds the zip named in the staged record and lists its one top folder under the patch tmp folder.",
    "Read the {{ zdlra_loc_var }} patch folder": "Sets zdlra_loc_dir, or zdlra_loc_problem if it cannot be found.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/detached.yml":
        "How every long command is run (patchmgr, a racli upgrade step, Oracle's precheck): started through "
        "zdlra_detached.sh in a screen session of its own, then waited for. Ansible only watches; if ssh drops or the "
        "playbook is stopped, the command carries on, and the next attempt waits for it or uses its result.",
    "ansible/roles/zdlra_patch/tasks/sql.yml":
        "How the run talks to the recovery appliance database: SQL as raAutomation through zdlra_sql.sh, with the "
        "password kept out of every log. Used by quiesce, resume, verify and the precheck's look ahead.",
    "ansible/roles/zdlra_patch/tasks/racli_step.yml":
        "Runs one racli upgrade step (preinstall, alter, update) through detached.yml and checks its log for the success "
        "line. The three ra_ phases use it.",
    "ansible/roles/zdlra_patch/tasks/patchmgr_step.yml":
        "Runs one patchmgr command (for cells or switches) through detached.yml and checks its log the way Oracle's docs "
        "say to judge success.",
    "ansible/roles/zdlra_patch/tasks/precheck_script.yml":
        "Runs Oracle's ZDLRA precheck script and decides from its summary whether the run may go on. Used before patching "
        "(precheck phase) and after (postcheck), where it also shows what changed.",
})
TASKS["ansible/roles/zdlra_patch/tasks/detached.yml"] = {
    "{{ zdlra_job_what }}: settle where it runs":
        "Works out the node, the pid file and the screen session name for this command.",
    "{{ zdlra_job_what }}: name its log for the status":
        "Writes which log belongs to the running step, so the status playbook can show its last lines.",
    "{{ zdlra_job_what }}: start it in a screen session of its own":
        "Starts the command in screen, unless it is already running or already finished from an earlier attempt.",
    "{{ zdlra_job_what }}: what happened":
        "Says whether it was started now, is still running from an earlier attempt, or had already finished, and how "
        "to watch it with screen -r.",
    "{{ zdlra_job_what }}: wait (up to {{ zdlra_job_warn_minutes }} min before a warning)":
        "Checks on it every so often until it ends, up to the warning time.",
    "{{ zdlra_job_what }}: still running past {{ zdlra_job_warn_minutes }} min":
        "When it runs longer than expected: warns, and keeps waiting; it is never stopped.",
    "{{ zdlra_job_what }}: warn, and keep waiting":
        "Warns that it is taking longer than usual.",
    "{{ zdlra_job_what }}: wait (up to {{ zdlra_wait_max_hours }}h)":
        "Keeps waiting, up to the longest wait allowed.",
    "{{ zdlra_job_what }}: stop watching":
        "Stops the playbook, not the command, after the longest wait. The command keeps running; run again to wait again.",
    "{{ zdlra_job_what }}: the last poll":
        "Keeps the last status read, whichever of the two waits produced it.",
    "{{ zdlra_job_what }}: ended without an exit status":
        "The command disappeared without recording how it ended (killed, or the node rebooted).",
    "{{ zdlra_job_what }}: record it as killed":
        "Records it as exit 99, so the next attempt starts it again rather than waiting for it.",
    "{{ zdlra_job_what }}: stop#1":
        "Stops the run, saying the command was killed.",
    "{{ zdlra_job_what }}: read its exit status":
        "Takes the exit status the command recorded.",
    "{{ zdlra_job_what }}: wait for its screen session to close":
        "Waits a moment for screen to close, so the next step does not mistake it for a command still running.",
    "{{ zdlra_job_what }}: its screen session is still open":
        "Warns if screen is still open after the wait.",
    "{{ zdlra_job_what }}: tidy up":
        "Removes the pid file and the running-step marker.",
    "{{ zdlra_job_what }}: last lines of its log":
        "Reads the end of the command's log.",
    "{{ zdlra_job_what }}: exit status {{ zdlra_job_rc }}":
        "Shows the exit status and the end of the log; the caller decides what it means.",
    "{{ zdlra_job_what }}: could not enter the folder":
        "Exit 97 means the folder to run in was missing, so the command never started.",
    "{{ zdlra_job_what }}: mark the result as used":
        "Marks that result as used, so the next attempt runs the command for real.",
    "{{ zdlra_job_what }}: stop#2":
        "Stops the run, naming the folder that is missing.",
}
TASKS["ansible/roles/zdlra_patch/tasks/sql.yml"] = {
    "SQL (shown): {{ zdlra_sql_text | truncate(160) }}": "Shows the SQL about to run (never the connect string).",
    "Run the SQL": "Runs it through zdlra_sql.sh. A statement that changes something is only shown in a dry run.",
    "Read the result": "Sets zdlra_sql_rows and zdlra_sql_ok for the caller.",
    "SQL failed": "Stops the run on an SQL error, unless the caller said it is not fatal.",
    "SQL failed (going on)": "Warns about an SQL error the caller can live with.",
}
TASKS["ansible/roles/zdlra_patch/tasks/racli_step.yml"] = {
    "racli {{ zdlra_ra_name }}: run it": "Runs the racli command detached, or picks up its earlier run.",
    "racli {{ zdlra_ra_name }}: look for the success line": "racli can exit 0 without succeeding, so its log must also contain the success line.",
    "racli {{ zdlra_ra_name }}: failed": "A non-zero exit or no success line.",
    "racli {{ zdlra_ra_name }}: mark the result as used": "So that the next attempt runs it again instead of reusing the failure.",
    "racli {{ zdlra_ra_name }}: stop": "Stops the run with where to find the log.",
    "racli {{ zdlra_ra_name }}: completed": "Says the step worked.",
}
TASKS["ansible/roles/zdlra_patch/tasks/patchmgr_step.yml"] = {
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: run it": "Runs patchmgr detached from the patch folder, or picks up its earlier run.",
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: check its log": "Looks in the log for the success lines and for any FAILED line.",
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: result": "Decides success: exit 0, both success lines, and no FAILED lines.",
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: ok?": "Sets zdlra_pm_ok and zdlra_pm_problem for the caller.",
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: mark the result as used": "So a check or a failed step runs again next time; a patch or upgrade that worked keeps its result until it is recorded as done.",
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: failed": "Stops the run, unless the caller handles the failure itself (as the cell prereq check does).",
    "patchmgr {{ zdlra_pm_prefix }} {{ zdlra_pm_name }}: completed": "Says the step worked.",
}
TASKS["ansible/roles/zdlra_patch/tasks/precheck_script.yml"] = {
    "Check the precheck script is set": "A precheck is required but no script is configured: stop.",
    "Run the precheck": "Everything about one precheck run, when a script is configured.",
    "Check the precheck script is there": "Makes sure the script exists on the node.",
    "Check SR_NUMBER and the conf file, if the arguments use them": "If the command line needs the SR number or the conf file, they must be known.",
    "Work out the command": "Fills the SR number and conf file into the precheck's arguments.",
    "Create the results folder": "Creates precheck_before or precheck_after in the run folder.",
    "Run the precheck, detached": "Runs it detached and fresh (never an old result), because it installs and rolls back an RPM and must not be cut short.",
    "Record its exit code": "Saves the exit code with the results.",
    "Mark its result as used": "So a later precheck runs again.",
    "Stop if it was killed": "An exit of 128 or more means the script was killed: its results cannot be trusted.",
    "Read the summary": "Reads the last FAILURE SUMMARY section of its output.",
    "Sort the summary into failures and warnings": "Splits the summary into [FAIL] and [WARN] items.",
    "Save the failure and warning lists": "Saves both lists, to compare with after patching.",
    "Decide what blocks": "Works out which failures (and warnings, if they count) are not waived. Those stop the run.",
    "Show the precheck results": "Shows the failures, warnings and waived items.",
    "Compare with before patching": "After patching: shows which items are new and which went away since before.",
    "Read the before lists": "Reads the lists saved by the precheck before patching.",
    "Show what changed": "Lists items new since before, and items that are gone.",
    "Stop on blocking items": "Stops the run while any failure is not waived.",
    "Stop on a non-zero exit with no summary": "Without a summary there is nothing to judge by, so a non-zero exit stops the run.",
    "Precheck passed": "Says the precheck passed.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/phase_precheck.yml":
        "The precheck phase, the first phase of every run and the only one that needs no approval. It checks that the "
        "appliance is healthy and the patches are staged, runs Oracle's precheck, shows what the next phases will do, "
        "and ends by asking you to approve. Running it again replaces the earlier approval.",
    "ansible/roles/zdlra_patch/tasks/plan.yml":
        "The look ahead you read before typing APPROVE: which replication servers quiesce will pause, the incoming "
        "backups, the RA software and gold images, and the cells and switches with their versions now and their "
        "targets. It changes nothing.",
})
TASKS["ansible/roles/zdlra_patch/tasks/phase_precheck.yml"] = {
    "A new precheck replaces the last one": "Removes the earlier pass and approval, so an old approval can never cover new results.",
    "Mark the precheck as not done": "Takes precheck off the finished list until this one passes.",
    "Read racli version": "Reads the appliance software version now.",
    "Show racli version": "Shows it, for the record.",
    "Check the appliance status": "racli status appliance: is everything up before patching starts?",
    "Show the appliance status": "Shows that status.",
    "Check the patches were staged": "Makes sure staging finished on this node and recorded the archive and conf file.",
    "The precheck undoes the pre-install": "The precheck rolls back what ra_preinstall installs, so ra_preinstall must run again afterwards (unless the update is already done).",
    "Mark ra_preinstall as not done": "Takes ra_preinstall off the finished list.",
    "Drop a pre-install result left by an earlier attempt": "So ra_preinstall really runs again, instead of reusing an old result.",
    "Check free space for the work folder": "A quick check first, since Oracle's precheck can take an hour.",
    "Check SQL works as raAutomation": "Makes sure the SQL login works now, since quiesce, resume and verify need it.",
    "Run Oracle's precheck": "Runs Oracle's precheck script and judges its summary (precheck_script.yml).",
    "Show what the next phases will deal with": "The read-only look ahead (plan.yml).",
    "Mark the precheck as passed": "Records that the precheck passed, with its time.",
    "Ask the operator to approve the precheck": "You review and type APPROVE (approve.yml).",
}
TASKS["ansible/roles/zdlra_patch/tasks/plan.yml"] = {
    "Which SQL settings are still empty": "Finds SQL settings that were never filled in, so their part is reported as not set up instead of failing.",
    "Replication and incoming backups": "What quiesce will deal with, read with SQL.",
    "Read the replication pairs": "Reads the replication pairs and their state.",
    "Show the replication pairs": "Shows them.",
    "List the replication servers quiesce will pause": "Lists the replication servers that are running now, which quiesce will pause.",
    "Show them": "Shows that list.",
    "Count incoming backups": "Counts the backups running now, which quiesce will wait for.",
    "Show the count": "Shows the count.",
    "List the incoming backup sessions": "When there are some, lists them.",
    "Replication and incoming backups not set up": "Says which SQL settings must be filled in for this part.",
    "Check the RA software and the gold images": "Makes sure the ZDLRA software and the gold images the RA phases need are where staging put them.",
    "Show the RA upgrade plan": "Shows the RA version now, the target, and the files the RA phases will use.",
    "Find the cell patch": "Finds the cell patch folder.",
    "Read the cell versions": "Reads every cell's version now.",
    "Show the cell plan": "Shows each cell's version against the target.",
    "Show the switch plan (not RoCE)": "On a rack without RoCE switches, says the switches phase will be skipped.",
    "RoCE switches": "On a RoCE rack, reads the switch patch and versions.",
    "Find the switch patch": "Finds the switch patch folder.",
    "Read the switch versions": "Reads every switch's version now.",
    "Show the switch plan": "Shows each switch's version against the target.",
    "Show the admin switch plan": "Says what the admin_switches phase will do, or that it will be skipped.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/phase_quiesce.yml":
        "The quiesce phase, the first change to the appliance: it pauses the replication servers that are running "
        "(recording each, so resume undoes only those) and waits for incoming backups to finish, so nothing is writing "
        "to the appliance when patching starts.",
    "ansible/roles/zdlra_patch/tasks/quiesce_pause_one.yml":
        "Pauses one replication server, recording it before and after, so a stop at any moment can never leave a "
        "server paused and forgotten.",
    "ansible/roles/zdlra_patch/tasks/phase_snapshot.yml":
        "The snapshot phase: saves the appliance's version and status before patching, so postcheck can show what "
        "changed.",
    "ansible/roles/zdlra_patch/tasks/phase_postcheck.yml":
        "The postcheck phase, after all patching: saves the same snapshot again and compares, runs Oracle's precheck "
        "again, and makes the version table that shows each component against its target.",
    "ansible/roles/zdlra_patch/tasks/phase_resume.yml":
        "The resume phase: resumes the replication servers this run paused, and only those, and records when, so verify "
        "can count new traffic from then. After this no patch phase may run again.",
    "ansible/roles/zdlra_patch/tasks/resume_one.yml":
        "Resumes one replication server and moves it from the paused list to the resumed list, so another attempt only "
        "retries the rest.",
    "ansible/roles/zdlra_patch/tasks/phase_report.yml":
        "The report phase: writes report.txt from the run's records (approval, paused and resumed servers, version table).",
    "ansible/roles/zdlra_patch/tasks/phase_verify.yml":
        "The verify phase, last of all, after the OEM jobs are resumed: waits for new backups (and replication, if this "
        "run paused it) to arrive, to show the appliance is working again. Nothing arriving is a warning, not a failure.",
    "ansible/roles/zdlra_patch/tasks/verify_one.yml":
        "Waits for one verify count to go above zero.",
})
TASKS["ansible/roles/zdlra_patch/tasks/phase_quiesce.yml"] = {
    "Resume has to run again after this": "Takes resume off the finished list, since what is paused now must be resumed later.",
    "Forget an earlier resume": "After an earlier resume, everything must be paused again, not taken as still paused.",
    "Which SQL settings are still empty": "Finds the SQL settings quiesce needs that are not filled in.",
    "Stop if quiesce is not set up": "A real run will not patch with replication and backups unmanaged, unless you allow it.",
    "Skip quiesce, as it is not set up": "Says quiesce is skipped and why.",
    "Pause replication and wait for incoming backups": "The quiesce itself, when the SQL is set up.",
    "List the replication servers to pause": "Lists the replication servers that are running now.",
    "Check their names": "The names go into SQL, so they must be plain names.",
    "Read which ones this run already paused": "So a second attempt does not pause one twice.",
    "Pause each one": "Pauses each server (quiesce_pause_one.yml).",
    "Not waiting for incoming backups": "When the wait is turned off: shows how many backups are still running.",
    "Count incoming backups": "Counts the backups running now.",
    "Say so": "Says the wait is skipped, with the count.",
    "Wait for incoming backups to finish": "Waits until no incoming backups run, up to the time limit.",
    "Wait until no incoming backups run (up to {{ zdlra_quiesce_timeout_minutes }} min)": "Counts the running backups again and again until there are none.",
    "Could not count incoming backups": "If the count cannot be read, it is not safe to go on.",
    "Incoming backups: {{ zdlra_backups.stdout | trim }}": "Shows the last count.",
    "Still running after the time limit": "Backups still running after the limit.",
    "List them": "Lists the sessions still running.",
    "Show them": "Shows them.",
    "Stop before patching": "Stops before anything is patched; run again once they finish, or skip the wait.",
}
TASKS["ansible/roles/zdlra_patch/tasks/quiesce_pause_one.yml"] = {
    "{{ zdlra_server }}: already paused by this run": "Skips a server this run already paused.",
    "{{ zdlra_server }}: pause it": "Pauses it, with the records around it.",
    "{{ zdlra_server }}: list it as paused first": "Listed before the pause, so resume finds it even if the run stops right after.",
    "{{ zdlra_server }}: pause": "Runs the pause SQL.",
    "{{ zdlra_server }}: the pause failed": "The pause did not work.",
    "{{ zdlra_server }}: take it off the list": "There is nothing to resume, so take it off the list.",
    "{{ zdlra_server }}: stop": "Stops the run.",
    "{{ zdlra_server }}: confirmed paused": "Records the pause as confirmed.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_snapshot.yml"] = {
    "Create the snapshot folder": "Creates snapshot_before in the run folder.",
    "Save racli version and appliance status": "Saves each command's output to a file.",
    "Snapshot saved": "Says where it is.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_postcheck.yml"] = {
    "Create the after snapshot folder": "Creates snapshot_after in the run folder.",
    "Save racli version and appliance status": "Saves the same outputs as the snapshot phase did.",
    "Compare with the snapshot before patching": "Shows the differences between before and after.",
    "Run Oracle's precheck again": "Runs the precheck again and shows what changed since before (can be turned off).",
    "Make the version table": "Every component against its target (versions.yml); a component this run patched that is off target fails.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_resume.yml"] = {
    "Record when resume ran (verify counts from then)": "Saves the node's time, so verify counts only new backups and replication.",
    "Read which servers this run paused": "Reads replication_paused.txt.",
    "Set the list": "Turns it into a list.",
    "Nothing to resume": "Says so when this run paused nothing.",
    "Check the resume statement is set": "Servers are paused but no resume SQL is set: stop, so they are not left paused silently.",
    "Resume each one": "Resumes each server (resume_one.yml).",
}
TASKS["ansible/roles/zdlra_patch/tasks/resume_one.yml"] = {
    "{{ zdlra_server }}: resume": "Runs the resume SQL.",
    "{{ zdlra_server }}: record it": "Moves it from paused to resumed (a real run only).",
    "{{ zdlra_server }}: add it to the resumed list": "For the report.",
    "{{ zdlra_server }}: take it off the paused list": "So another attempt does not resume it again.",
    "{{ zdlra_server }}: resumed": "Says it was resumed.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_report.yml"] = {
    "Re-read the run's records": "Reads the latest lists of phases done and skipped.",
    "Read the approval, the paused servers and the version table": "Reads the files the report is made from.",
    "Write the report": "Fills report.txt.j2 into report.txt in the run folder.",
    "Report written": "Says where it is.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_verify.yml"] = {
    "Re-read the run's records (when resume ran)": "Reads when resume ran.",
    "Read the node's clock": "The time to count from, if resume did not run.",
    "Work out what to check": "Counts from when resume ran, or from now.",
    "Did this run pause any replication?": "Replication is only checked if this run paused it.",
    "Set the checks": "New backups always; replication too when it was paused.",
    "Wait for each to arrive": "Waits for each count (verify_one.yml).",
    "Write the results": "Saves the results in the run folder.",
    "Add them to the report": "Adds them to report.txt.",
    "Show the results": "Shows them; nothing arriving is a warning to look into.",
}
TASKS["ansible/roles/zdlra_patch/tasks/verify_one.yml"] = {
    "Wait for {{ zdlra_vf_check.name }} since {{ zdlra_vf_since }} (up to {{ zdlra_verify_timeout_minutes }} min)": "Runs the count again and again until it is above 0 or the time is up.",
    "Note the result for {{ zdlra_vf_check.name }}": "Records whether it arrived.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/phase_ra_preinstall.yml":
        "The ra_preinstall phase: racli run preinstall with the new ZDLRA software, the first step of the RA upgrade. "
        "It must come after the precheck, which rolls back what it installs.",
    "ansible/roles/zdlra_patch/tasks/phase_ra_alter.yml":
        "The ra_alter phase: racli alter appliance installs the new grid and database homes from the gold images the "
        "precheck put in place.",
    "ansible/roles/zdlra_patch/tasks/phase_ra_update.yml":
        "The ra_update phase: racli update appliance patches the appliance software (about 2 hours). After a failure, "
        "running it again carries on where it stopped. The version is checked against the target afterwards.",
    "ansible/roles/zdlra_patch/tasks/phase_cells.yml":
        "The cells phase: patches the storage cells with patchmgr from the first compute node. Prereq check first (with "
        "recovery steps if it fails), a YES, then the patch, then every cell's version is checked. A patch that worked "
        "is never run again, even after a stop.",
    "ansible/roles/zdlra_patch/tasks/cell_versions.yml":
        "Reads every storage cell's image version with dcli, for the plan, the cells phase and the version table.",
})
TASKS["ansible/roles/zdlra_patch/tasks/phase_ra_preinstall.yml"] = {
    "Work out the pre-install command": "Builds the racli command with the ZDLRA software named in the staged record.",
    "Check the staged record names the ZDLRA software": "Staging must have recorded which zip is the ZDLRA software.",
    "Look for the ZDLRA software zip and an earlier attempt's result": "Is the zip there, and did an earlier attempt leave a result or a running step?",
    "[dry-run] pre-install": "In a dry run, shows the command it would run.",
    "Pre-install": "The real pre-install.",
    "Check the ZDLRA software zip is there": "A new run needs the zip; one picking up an earlier attempt does not.",
    "Confirm and mark the start": "Only for a new run of the step.",
    "Confirm the pre-install": "Asks for YES.",
    "Mark the start": "Notes the start time, so only a done file written after it counts as this run's success.",
    "Run racli run preinstall": "Runs it detached and checks the success line (racli_step.yml).",
    "Look for failed checks and the done file": "racli can say success while a check failed, so the log and the done file are checked too.",
    "Pre-install did not pass": "A check failed or the done file is missing.",
    "Mark the result as used": "So the next attempt runs it again.",
    "Stop": "Stops the run with what failed.",
    "Pre-install passed": "Says the pre-install passed.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_ra_alter.yml"] = {
    "Work out the alter command and the gold images": "Builds the racli command and the gold image paths.",
    "Look for the gold images and an earlier attempt's result": "Are the gold images there, and did an earlier attempt leave a result?",
    "Note what's missing": "Lists any gold image that is missing.",
    "[dry-run] alter": "In a dry run, shows the command and any missing image.",
    "Alter": "The real alter.",
    "Check the gold images, and confirm": "Only before a new start.",
    "Check the gold images are there": "Stops if a gold image is missing, before racli starts.",
    "Confirm the alter": "Asks for YES.",
    "Run racli alter appliance": "Runs it detached and checks the success line (racli_step.yml).",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_ra_update.yml"] = {
    "Work out the update command": "Builds the racli update command.",
    "[dry-run] update": "In a dry run, shows the command.",
    "Update": "The real update.",
    "Look for an earlier attempt's result": "Is there a result or a running step from an earlier attempt?",
    "Confirm the update": "Asks for YES before a new start.",
    "Run racli update appliance": "Runs it detached and checks the success line (racli_step.yml).",
    "Read racli version": "Reads the version after the update.",
    "Compare with the target": "Warns if it is not the target version.",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_cells.yml"] = {
    "Find the cell patch": "Finds the cell patch folder staging unzipped.",
    "Read the cell versions": "Reads every cell's version now.",
    "Check what the phase needs": "The patch folder, the target version and the cells must all be known.",
    "Set the cell target": "Sets the target cell version from the conf file.",
    "Show the plan": "Shows each cell against the target.",
    "[dry-run] cells": "In a dry run, shows the commands it would run.",
    "Patch the cells": "The real patch.",
    "Look for an earlier attempt's patch": "Is a -patch running or finished from an earlier attempt?",
    "Are the cells on target already?": "Checks the versions, so a patch that already worked is not run again.",
    "The patch already worked in this run": "Recorded as done: nothing to run.",
    "Decide": "Decides between stop, nothing to do, and patch.",
    "Stop if a version can't be read after an earlier attempt": "An earlier attempt may have worked; patching blind could patch twice.",
    "Every cell is already on target": "Nothing to patch.",
    "Say so": "Says every cell is on target.",
    "Record the patch as done": "Records the patch in steps_done, so it never runs twice.",
    "Patch": "Runs the patch.",
    "Prereq check and confirmation, for a new patch": "Only when nothing is left from an earlier attempt.",
    "Run the prereq check": "patchmgr -patch_check_prereq: can the cells be patched?",
    "The prereq check failed": "Tries the recovery steps, then the check once more.",
    "Say what runs next": "Says the recovery steps will run.",
    "Run the recovery steps": "Runs each configured recovery step.",
    "Run the prereq check again": "Checks again after the recovery.",
    "Stop for review": "A second failure stops for a person to look.",
    "Confirm the patch": "Asks for YES.",
    "Run patchmgr -patch": "Patches the cells (patchmgr_step.yml), or waits for an earlier attempt's run.",
    "Read the cell versions after patching": "imageinfo decides, not what patchmgr printed.",
    "Check every cell is on target": "Fails the phase if any cell is not on the target version.",
}
TASKS["ansible/roles/zdlra_patch/tasks/cell_versions.yml"] = {
    "Read the cell group file": "Reads the cell names from the cell group file.",
    "Ask every cell its image version": "Runs imageinfo -ver on every cell with dcli.",
    "Read the cell versions": "Turns the output into name to version.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/phase_compute.yml":
        "The compute phase: upgrades the compute nodes' Exadata image, which reboots each node. One node runs patchmgr "
        "to upgrade another: the first node upgrades each of the others in turn, then the second node upgrades the "
        "first. Everything is sent to a runner or target node, never this play's host, which reboots in the last pass.",
    "ansible/roles/zdlra_patch/tasks/compute_pass.yml":
        "One compute pass: one node (the runner) upgrades one other node (the target). Precheck, upgrade, then the "
        "target must show the new version and be ready again. A pass can be picked up at any point, and a node is never "
        "upgraded twice.",
    "ansible/roles/zdlra_patch/tasks/compute_check.yml":
        "Judges a finished compute patchmgr from its log, keeps a copy of the log on the controller, and decides whether "
        "warnings stop the run.",
})
TASKS["ansible/roles/zdlra_patch/tasks/phase_compute.yml"] = {
    "Read the controller's record of this run": "Which passes are already done (kept on the controller, as the patch node reboots).",
    "Read the compute patch details on a node that answers": "Reads the node list, the target version, the ISO and the patch folder from the staged record, on the first node that answers.",
    "Parse the compute patch details": "Turns them into facts for the passes.",
    "Check the compute patch details": "All of them must be known before a node is touched.",
    "Work out the passes": "Builds the list of passes: first node upgrades each other node, then the second node upgrades the first.",
    "Show the plan": "Shows the passes in order and which are done.",
    "Upgrade the compute nodes": "The real upgrade.",
    "Check every compute node's staged patch": "Before the first pass: every node must have the same archive staged and the patch in place.",
    "Stop if a node isn't ready for its pass": "Stops before any node is touched if one is not ready.",
    "Run each pass": "Runs each pass (compute_pass.yml).",
    "Wait for the patch node to come back": "The patch node was upgraded last; wait until it is back, with its database, before the next phases run there.",
    "All compute nodes upgraded": "Says the phase is done.",
    "Re-read the run's records": "Reads the run's records again from the rebooted patch node.",
}
TASKS["ansible/roles/zdlra_patch/tasks/compute_pass.yml"] = {
    "Pass {{ zdlra_c_runner }} -> {{ zdlra_c_tgt }} already done": "Skips a pass the controller recorded as done.",
    "Pass: {{ zdlra_c_runner }} upgrades {{ zdlra_c_tgt }}": "The pass itself.",
    "{{ zdlra_c_runner }}: create the run's compute folder": "A folder on the runner for this run's patchmgr files and logs.",
    "{{ zdlra_c_runner }}: write the db_nodes file with only {{ zdlra_c_tgt }}": "patchmgr upgrades the nodes listed in this file, so it lists only the target.",
    "{{ zdlra_c_runner }}: where its jobs stand, and {{ zdlra_c_tgt }}'s version": "Is a precheck or upgrade running or finished there, and what version is the target on?",
    "Read where it stands": "Turns that into facts.",
    "Decide where to start": "Starts at the precheck, goes straight to a running or finished upgrade, or only verifies if the node is already on target.",
    "{{ zdlra_c_tgt }} is already on target": "Says no upgrade is needed.",
    "{{ zdlra_c_runner }}: patchmgr -precheck for {{ zdlra_c_tgt }}": "The precheck for this target.",
    "{{ zdlra_c_runner }}: prepare a new precheck": "Gets the runner ready, unless a precheck is already running.",
    "{{ zdlra_c_runner }}: refuse if a patchmgr is running there": "Unzipping over a running patchmgr would change its files under it.",
    "{{ zdlra_c_runner }}: unzip dbnodeupdate.zip": "Puts a fresh copy of the dbnodeupdate tool in place.",
    "{{ zdlra_c_runner }}: run patchmgr -precheck": "Runs the precheck detached (detached.yml).",
    "{{ zdlra_c_runner }}: check the precheck": "Judges it (compute_check.yml).",
    "{{ zdlra_c_runner }}: read {{ zdlra_c_tgt }}'s version again": "Looks once more just before upgrading, so a node is never upgraded twice.",
    "Stop if a failed upgrade left a version that can't be read": "An earlier upgrade may be half done: a person must look.",
    "Go on to the upgrade": "Moves on to the upgrade.",
    "{{ zdlra_c_runner }}: patchmgr -upgrade for {{ zdlra_c_tgt }} ({{ zdlra_c_tgt }} reboots)": "The upgrade itself.",
    "{{ zdlra_c_runner }}: run patchmgr -upgrade": "Runs the upgrade detached, or waits for one already running.",
    "{{ zdlra_c_runner }}: check the upgrade": "Judges it (compute_check.yml).",
    "{{ zdlra_c_tgt }}: must be on {{ zdlra_c_target }}": "Reads the target's version, retrying while it comes back up.",
    "{{ zdlra_c_tgt }}: check its version": "Fails the pass if the node is not on the target version.",
    "{{ zdlra_c_tgt }}: wait until it is ready": "Waits for the node and its database, before the next pass takes another node down.",
    "Record the pass as done": "Saves the pass in the controller's record.",
}
TASKS["ansible/roles/zdlra_patch/tasks/compute_check.yml"] = {
    "{{ zdlra_cc_what }}: keep a copy of the log": "Copies the patchmgr log to the controller.",
    "{{ zdlra_cc_what }}: read the log": "Looks for the success lines, FAILED lines, node states and warnings.",
    "{{ zdlra_cc_what }}: result": "Decides success and lists any warnings.",
    "{{ zdlra_cc_what }}: failed": "patchmgr did not succeed.",
    "{{ zdlra_cc_what }}: record a bad exit 0 as 98, so it starts again next time": "Otherwise the next attempt would take the exit 0 as success.",
    "{{ zdlra_cc_what }}: stop": "Stops the run with the problem.",
    "{{ zdlra_cc_what }}: SUCCESS WITH WARNING(S)": "Lists the warnings.",
    "{{ zdlra_cc_what }}: stop on warnings for review": "With zdlra_compute_pause_on_warnings, stops until you accept them (zdlra_accept_warnings).",
    "{{ zdlra_cc_what }}: completed": "Says it worked.",
}


FILES.update({
    "ansible/roles/zdlra_patch/tasks/phase_switches.yml":
        "The switches phase: upgrades the RoCE network switches through switch_upgrade.yml. An InfiniBand rack is "
        "skipped with a warning, since its switches are not handled here.",
    "ansible/roles/zdlra_patch/tasks/phase_admin_switches.yml":
        "The admin_switches phase, still a placeholder: a real run skips it with a warning until zdlra_admin_switch_enabled "
        "is set, because its commands are copies of the RoCE ones and must be checked for your site first.",
    "ansible/roles/zdlra_patch/tasks/switch_upgrade.yml":
        "Upgrades one group of switches with patchmgr (shared by switches and admin_switches): precheck, YES, upgrade, "
        "then every switch's version is checked. An upgrade that worked is never run again.",
    "ansible/roles/zdlra_patch/tasks/switch_versions.yml":
        "Reads every switch's version, for the plan, the switch phases and the version table.",
    "ansible/roles/zdlra_patch/tasks/versions.yml":
        "Makes the version table: every component (RA software, compute nodes, cells, switches) against its target, "
        "saved as versions.txt. Components this run patched must be on target; anything else off target is a warning.",
})
TASKS["ansible/roles/zdlra_patch/tasks/phase_switches.yml"] = {
    "InfiniBand rack": "SWITCH_TYPE is ib: nothing to do here.",
    "Skip the switches": "Warns that the InfiniBand switches need to be handled by hand.",
    "Record the phase as skipped": "So the report shows it was skipped.",
    "Check SWITCH_TYPE": "Any value other than roce or ib is a mistake in the conf file: stop.",
    "Upgrade the RoCE switches": "Upgrades them (switch_upgrade.yml).",
}
TASKS["ansible/roles/zdlra_patch/tasks/phase_admin_switches.yml"] = {
    "Admin switches not enabled": "The phase is not turned on.",
    "Say so": "Warns that the admin switch was not upgraded.",
    "Record the phase as skipped": "So the report shows it was skipped.",
    "Admin switches enabled": "The phase is turned on.",
    "InfiniBand rack": "An InfiniBand rack's admin switch needs manual changes.",
    "Skip the admin switches": "Warns and skips.",
    "Check SWITCH_TYPE": "Any value other than roce or ib is a mistake: stop.",
    "Upgrade the admin switches": "Upgrades them (switch_upgrade.yml).",
}
TASKS["ansible/roles/zdlra_patch/tasks/switch_upgrade.yml"] = {
    "{{ zdlra_sw_label }}: find the switch patch": "Finds the switch patch folder staging unzipped.",
    "{{ zdlra_sw_label }}: read the versions now": "Reads every switch's version now.",
    "{{ zdlra_sw_label }}: check what the phase needs": "The patch folder, the target and the switch list must be known.",
    "{{ zdlra_sw_label }}: show the plan": "Shows each switch against the target, or the dry-run commands.",
    "{{ zdlra_sw_label }}: upgrade#1": "The real upgrade.",
    "{{ zdlra_sw_label }}: look for an earlier attempt's upgrade": "Is an upgrade running or finished from an earlier attempt?",
    "{{ zdlra_sw_label }}: on target already?": "Checks the versions, so an upgrade that already worked is not run again.",
    "{{ zdlra_sw_label }}: the upgrade already worked in this run": "Recorded as done: nothing to run.",
    "{{ zdlra_sw_label }}: decide": "Decides between stop, nothing to do, and upgrade.",
    "{{ zdlra_sw_label }}: stop if a version can't be read after an earlier attempt": "An earlier attempt may have worked; upgrading blind could upgrade twice.",
    "{{ zdlra_sw_label }}: every switch is already on target": "Nothing to upgrade.",
    "{{ zdlra_sw_label }}: say so": "Says so.",
    "{{ zdlra_sw_label }}: record the upgrade as done": "Records it in steps_done, so it never runs twice.",
    "{{ zdlra_sw_label }}: upgrade#2": "Runs the upgrade.",
    "{{ zdlra_sw_label }}: precheck and confirmation, for a new upgrade": "Only when nothing is left from an earlier attempt.",
    "{{ zdlra_sw_label }}: run the patchmgr precheck": "patchmgr's switch precheck must pass first.",
    "{{ zdlra_sw_label }}: confirm": "Asks for YES.",
    "{{ zdlra_sw_label }}: run the upgrade": "Runs patchmgr's upgrade (patchmgr_step.yml), or waits for an earlier attempt's run.",
    "{{ zdlra_sw_label }}: read the versions after the upgrade": "Reads every switch's version after.",
    "{{ zdlra_sw_label }}: check the versions": "Compares them with the target.",
    "{{ zdlra_sw_label }}: every switch read must be on target": "Fails if any switch that answered is not on the target.",
    "{{ zdlra_sw_label }}: switches that could not be read": "Warns about switches whose version could not be read.",
}
TASKS["ansible/roles/zdlra_patch/tasks/switch_versions.yml"] = {
    "Read {{ zdlra_sw_group_file }}": "Reads the switch names from the group file.",
    "Ask each switch its version": "Runs the version command for each switch.",
    "Read the switch versions": "Turns the results into a list of name, ok and text.",
}
TASKS["ansible/roles/zdlra_patch/tasks/versions.yml"] = {
    "Read racli version": "The RA software version.",
    "Does this run upgrade the compute nodes?": "If so, compute nodes off target fail; if not, they are only a warning.",
    "Ask the compute nodes their image version": "Runs imageinfo -ver on every compute node.",
    "Read the cell versions": "Every cell's version.",
    "Read the switch versions": "Every RoCE switch's version.",
    "Keep the switch versions": "Keeps them apart from the admin switches' results.",
    "Read the admin switch versions": "The admin switches' versions, when that phase is enabled.",
    "Build the table": "One row per component with its result: OK, CHECK, MISMATCH, NO TARGET or UNREAD.",
    "Save the table to versions.txt": "Saves it in the run folder, for the report.",
    "Show the table": "Prints it.",
    "Count the results": "Counts mismatches, warnings and unread rows.",
    "Warnings": "Lists what needs a look but does not fail the run.",
    "Fail on components not on target": "A component this run patched that is not on target fails the run.",
}


FILES.update({
    "ansible/roles/oem/tasks/blackout.yml":
        "Everything about the OEM blackout: list targets, check the settings, start it (or keep this run's if it is "
        "still on), show it, and end it. The blackout's name is recorded on the controller so the end of the run, or "
        "oem.yml later, ends the right one.",
    "ansible/roles/oem/tasks/jobs.yml":
        "Suspends or resumes the appliance's OEM backup jobs. Oracle's sr_jobs_new.ksh writes a script with one emcli "
        "command per job; this runs that script and checks every job in its log. Some jobs failing is a warning, none "
        "working is a failure.",
    "ansible/roles/oem/tasks/login.yml":
        "Makes sure emcli is logged in, logging in if needed. Run before every OEM step, because a patch window takes "
        "hours and the session can expire.",
})
TASKS["ansible/roles/oem/tasks/blackout.yml"] = {
    "Settle the blackout record": "Where this appliance's blackout name is recorded.",
    "Log in to EM": "Makes sure emcli has a session (login.yml).",
    "List the EM targets of {{ zdlra }}": "For oem_action=targets: helps you fill in the blackout targets.",
    "Ask EM": "Lists the EM targets whose name contains the appliance name.",
    "Show them": "Shows the name and type of each.",
    "Read the recorded blackout": "Reads the name of the blackout recorded for this appliance, if any.",
    "Is it over?": "Asks EM whether the recorded blackout has ended.",
    "Remember its name#1": "Keeps the recorded blackout's name.",
    "Ask EM about it": "Gets its details; only a clear ended, stopped or expired counts as over.",
    "Read the answer": "Sets oem_blackout_over.",
    "Start": "For start and check.",
    "Check the targets and the reason are set": "The targets and reason must be filled in, not placeholders.",
    "Read the blackout reasons": "Reads the reasons EM accepts.",
    "Check the reason is a known one": "The reason must be one EM knows, or create_blackout would fail mid-window.",
    "Keep this run's blackout": "A picked-up run keeps its own blackout if it is still on.",
    "Refuse while another blackout is recorded": "Never starts a second blackout over one still on.",
    "Create the blackout": "When there is none, or the recorded one is over.",
    "{{ '[dry-run] ' if oem_dry or oem_action == 'check' else '' }}create_blackout": "Shows the create_blackout command.",
    "Retire the record of the ended blackout": "Renames the old record, keeping it as history.",
    "Create it": "Creates it for real.",
    "Run create_blackout": "Creates the blackout with emcli.",
    "Record it": "Records its name, so status and stop find it.",
    "Remember its name#2": "Keeps the new blackout's name for the caller.",
    "Started": "Says it started.",
    "Status": "Shows the recorded blackout's details.",
    "Stop": "For stop.",
    "Check one is recorded": "There must be a recorded blackout to end.",
    "{{ '[dry-run] ' if oem_dry else '' }}stop_blackout": "Shows the stop_blackout command.",
    "End it": "Ends it for real.",
    "Run stop_blackout": "Ends it with emcli; one that already ended counts as done.",
    "Retire the record": "Renames the record, so the next start sees no blackout on.",
    "Stopped": "Says it ended.",
}
TASKS["ansible/roles/oem/tasks/jobs.yml"] = {
    "Work out the {{ oem_jobs_action }} command": "Fills the appliance's jobs name into the configured command.",
    "No command set": "Warns that this step is skipped because no command is configured.",
    "[dry-run] {{ oem_jobs_action }} OEM jobs": "In a dry run, shows the command.",
    "{{ oem_jobs_action | capitalize }} the OEM jobs": "Does it for real.",
    "Log in to EM": "Makes sure emcli has a session (login.yml).",
    "Mark the time": "So the script this call writes can be told apart from older ones.",
    "Run {{ oem_jobs_cmd | join(' ') }}": "Runs sr_jobs_new.ksh, which writes the job script.",
    "Show its output": "Shows what it printed.",
    "Check it worked": "It can exit 0 on a usage error, so its output is checked too.",
    "Run the script it wrote": "Runs the job script and checks each job.",
    "Find the one new script": "Finds the script written just now.",
    "Remove the marker": "Removes the time marker.",
    "Check there is exactly one": "None or several would be a surprise: stop rather than guess.",
    "Run {{ oem_found.stdout_lines[0] | basename }} (about 30 min is normal)": "Runs the emcli commands, with the output in a log next to it.",
    "Check each job in its log": "Every job the script names must be reported as suspended or resumed in the log.",
    "Count the jobs": "Counts the jobs and the ones that did not work.",
    "Jobs not reported successfully": "Warns about each job that did not work.",
    "Fail if no job worked": "None at all is a failure.",
    "Note jobs not resumed": "Keeps the warning, to repeat at the end of the run.",
    "Done": "Says how many jobs worked.",
}
TASKS["ansible/roles/oem/tasks/login.yml"] = {
    "Check the emcli session": "emcli sync fails when there is no session.",
    "Log in to EM": "Logs in when there is no session.",
    "Check a login is set up": "A user to log in as must be configured.",
    "Log in as {{ oem_em_user }}": "Logs in with the password from the vault.",
    "Sync after login": "Checks the new session works.",
}


TASKS["zdlra_patch.sh"] = {
    "log()": "Every message goes through here: a timestamped line on the screen and in the run's log, which is the record of the run.",
    "info()": "Logs a normal progress message.",
    "warn()": "Logs something that needs a look but does not stop the run.",
    "err()": "Logs an error.",
    "die()": "Logs an error and stops the script; the exit trap then records the run as failed.",
    "usage()": "Prints the help (-h).",
    "run_ro()": "Runs a read-only command even in a dry run, so a dry run shows real answers about the appliance.",
    "confirm()": "Asks you to type YES before a step that changes the appliance. Skipped with --yes and in a dry run.",
    "pid_is_ours()": "Tells whether a saved process id still belongs to this patching, so a reboot cannot make an unrelated process look like a running step.",
    "set_status()": "Writes the run's one-line status, which --status and the jump server read to follow the run.",
    "on_error()": "The ERR trap: says which line failed, so a failure is easy to find in the log.",
    "on_exit()": "The EXIT trap: records how the run ended (completed or failed at a phase), without overwriting the status when nothing was started.",
    "script_signal_traps()": "Makes Ctrl-C, a kill or a hang-up end the script as a failure, not a success.",
    "acquire_lock()": "Makes sure only one patch run works on the node at a time, and hands the lock over cleanly to the background process.",
    "phase_done()": "Is this phase finished in this run? Used to skip finished phases when a run is continued.",
    "phase_mark_done()": "Records a phase as finished (real runs only), so --continue skips it.",
    "phase_mark_skipped()": "Records a phase that had nothing to do this time, without counting it as done.",
    "phase_still_skips()": "Would this phase still have nothing to do with today's settings?",
    "phases_still_skipped()": "The skipped phases that still would skip, so a phase that now has work (such as admin_switches once enabled) runs.",
    "phase_undone()": "Takes a phase off the finished list, so it runs again (the precheck does this for ra_preinstall).",
    "phase_index()": "A phase's position in the fixed order, used to keep phases in order and check the list you gave.",
    "parse_args()": "Reads the command-line options into settings.",
    "load_config()": "Reads zdlra_patch.conf, which overrides the defaults at the top of the script, then checks the settings.",
    "config_password_check()": "Warns if the config holds a password and others can read it.",
    "init_run()": "Starts a new run (new id and folder) or picks up the one given with --run-id, and opens its log.",
    "effective_status()": "The run's real state: a status that says running, but whose process is gone, is shown as failed so nobody waits for it.",
    "show_status()": "--status: prints where a run is, what is running, and its latest log lines. The jump server uses it to watch.",
    "extract_summary_items()": "Pulls the [FAIL] or [WARN] lines out of Oracle's precheck summary, to judge it and compare before and after.",
    "log_item_changes()": "Logs which precheck failures or warnings are new after patching, and which went away.",
    "run_external_precheck()": "Runs Oracle's precheck and decides from its summary whether the run may go on. Used by precheck and postcheck.",
    "precheck_fingerprint()": "A checksum of the precheck results and the staged archive, so an approval only covers what you reviewed.",
    "staged_value()": "Reads one field from the staged record that staging wrote.",
    "approve_precheck()": "The human checkpoint: you review the precheck and type APPROVE; who and when are saved with the fingerprint.",
    "require_approval()": "The gate in front of every phase that changes the appliance: approved, recent, and unchanged since.",
    "sql_ready()": "Is the SQL login configured (not still a placeholder)?",
    "sql_env_set()": "Sets up the Oracle environment so sqlplus can run.",
    "sql_rows()": "Runs a query as raAutomation and prints the rows; the password never shows in the process list.",
    "sql_count()": "Runs a count query and checks the answer is a number.",
    "sql_exec()": "Runs a statement that changes something (only shown in a dry run).",
    "missing_sql_settings()": "Lists SQL settings still left as placeholders, so the part that needs them can say so.",
    "report_activity()": "For the precheck review: which replication servers quiesce will pause and which backups it will wait for.",
    "show_rows()": "Prints an optional listing under a heading, for the review.",
    "wait_for_zero()": "Waits until a count reaches zero (such as running backups), up to a time limit.",
    "phase_precheck()": "The precheck phase: health checks, Oracle's precheck, the look ahead, then your approval.",
    "phase_quiesce()": "The quiesce phase: pauses replication and waits for incoming backups, so nothing is writing when patching starts.",
    "phase_resume()": "The resume phase: resumes only the replication servers this run paused.",
    "phase_snapshot()": "The snapshot phase: saves the version and status before patching, to compare after.",
    "ra_release_file()": "The ZDLRA software zip for racli run preinstall, from the staged record.",
    "ra_gold_image_names()": "The gold image file names, from the staged record.",
    "ra_gold_images_missing()": "Which gold images are not yet where racli alter appliance expects them.",
    "ra_args()": "Fills the software zip and gold image path into a racli command's arguments.",
    "report_ra_plan()": "For the precheck review: the RA version now, the target, and the files the RA phases will use.",
    "conf_value()": "Reads one setting from the patch conf file staging set up.",
    "run_racli_step()": "Runs one racli upgrade step without it ever being cut short, then checks its log for success.",
    "phase_ra_preinstall()": "The ra_preinstall phase: racli run preinstall with the new ZDLRA software.",
    "phase_ra_alter()": "The ra_alter phase: racli alter appliance installs the new grid and database homes.",
    "phase_ra_update()": "The ra_update phase: racli update appliance patches the appliance software.",
    "patch_location()": "Finds the folder where staging unzipped a cell or switch patch (its name changes every release).",
    "cell_patch_location()": "The cell patch folder.",
    "switch_patch_location()": "The switch patch folder.",
    "cell_versions()": "Reads every cell's image version with dcli.",
    "report_cell_plan()": "For the precheck review: each cell's version against the target.",
    "detached_pidfile()": "Where the running long command's process id is kept.",
    "screen_ready()": "Is screen installed? Long commands can only be started inside it.",
    "screen_session_exists()": "Is a screen session with this name still open?",
    "detached_running()": "Is the long command this run started still running?",
    "detached_leave_running()": "When the script stops while a long command runs: leaves the command running and records that.",
    "detached_on_signal()": "Ctrl-C while waiting on a long command: stop waiting, never stop the command.",
    "pending_result()": "Did an earlier attempt leave this command's result? Then it is used instead of running the command again.",
    "collect_result()": "Marks a command's result as used, so the next attempt runs the command again.",
    "run_detached()": "Runs a long command (patchmgr, racli, Oracle's precheck) in a screen session so nothing can cut it short, and waits for it, or picks up an earlier attempt's run or result.",
    "show_new_lines()": "While waiting, shows the long command's new log lines.",
    "find_long_command()": "Finds a running patchmgr, racli upgrade step or Oracle precheck in the process list.",
    "long_command_running()": "Is any long command running on this node now?",
    "phase_needs_approval()": "Which phases change the appliance and so need an approved precheck.",
    "phase_is_guarded()": "Which phases start a long command and so must not start over another.",
    "refuse_if_resumed()": "Stops a patch phase once replication has been resumed.",
    "refuse_if_running()": "Stops a phase from starting a long command while another one runs.",
    "step_done()": "Is this step (cell patch, switch upgrade) recorded as having worked?",
    "step_mark_done()": "Records a step that worked, so it is never run twice.",
    "run_patchmgr()": "Runs one patchmgr command and stops the run if it fails.",
    "patchmgr_attempt()": "Runs patchmgr once (detached) and checks its log; returns the result so the caller can retry or stop.",
    "check_cell_versions()": "Fails unless every cell is on the target version.",
    "cells_on_target()": "Are all cells already on the target? Used to avoid patching twice.",
    "text_has_version()": "Does the text show this version as a whole version?",
    "switches_on_target()": "Are all switches already on the target? Used to avoid upgrading twice.",
    "must_patch()": "Decides whether a patch or upgrade should run: not if already on target, stop if unsure after an earlier attempt.",
    "cell_prereq()": "The cell prereq check, with the recovery steps and one retry if it fails.",
    "phase_cells()": "The cells phase: patches the storage cells with patchmgr and checks their versions.",
    "switch_type()": "roce or ib, from the conf file: decides whether the switch phases run.",
    "report_switch_plan()": "For the precheck review: each switch's version against the target.",
    "switch_version()": "Asks one switch its version.",
    "switch_version_line()": "Picks the line worth showing from a switch's version output.",
    "check_switch_versions()": "Fails unless every switch shows the target version.",
    "phase_switches()": "The switches phase: upgrades the RoCE switches with patchmgr.",
    "admin_switch_args()": "The admin switch commands' arguments, with the group file filled in.",
    "report_admin_switch_plan()": "For the precheck review: what admin_switches will do.",
    "phase_admin_switches()": "The admin_switches phase (a placeholder until enabled).",
    "phase_postcheck()": "The postcheck phase: snapshot again and compare, Oracle's precheck again, and the version table.",
    "version_row()": "Adds one row to the version table, with its result.",
    "image_rows()": "Adds rows for cells or compute nodes from dcli's imageinfo output.",
    "version_summary()": "Builds the version table (versions.txt) and fails on a component this run patched that is off target.",
    "run_paused_replication()": "Did this run pause any replication? Then verify also waits for replication.",
    "verify_note()": "Writes one line of the verify results.",
    "phase_verify()": "The verify phase: waits for new backups (and replication) to arrive after the OEM jobs are resumed.",
    "phase_report()": "The report phase: writes report.txt.",
    "start_background()": "Starts the remaining phases in the background after approval, so the run carries on if you log out.",
    "main()": "The order of everything: options, config, the run, then each phase in turn.",
}


TASKS["jump/zdlra_patch_run.sh"] = {
    "log()": "Every message goes through here: a timestamped line on the screen and in this script's log on the jump server.",
    "info()": "Logs a normal progress message.",
    "warn()": "Logs something that needs a look but does not stop the run.",
    "err()": "Logs an error.",
    "die()": "Stops the script with an error, and says how to pick the run up again and what is still on (blackout, jobs).",
    "usage()": "Prints the help (-h).",
    "parse_args()": "Reads the command-line options into settings.",
    "load_config()": "Reads zdlra_jump.conf, which holds the site's settings.",
    "pick_node()": "Chooses the compute node that runs zdlra_patch.sh for this appliance.",
    "on_node()": "Runs a command on the patch node over ssh.",
    "remote_cmd()": "Builds the zdlra_patch.sh command line for the node, adding --execute for a real run.",
    "blackout()": "Runs oem_blackout.sh for this appliance (start, stop, ...).",
    "status_field()": "Reads one field from zdlra_patch.sh --status output.",
    "run_status()": "Reads the run's status from the node.",
    "xflag()": "Adds -x to the commands it prints when this is a real run, so they can be copied as they are.",
    "jobs_db()": "The appliance's name as the OEM jobs script knows it.",
    "jobs_cmd_fill()": "Fills the appliance and jobs name into an OEM jobs command.",
    "run_jobs_cmd()": "Runs the configured OEM jobs command (suspend or resume) and checks it worked.",
    "run_generated_jobs_script()": "Runs the job script that sr_jobs_new.ksh wrote, and checks every job in its log.",
    "jobs_resume_text()": "The commands to resume the OEM jobs by hand, for messages.",
    "print_undo()": "After a failure: what was changed and how to undo it, if the run is to be abandoned.",
    "no_verify()": "The phase list without verify, which runs on its own at the end.",
    "phases_before()": "The node phases that run before compute.",
    "phases_after()": "The node phases that run after compute.",
    "has_compute()": "Does the phase list include compute?",
    "has_verify()": "Does the phase list include verify?",
    "state_file()": "Where this run's progress is kept on the jump server, so --resume, --watch and --continue can pick it up.",
    "state_get()": "Reads one value from the run's state file.",
    "state_set()": "Writes the run's state file.",
    "state_put()": "Changes one value in the run's state file.",
    "take_run_lock()": "Makes sure only one copy of this script drives a run, so the jobs are never resumed twice.",
    "save_run_settings()": "Saves how the run was started, for picking it up later.",
    "load_run_settings()": "When picking a run up, uses how it was started (its phases and options), not this command's defaults.",
    "run_log_dir()": "The folder for this run's logs on the jump server.",
    "on()": "Runs a command on any compute node over ssh.",
    "on_script()": "Runs a script on a compute node, sent over ssh on stdin.",
    "on_exit()": "Runs when the script ends: removes the run's lock and closes the open ssh connections.",
    "ssh_password_setup()": "With SSH_PASSWORD_CMD set, checks the helper is there and sets up the private folder for the shared ssh connections.",
    "ssh_master()": "Makes sure a logged-in connection to a node is open, getting the password from SSH_PASSWORD_CMD if it has to log in.",
    "ssh_error()": "Says why the last connection could not be opened, from ssh's messages.",
    "ssh_close_all()": "Closes the shared ssh connections and removes their folder.",
    "compute_gather()": "Reads the compute patch details (nodes, target, ISO, folder) from any node that answers, since one may be rebooting.",
    "compute_read_details()": "Reads those details from one node's staged record.",
    "val()": "Reads one value from that output.",
    "compute_parse_details()": "Turns those details into settings, or stops if one is missing.",
    "compute_passes()": "The compute passes in order: the first node upgrades each other node, then the second node upgrades the first.",
    "start_remote_patchmgr()": "Starts patchmgr in a screen session on a node, so nothing on the jump server can cut it short.",
    "wait_remote_patchmgr()": "Waits for a node's patchmgr to finish, showing its log; a dropped ssh (a reboot) only means try again.",
    "check_patchmgr_log()": "Judges a finished patchmgr run from its exit status and log.",
    "check_compute_job()": "Judges a compute patchmgr on a node, and records a bad exit 0 so the next attempt starts it again.",
    "check_compute_version()": "Checks the upgraded node shows the target version, waiting while it comes back up.",
    "job_state()": "Where a patchmgr job stands on a node (finished, started, none); a node that does not answer never reads as not started.",
    "node_version()": "A node's image version now.",
    "compute_pass()": "One compute pass: precheck, upgrade, version check and ready check, picking up wherever it was.",
    "wait_node_ready()": "Waits until a node is back with its database up, before the next pass takes another node down.",
    "step_compute()": "The compute stage, run from the jump server because the patch node itself reboots.",
    "step_preflight()": "Checks before anything changes: ssh, the node's script and config, the phases, the blackout settings and the compute nodes.",
    "check_phase_list()": "Checks the phase list against the node's, so a typo is caught before the blackout starts.",
    "compute_check_nodes()": "Checks every compute node has its own copy of the same patch, before a node is rebooted.",
    "step_precheck_start()": "Starts the precheck on the node in the background and notes the run id.",
    "on_interrupt()": "Ctrl-C: stops watching only; the work on the node goes on, and it says how to pick it up.",
    "node_state()": "Where the run on the node stands: running, finished, failed or unfinished.",
    "watch_until_done()": "Follows the run on the node until the current stage ends.",
    "step_approve()": "Has you review and approve the precheck on the node.",
    "step_blackout_start()": "Starts the OEM blackout, after approval and before any change.",
    "step_jobs_suspend()": "Suspends the OEM backup jobs, after the blackout and before any change.",
    "step_patch()": "Starts node phases in the background on the patch node.",
    "start_stage()": "Starts a stage's phases, recording first that the start is not yet confirmed.",
    "stage_phases()": "The node phases that belong to a stage.",
    "step_pickup_unstarted()": "When picking up: finds out whether a stage whose start was not confirmed did start.",
    "step_jobs_resume()": "Resumes the OEM backup jobs at the end (unless --keep-blackout).",
    "report_resume_problem()": "Repeats, last of all, any problem resuming the jobs, so it is not missed.",
    "step_blackout_stop()": "Ends the blackout at the end (unless --keep-blackout).",
    "main()": "The order of the whole run: preflight, precheck and approval, blackout and jobs, node phases, compute, more node phases, jobs and blackout back, verify, report.",
    "step_show_report()": "Shows the run's report from the node.",
    "refuse_if_abandoned()": "Refuses to carry on a run that was undone by hand.",
    "patch_failed()": "When the node's run failed: where to look, and how to carry on or undo.",
    "step_continue()": "--continue: starts again the phases of a failed stage that are not finished.",
}
TASKS["jump/oem_blackout.sh"] = {
    "log()": "Every message goes through here, timestamped, on stderr.",
    "info()": "Logs a normal progress message.",
    "warn()": "Logs something that needs a look.",
    "err()": "Logs an error.",
    "die()": "Stops the script with an error.",
    "usage()": "Prints the help (-h).",
    "parse_args()": "Reads the action and options.",
    "load_config()": "Reads zdlra_jump.conf for the targets, reason and duration.",
    "ensure_login()": "Makes sure emcli has a session, logging in if a user is configured.",
    "state_file()": "The file that records this appliance's current blackout.",
    "current_blackout()": "The recorded blackout's name; stops if there is none.",
    "blackout_over()": "Has the blackout ended? Only a clear answer from EM counts.",
    "retire_record()": "Renames the record once the blackout has ended, keeping it as history.",
    "do_targets()": "targets: lists the EM targets matching the appliance, to fill in the config.",
    "do_start()": "start: checks the settings and creates the blackout, refusing a second one.",
    "do_status()": "status: shows the recorded blackout's details.",
    "do_stop()": "stop: ends the recorded blackout.",
    "do_login()": "login: only makes sure emcli has a session (for the OEM jobs).",
    "main()": "Reads the options and config, then runs the action.",
}


TASKS["staging/zdlra_stage.sh"] = {
    "default_component_cmds()": "Fills in the commands that find each component value on the appliance (nodes, cells, switches, switch type, database), unless the config set them.",
    "log()": "Every message goes through here: timestamped, on the screen and in the staging log.",
    "info()": "Logs a normal progress message.",
    "warn()": "Logs something that needs a look.",
    "err()": "Logs an error.",
    "die()": "Stops the script with an error.",
    "usage()": "Prints the help (-h).",
    "safe_path()": "Checks a path is safe to put in an ssh command.",
    "safe_host()": "Checks a host name is safe to put in an ssh command.",
    "safe_name()": "Checks a file name or pattern is safe to put in an ssh command.",
    "safe_value()": "Checks a component value is safe to write into the conf file.",
    "on_node()": "Runs a read-only command on a node over ssh (also in a dry run).",
    "on_node_stdin()": "Runs a script on a node, sent over ssh on stdin.",
    "change_on_node()": "Runs a command that changes a node; in a dry run it is only logged.",
    "remote_sha()": "The archive's SHA-256 on a node, to tell whether it needs copying again.",
    "staged_sha()": "The SHA-256 in a node's staged record, to tell whether the node is already staged with this archive.",
    "conf_value()": "Reads one KEY= value from the conf file text.",
    "parse_args()": "Reads the command-line options.",
    "load_config()": "Reads zdlra_stage.conf, if there is one.",
    "validate()": "Checks every setting and name before anything runs, since they end up in remote commands.",
    "init_log()": "Opens this run's log file.",
    "zip_list()": "Lists the archive's files (zip or tar).",
    "zip_cat()": "Prints one file from inside the archive.",
    "verify_local()": "Checks the archive on the jump server before it goes anywhere: SHA-256, layout, one conf file, every patch file it names present.",
    "step_nodes()": "Finds the appliance's compute nodes in the inventory; stops if the appliance is not listed.",
    "wait_for_group_files()": "Makes sure the node, cell and switch group files exist on the first node, pausing for you to create one if it is missing.",
    "step_components()": "Works out the appliance's component values (nodes, cells, switches, database) for the conf file, and checks them.",
    "step_no_active_run()": "Refuses to stage on a node where patching is going on, since staging replaces the patch folder.",
    "set_aside_old()": "Keeps or replaces an older archive or folder on a node, as OLD_VERSION_ACTION says.",
    "copy_to_node()": "Copies the archive to one node and checks its SHA-256 there before giving it its real name.",
    "free_kb_on()": "Free space on a node for a path.",
    "step_distribute()": "Copies the archive to each node that needs it.",
    "step_check()": "Decides which nodes still need staging, and checks they have enough free space.",
    "step_extract()": "Unzips the archive on each node.",
    "fail()#1": "Inside the configure script: stops it with an error.",
    "fail()#2": "Inside the move script: stops it with an error.",
    "fail()#3": "Inside the unzip script: stops it with an error.",
    "step_configure()": "Writes the appliance's component values into the conf file on each node.",
    "unzip_files()": "Which files of a setting get unpacked.",
    "step_unzip()": "Unpacks the patch files that must be unpacked (db_server_patch, cell and switch patches).",
    "run_move()": "Runs the move script on a node.",
    "moved_by_precheck()": "Finds files the precheck already moved, so staging again does not count them as missing.",
    "step_move()": "Moves the files that must live elsewhere (the RA software and gold images) to their destination.",
    "step_identify_ra()": "Tells the ZDLRA software zip from the gold images, by what is inside them.",
    "step_record()": "Writes the staged record on each node, last of all, so only a complete staging is ever recorded.",
    "stage_appliance()": "Stages one appliance: every step in order.",
    "main()": "Checks the archive once, then stages each appliance in turn.",
}
TASKS["ansible/roles/zdlra_patch/files/zdlra_detached.sh"] = {
    "alive()": "Is this process still running?",
    "pid_of()": "Reads a process id from a file.",
    "screen_file()": "The file that holds the command's screen session name.",
    "screen_session_exists()": "Is a screen session with this name still open?",
    "cmd_screen_ok()": "screen-ok: checks screen is installed (setup.yml asks this).",
    "cmd_state()": "Where a command stands: finished with a result, running, or none.",
    "cmd_start()": "start: starts the command in its own screen session, unless it is running or has a result already.",
    "cmd_settle()": "settle: waits for the finished command's screen session to close.",
    "cmd_poll()": "poll: reports whether the command is still running, and its exit status once it ends.",
    "cmd_collect()": "collect: marks a result as used, so the next start runs the command again.",
    "cmd_running()": "running: finds any patchmgr, racli step or Oracle precheck running on the node.",
}
TASKS["ansible/tests/standins/make_fake_appliance.sh"] = {
    "mk_patch()": "Builds one fake patch zip with a stand-in patchmgr inside.",
}


def attach(files, only_known=False):
    """Set "purpose" on file records, plays and tasks, and the role's purpose on files and
    tasks of or into a role. Returns warnings. only_known: no warning for files this build
    does not have (the Bash page has only the shell files)."""
    warn = []
    for path, rec in files.items():
        r = role_of(path)
        if r in ROLES:
            rec["role"], rec["role_purpose"] = r, ROLES[r]
        for t in rec.get("tasks", []):
            rs = sorted(set(role_of(x) for x in t.get("leads_to") or []) & set(ROLES) - {r})
            if rs:
                t["role"], t["role_purpose"] = rs[0], ROLES[rs[0]]
    for r in ROLES:
        if not any(role_of(p) == r for p in files) and not only_known:
            warn.append("no role %s" % r)
    for path, text in FILES.items():
        if path in files:
            files[path]["purpose"] = text
        elif not only_known:
            warn.append("no file %s" % path)
    for path, table in PLAYS.items():
        rec = files.get(path)
        if not rec and only_known:
            continue
        names = [p["name"] for p in rec.get("plays", [])] if rec else []
        for name, text in table.items():
            if name not in names:
                warn.append("%s: no play %r" % (path, name))
            for p in (rec or {}).get("plays", []):
                if p["name"] == name:
                    p["purpose"] = text
    for path, table in TASKS.items():
        rec = files.get(path)
        if not rec:
            if not only_known:
                warn.append("no file %s" % path)
            continue
        seen = {}
        for t in rec["tasks"]:
            n = t["name"]
            seen[n] = seen.get(n, 0) + 1
            key = "%s#%d" % (n, seen[n])
            if key in table:
                t["purpose"] = table[key]
            elif n in table:
                t["purpose"] = table[n]
        names = set(t["name"] for t in rec["tasks"])
        for key in table:
            if key.split("#")[0] not in names:
                warn.append("%s: no task %r" % (path, key))
    return warn


def report(warnings):
    for w in warnings:
        print("task_notes.py: " + w)
