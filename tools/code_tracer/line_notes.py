"""Hand-written explanations for single lines: what the line works out, in plain English.

The tracers show these at the top of the right-hand panel as "What this line does", and mark the line
number of each explained line in the code with a dot. Both builds (standalone and trainer) and both
tracers (Ansible and Bash) use this one file.

How to add one
--------------
Under the file's path, add  "a piece of the line": "the explanation".  The piece is matched against the
line's text (any part of it, spaces included), so copy enough of the line to pick out the one you mean.
If the same text is on several lines of that file, every one of them gets the explanation.

COMMON holds explanations for lines that are the same in many files (`when: not zdlra_dry_run`). They
are matched against the whole line (spaces at the ends ignored), in every file. A file's own entry for
a line wins over COMMON.

Text in `backquotes` shows as code. Rebuild both tracers after a change:

    python3 tools/code_tracer/build.py
    python3 tools/code_tracer/build_bash.py

The build warns about any entry whose piece is no longer on any line of its file (the code changed):
reword or delete that entry.

Only explain lines where it helps: Jinja filters and defaults, conditions, loops, tricky shell. A line
whose meaning is plain from its words, or that the concept cards already cover, needs nothing here.
"""

COMMON = {
    "when: not zdlra_dry_run":
        "Runs this only on a real run. `zdlra_dry_run` is true unless you added `-e zdlra_execute=true` "
        "(or you ran with `--check`), so on a dry run this step is skipped.",
    "changed_when: false":
        "Tells Ansible this step never changes anything (it only reads), so it always reports `ok`, never `changed`.",
    "failed_when: false":
        "Never fail here, whatever the command returns or even if the file is missing. A later step looks "
        "at the registered result and decides what it means.",
    "run_once: true":
        "Even with several hosts in the play, do this only once (on the first host), not once per host.",
    "delegate_to: localhost":
        "Run this step on the controller (the machine running ansible-playbook), not on the appliance node.",
    "delegate_to: \"{{ item }}\"":
        "Run this step on the host named by the current loop item, one compute node at a time, instead of on the patch node.",
    "loop: \"{{ zdlra_nodes }}\"":
        "Repeat this step for every compute node of the appliance (`zdlra_nodes` is the list of hosts in the appliance's inventory group).",
    "quiet: true":
        "Don't print a line for each condition that passes; only the failure message shows if one fails.",
    "tags: [always]":
        "Runs whatever `--tags` you choose, so it is never left out of a partial run.",
    "check_mode: false":
        "Runs for real even with `--check`. This repo makes its own dry run (`zdlra_dry_run`) instead of relying on Ansible's check mode.",
    "gather_facts: false":
        "Skips Ansible's fact gathering (a slow login to read the host's OS details), which this play does not need.",
}

NOTES = {
    # ------------------------------------------------------------------ playbooks
    "ansible/zdlra_patch.yml": {
        "hosts: \"{{ zdlra_patch_host | default((zdlra | default('no_appliance_given')) ~ '[0]') }}\"":
            "Picks the one node the play runs on. If you gave `-e zdlra_patch_host=<node>`, it uses that node. "
            "If not, it takes the appliance you named with `-e zdlra=<group>` and adds `[0]` to it, "
            "so `zdlra09` becomes `zdlra09[0]`: Ansible reads that as the first host of the group zdlra09. "
            "If you gave neither, the pattern is `no_appliance_given[0]`, which matches no host, so nothing runs "
            "(the check_appliance.yml play before this one has already stopped with a clear message).",
        "oem_dry_run: \"{{ zdlra_dry_run }}\"":
            "The OEM role has its own dry-run switch; this makes it follow the patch run's, so OEM changes only happen on a real run.",
        "zdlra_rerun: []":
            "An empty list by default. Pass `-e '{\"zdlra_rerun\": [\"cells\"]}'` to run phases again that the run already finished.",
        "zdlra_skip_done: \"{{ lookup('ansible.builtin.vars', 'zdlra_done', default=[]) | difference(zdlra_rerun) }}\"":
            "The phases to skip because this run already finished them. It reads `zdlra_done` (set by setup from the run folder's "
            "phases_done file) through `lookup('vars', ...)`, so it gives `[]` instead of an error before setup has run. "
            "`difference(zdlra_rerun)` then takes out any phase you asked to run again.",
        "- zdlra_cstate.oem_finished_at | default(none) is not none":
            "True when the controller's record says this run already ended its blackout and resumed the OEM jobs. "
            "`default(none)` turns a missing key into none, so an older record without the key reads as not finished.",
        "- (['quiesce', 'ra_update', 'cells'] | difference(zdlra_done)) | length > 0":
            "True when at least one of quiesce, ra_update or cells is not yet done: `difference` leaves the ones missing from "
            "`zdlra_done`, and `length > 0` asks if any are left. With the two lines above, it refuses to patch without a blackout.",
        "{{ (['quiesce', 'snapshot', 'ra_preinstall', 'ra_alter', 'ra_update', 'cells']":
            "Builds the list of phases the blackout must cover (this line and the next three). It starts from every phase that runs "
            "under the blackout, in order, and adds compute only when `zdlra_compute_enabled` is true.",
        "+ (['compute'] if zdlra_compute_enabled | bool else [])":
            "Adds `compute` to the list only when compute nodes are being upgraded; otherwise adds an empty list (nothing). "
            "`| bool` turns a string like \"false\" from the command line into a real true/false.",
        "| difference(zdlra_skip_done) | difference(zdlra_skipped | difference(zdlra_rerun)) }}":
            "Takes out the phases already done, then the phases this run already skipped (unless you asked to rerun them). "
            "What is left is the work still to do; if that is empty, no blackout is needed.",
        "{{ zdlra_cstate.oem_finished_at | default(none) is none":
            "True when the run has a blackout or suspended jobs still in place (this line and the next two): OEM was not finished yet, "
            "and either a blackout name is recorded (`length > 0`) or the jobs are recorded as suspended.",
        "OEM jobs are left as they are{{ '; the blackout and jobs the run left behind are undone at the end'":
            "An inline if: the extra text is added to the message only when `zdlra_oem_left_active` is true; otherwise it adds `''` (nothing).",
        "- zdlra_oem_window_todo | length == 0":
            "Only when there is no phase left for a blackout to cover.",
        "- \"'oem' not in ansible_run_tags\"":
            "And only when you didn't ask for OEM yourself with `--tags oem` (`ansible_run_tags` holds the tags given on the command line, or `all`).",
        "when: \"'precheck' not in zdlra_skip_done\"":
            "Skips the precheck when this run already finished it (and you didn't list it in `zdlra_rerun`). Every phase below has the same test with its own name.",
        "when: zdlra_oem_window_todo | default(['?']) | length > 0 or 'oem' in ansible_run_tags":
            "Starts the blackout when there is work left for it to cover, or when you asked for OEM with `--tags oem`. "
            "`default(['?'])` gives a one-item list if the variable was never set (e.g. `--tags` skipped the task that sets it), "
            "so the blackout is started rather than silently left out.",
        "that: oem_jobs_db | default('') | length > 0":
            "Passes only when `oem_jobs_db` is set and not empty; `default('')` makes a missing variable count as empty instead of an error.",
        "oem_blackout_reuse: \"{{ zdlra_cstate.blackout | default('') }}\"":
            "The blackout this run already started, from the controller's record, so a resumed run reuses it instead of starting a second one. Empty if none.",
        "when: not (zdlra_cstate.jobs_suspended | default(false))":
            "Suspends the OEM jobs only if the record doesn't say they are already suspended (a missing record counts as not suspended).",
        "when: \"'compute' not in zdlra_skip_done and zdlra_compute_enabled | bool\"":
            "Runs the compute phase only when it isn't already done and compute upgrades are turned on (`zdlra_compute_enabled`).",
        "- not (zdlra_keep_blackout | bool)":
            "Only when you didn't ask to keep the blackout (`-e zdlra_keep_blackout=true` leaves it and the suspended jobs in place).",
        "zdlra_oem_window_todo | default(['?']) | length > 0 or 'oem' in ansible_run_tags":
            "Undo the OEM changes when this run had work under a blackout, or you asked for `--tags oem`...",
        "or zdlra_oem_left_active | default(true) | bool":
            "...or an earlier attempt of this run left a blackout or suspended jobs behind. `default(true)` means: if unsure, clean up.",
        "oem_finished_at: \"{{ now(fmt='%Y-%m-%d %H:%M:%S') }}\"":
            "Records the controller's current time, e.g. `2026-12-01 18:30:00`, as the moment the blackout ended.",
        "when: zdlra_keep_blackout | bool":
            "Shows this message only when you asked to keep the blackout.",
        "when: \"'verify' not in zdlra_skip_done and not (zdlra_keep_blackout | bool)\"":
            "Runs verify when it isn't already done and the blackout was ended (verify needs the OEM jobs running again).",
        "rescue:":
            "If any task in the block above fails, Ansible runs the tasks under `rescue:` instead of stopping straight away. Here that records the failure.",
    },
    "ansible/zdlra_status.yml": {
        "hosts: \"{{ zdlra_patch_host | default((zdlra | default('no_appliance_given')) ~ '[0]') }}\"":
            "Picks the node to read the status from: `zdlra_patch_host` if you gave it, otherwise the first host of the appliance "
            "group (`zdlra` plus `[0]`, e.g. `zdlra09[0]`). With neither given the pattern matches no host.",
        "when: false":
            "The role is listed only so its defaults (like `zdlra_work_dir`) are loaded; `when: false` stops its tasks from running.",
        "work=$1 id=$2 show=$3":
            "Names the three arguments passed after the script (the `- status` line is `$0`): the work folder, the run id, and status or report.",
        "if [ -n \"$id\" ]; then dir=\"$work/$id\"; else dir=\"$(ls -1d \"$work\"/*/ 2>/dev/null | sort | tail -1)\"; dir=\"${dir%/}\"; fi":
            "If a run id was given, uses that run's folder. If not, lists the run folders, sorts them (the names are dates, so this is oldest to newest) "
            "and takes the last, the newest run. `${dir%/}` cuts the trailing slash.",
        "[ -n \"$dir\" ] && [ -d \"$dir\" ] || { echo \"No such run in $work: ${id:-none yet}\"; exit 1; }":
            "Stops with a message if no folder was found or it isn't a folder. `${id:-none yet}` prints the id, or \"none yet\" when it is empty.",
        "if [ \"$show\" = report ]; then cat \"$dir/report.txt\" 2>/dev/null || echo \"No report yet.\"; exit 0; fi":
            "With `-e show=report`, prints the run's report and stops; if the report doesn't exist yet it says so.",
        "[ -s \"$dir/phases_done\" ] && echo \"Done:    $(paste -sd' ' \"$dir/phases_done\")\"":
            "If phases_done exists and is not empty (`-s`), prints its lines joined on one line with spaces (`paste -sd' '`).",
        "p=$(tr -dc 0-9 < \"$dir/detached.pid\" 2>/dev/null)":
            "Reads the pid of the long-running command, keeping only the digits (`tr -dc 0-9` deletes everything else, like a newline).",
        "if [ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null; then echo \"Running: pid $p\"; fi":
            "`kill -0` sends no signal; it only checks that the process still exists. So this prints Running only while the command is still going.",
        "tail -n 15 \"$log\" 2>/dev/null | sed 's/^/  /'":
            "Prints the last 15 lines of the log, each indented by two spaces (`sed 's/^/  /'` puts two spaces at the start of each line).",
        "- \"{{ zdlra_run_id | default('') }}\"":
            "The run id you gave with `-e zdlra_run_id=...`, or an empty string, which the script reads as \"the newest run\".",
        "msg: \"{{ zdlra_status_out.stdout_lines }}\"":
            "Prints the script's output one line per list item, which reads better than one long string with \\n in it.",
    },
    "ansible/check_appliance.yml": {
        "- zdlra is match('^[A-Za-z0-9][A-Za-z0-9.-]*$')":
            "The name must start with a letter or digit and hold only letters, digits, dots and dashes. "
            "This keeps odd characters (spaces, brackets, `*`) out of the host pattern built from it.",
        "- zdlra in groups":
            "The appliance must be a group in the inventory (`groups` holds every group name and its hosts).",
        "- groups[zdlra] | length > 0":
            "...and that group must have at least one host.",
        "{{ ('Appliance ' ~ zdlra ~ ' is not a group with hosts in the inventory (' ~ ansible_inventory_sources | join(', ')":
            "Builds the error message (this line and the next three). `~` joins strings. If you named an appliance, the message says it isn't "
            "in the inventory files used and lists the groups that are; if you named none, it tells you to add `-e zdlra=...`.",
        "~ '). Its groups: ' ~ (groups | dict2items | rejectattr('key', 'in', ['all', 'ungrouped'])":
            "Lists the inventory's groups: `dict2items` turns the groups into key/value items, `rejectattr` drops the built-in groups `all` and `ungrouped`...",
        "| map(attribute='key') | join(', '))) if zdlra is defined":
            "...`map(attribute='key')` keeps only the group names, `join` puts commas between them. This whole message is used only `if zdlra is defined`.",
        "that: zdlra_patch_host in groups[zdlra]":
            "The node you chose with `zdlra_patch_host` must be one of the appliance's hosts.",
        "when: zdlra_patch_host is defined":
            "This check runs only if you gave `-e zdlra_patch_host=...`.",
    },
    "ansible/oem.yml": {
        "oem_dry_run: \"{{ ansible_check_mode or not (zdlra_execute | bool) }}\"":
            "A dry run unless you add `-e zdlra_execute=true`; `--check` also forces a dry run.",
        "- zdlra is defined and zdlra in groups":
            "You must name the appliance, and it must be an inventory group.",
        "- oem_action | default('') in ['targets', 'check', 'start', 'status', 'stop', 'suspend_jobs', 'resume_jobs', 'finish']":
            "`oem_action` must be one of these words; a missing one counts as `''`, which isn't in the list, so the check fails with the usage message.",
        "oem_blackout_targets: \"{{ hostvars[groups[zdlra][0]].oem_blackout_targets | default(oem_blackout_targets | default('')) }}\"":
            "This play runs on localhost, so it reads the appliance's setting from its first host: `groups[zdlra][0]` is that host, "
            "`hostvars[...]` its variables. If the host has no such setting, it falls back to a value set elsewhere, else an empty string.",
        "oem_jobs_db: \"{{ hostvars[groups[zdlra][0]].oem_jobs_db | default(oem_jobs_db | default('')) }}\"":
            "Same as the line above, for the jobs db name: the appliance's first host's value, else any other value, else empty.",
        "when: oem_action in ['targets', 'check', 'start', 'status', 'stop']":
            "Runs the blackout tasks for any of these actions.",
        "when: oem_action in ['resume_jobs', 'finish']":
            "Resumes the jobs for `resume_jobs`, and also as the first half of `finish`.",
        "when: oem_action == 'finish'":
            "The second half of `finish`: ends the blackout after the jobs are resumed.",
    },
    "ansible/inventory/group_vars/all/main.yml": {
        "zdlra_ra_sql_connect: \"{{ vault_zdlra_ra_sql_connect | default('') }}\"":
            "Takes the connect string from the vault file (`vault_` variables are kept encrypted). If there is no vault value, it is empty.",
        "oem_em_password: \"{{ vault_oem_em_password | default('') }}\"":
            "Takes the OEM password from the vault file; empty if the vault doesn't set it.",
    },
    # ------------------------------------------------------------------ role defaults
    "ansible/roles/zdlra_patch/defaults/main.yml": {
        "zdlra_precheck_args: [\"-srnumber={sr_number}\"]":
            "`{sr_number}` is a placeholder, not Jinja: the `zdlra_fill` filter replaces it with the SR number from the staged record just before the command runs.",
        "zdlra_precheck_fail_pattern: '\\[FAIL\\]'":
            "A regular expression for the text `[FAIL]`. The backslashes are needed because `[` and `]` mean something special in a regex.",
        "zdlra_ra_preinstall_args: [run, preinstall, \"--zdlra_release_file={ra_release}\"]":
            "The racli arguments, as a list. `{ra_release}` is a placeholder filled in from the staged record when the step runs.",
        "zdlra_ra_preinstall_fail_re: '(CHECK|HOST):.*FAIL'":
            "A regex: a line with `CHECK:` or `HOST:` followed later on the same line by `FAIL` counts as a failure.",
        "zdlra_admin_switch_precheck_args: [--roceswitches, \"{group}\", --upgrade, --roceswitch-precheck]":
            "`{group}` is a placeholder for the admin switch group file, filled in when the step runs.",
        "zdlra_replication_pause_sql: \"begin dbms_ra.pause_replication_server(replication_server_name => '{server}'); end;\"":
            "A PL/SQL call that pauses one replication server; `{server}` is replaced with each server's name in turn.",
        "and (lower(s.program) like '%rman%' or lower(s.module) like '%rman%');":
            "Counts only sessions whose program or module name contains rman (any case), i.e. backups and restores in progress.",
        "zdlra_node_ready_cmd: \"ps -eo args= | grep -q '[o]ra_pmon_'\"":
            "Succeeds when a database is running: every instance has an `ora_pmon_<SID>` process. The `[o]` trick stops grep from matching its own command line.",
        "zdlra_state_dir: \"{{ lookup('env', 'HOME') }}/zdlra_ansible_state\"":
            "A folder in your home directory on the controller. `lookup` always runs on the controller, so `HOME` is yours there, not the node's.",
        "zdlra_log_dir: \"{{ lookup('env', 'HOME') }}/zdlra_ansible_logs\"":
            "The controller's log folder, in your home directory on the controller (`lookup('env', ...)` reads the controller's environment).",
    },
    "ansible/roles/oem/defaults/main.yml": {
        "oem_jobs_suspend_cmd: [./sr_jobs_new.ksh, -z, \"{jobs_db}\", -a, s]":
            "The suspend command as a list of words. `{jobs_db}` is replaced with the appliance's `oem_jobs_db`; `-a s` means suspend.",
        "oem_jobs_resume_cmd: [./sr_jobs_new.ksh, -z, \"{jobs_db}\", -a, r]":
            "The same script with `-a r`: resume.",
        "oem_jobs_fail_re: 'zdlra db values must be|ksh -z <zdlra db>'":
            "A regex with two alternatives (`|` means or): either text in the script's output means it rejected the db name.",
        "oem_jobs_generated: \"{jobs_db}_{action}_job_*.ksh\"":
            "The file names the script writes, e.g. `zdlra09_s_job_1.ksh`; `*` matches any text.",
        "oem_state_dir: \"{{ lookup('env', 'HOME') }}/zdlra_ansible_state\"":
            "A folder in your home directory on the controller (`lookup` runs on the controller).",
    },
    # ------------------------------------------------------------------ zdlra_patch tasks
    "ansible/roles/zdlra_patch/tasks/setup.yml": {
        "- zdlra is match('^[A-Za-z0-9][A-Za-z0-9.-]*$')":
            "The appliance name must start with a letter or digit and hold only letters, digits, dots and dashes.",
        "zdlra_dry_run: \"{{ ansible_check_mode or not (zdlra_execute | bool) }}\"":
            "Decides dry run or real run for the whole run: it is a dry run if you used `--check`, or if `zdlra_execute` is not true. "
            "Only `-e zdlra_execute=true` makes a real run.",
        "zdlra_nodes: \"{{ groups[zdlra] }}\"":
            "The list of every host in the appliance's inventory group: its compute nodes.",
        "zdlra_precheck_name: \"{{ zdlra_precheck_script | basename }}\"":
            "Just the file name of the precheck script, without its folder: `/radump/patches/bin/precheck` gives `precheck`.",
        "ansible.builtin.raw: \"{{ zdlra_node_python }} -c 'import sys; print(\\\"%d.%d\\\" % sys.version_info[:2])'\"":
            "Asks the node's Python for its version as `major.minor`, e.g. `3.6`. It uses `raw` (plain ssh) because the normal modules need a Python that works.",
        "_py: \"{{ zdlra_node_py.stdout | default('') | trim }}\"":
            "The version printed by the step above, with spaces and the newline trimmed; empty if the step printed nothing.",
        "_py is not match('^[0-9]+\\.[0-9]+$')":
            "Passes if the output doesn't look like a version at all (so an odd answer doesn't block the run)...",
        "or _py is version('3.7', '>=')":
            "...or the node's Python is 3.7 or later...",
        "or ansible_version.full is version('2.17', '<')":
            "...or this ansible-core is older than 2.17, which still works with older Python on the nodes.",
        "failed_when: zdlra_id.stdout != zdlra_required_user":
            "Fails when `id -un` (the user Ansible logged in as, after become) is not the required user, root by default.",
        "failed_when: not (zdlra_racli_stat.stat.executable | default(false))":
            "Fails when racli is missing or not executable. A missing file has no `executable` key, so `default(false)` makes that a failure too.",
        "dest: \"{{ zdlra_helper_dir }}/{{ item.1 }}\"":
            "`item` is a pair (node, script); `item.1` is the script's name, so each copy lands in the helper folder under its own name.",
        "delegate_to: \"{{ item.0 }}\"":
            "`item.0` is the node of the pair, so each copy is made on that node.",
        "loop: \"{{ zdlra_nodes | product(['zdlra_detached.sh', 'zdlra_sql.sh']) | list }}\"":
            "`product` makes every (node, script) pair: two nodes and two scripts give four pairs, so both scripts are copied to every node.",
        "label: \"{{ item.0 }}:{{ item.1 }}\"":
            "What Ansible prints for each loop item: `node:script` instead of the whole pair.",
        "when: zdlra_run_id | length > 0":
            "Only when you gave `-e zdlra_run_id=...` (a non-empty id): continue that run.",
        "failed_when: not zdlra_run_stat.stat.exists":
            "Stops if no folder exists for the run id you gave.",
        "when: zdlra_run_id | length == 0":
            "Only when no run id was given: start a new run.",
        "line: \"{{ now(fmt='%Y-%m-%d %H:%M:%S') }} [INFO ] ansible run={{ zdlra_run }} dry_run={{ zdlra_dry_run | int }} tags={{ ansible_run_tags | join(',') }}\"":
            "Writes a log line with the time, the run id, `dry_run=1` or `0` (`| int` turns true/false into 1/0) and the tags you ran with, joined by commas.",
        "when: zdlra_compute_enabled | bool and ('all' in ansible_run_tags or 'compute' in ansible_run_tags)":
            "Only when compute upgrades are on and this run will reach the compute phase: no `--tags` given (`all`) or `--tags compute`.",
        "modification_time: preserve":
            "Touching the file creates it if needed but keeps its time if it already exists, so a rerun doesn't count as a change.",
        "- \"Appliance {{ zdlra }}, patch node {{ inventory_hostname }}, run {{ zdlra_run }} ({{ 'new' if zdlra_run_new else 'continued' }})\"":
            "Prints the appliance, the node the play runs on (`inventory_hostname`), the run id, and `new` or `continued`.",
        "- \"{{ 'DRY RUN: commands that change something are only shown. Add -e zdlra_execute=true for a real run.' if zdlra_dry_run else 'REAL RUN.' }}\"":
            "Prints the dry-run warning on a dry run, or `REAL RUN.` on a real one.",
    },
    "ansible/roles/zdlra_patch/tasks/run_phase.yml": {
        "{{ (zdlra_phase == 'admin_switches' and (not (zdlra_admin_switch_enabled | bool) or zdlra_switch_type == 'ib'))":
            "Works out whether this phase would do nothing (this line and the next): admin_switches does nothing when it is turned off "
            "or the appliance has InfiniBand switches (`ib`)...",
        "or (zdlra_phase == 'switches' and zdlra_switch_type == 'ib') }}":
            "...and switches does nothing on InfiniBand. Then the checks below are left out for it.",
        "when: not zdlra_phase_skips":
            "Runs the checks only for a phase that will do something.",
        "when: zdlra_phase in ['quiesce', 'ra_preinstall', 'ra_alter', 'ra_update', 'cells', 'switches', 'admin_switches']":
            "Only the phases that change the appliance need an approved precheck.",
        "- zdlra_resumed | length > 0":
            "True when the run's resumed_at file has a time in it, i.e. resume (replication back on) has already run.",
        "ansible.builtin.include_tasks: \"phase_{{ zdlra_phase }}.yml\"":
            "Runs the file for this phase: with `zdlra_phase` = `cells` this includes `phase_cells.yml`.",
        "zdlra_mark: \"{{ 'skipped' if zdlra_phase_skipped else 'done' }}\"":
            "Records the phase as `skipped` if the phase file set `zdlra_phase_skipped` (it had nothing to do), otherwise `done`.",
    },
    "ansible/roles/zdlra_patch/tasks/read_state.yml": {
        "zdlra_staged: \"{{ (zdlra_staged_raw.content | default('') | b64decode) | zdlra_kv }}\"":
            "`slurp` returns the file base64-encoded, so `b64decode` turns it back into text; `zdlra_kv` (this repo's filter) "
            "turns its `KEY=VALUE` lines into a dictionary. A missing file gives `''` and so an empty dictionary.",
        "zdlra_staged_text: \"{{ zdlra_staged_raw.content | default('') | b64decode }}\"":
            "The same staged record kept as plain text, to show in messages.",
        "when: zdlra_staged.patch_conf | default('') | length > 0":
            "Only when the staged record names a conf file (`patch_conf=` is there and not empty).",
        "zdlra_conf: \"{{ (zdlra_conf_raw.content | default('') | b64decode) | zdlra_kv }}\"":
            "Decodes the conf file and turns its `KEY=VALUE` lines into a dictionary; empty if the file wasn't read.",
        "loop: [phases_done, phases_skipped, steps_done, resumed_at]":
            "Reads these four files of the run folder, one per loop pass; `failed_when: false` lets a missing one through.",
        "_rec: \"{{ dict(zdlra_records.results | map(attribute='item') | zip(zdlra_records.results | map(attribute='content', default='') | map('b64decode'))) }}\"":
            "Builds a dictionary from file name to file text: `map(attribute='item')` gives the four names, the second `map` gives each file's content "
            "(`''` for a missing file) decoded from base64, `zip` pairs them up and `dict` makes the pairs a dictionary.",
        "zdlra_done: \"{{ _rec.phases_done | zdlra_lines }}\"":
            "The finished phases, one per line of phases_done; `zdlra_lines` makes a list of the non-empty, trimmed lines.",
        "zdlra_resumed: \"{{ _rec.resumed_at | trim }}\"":
            "The time resume ran, or empty if it hasn't.",
        "zdlra_switch_type: \"{{ zdlra_conf.SWITCH_TYPE | default('') | lower }}\"":
            "The switch type from the conf file in lower case (`roce` or `ib`), or empty if the conf file doesn't say.",
    },
    "ansible/roles/zdlra_patch/tasks/mark_phase.yml": {
        "when: zdlra_mark == 'done' and not zdlra_dry_run":
            "Writes the record only for a finished phase on a real run.",
        "state: absent":
            "Removes the line from the file if it is there (does nothing if it isn't).",
        "when: zdlra_phase is match('ra_')":
            "Only for the racli phases (names starting `ra_`): `match` tests the start of the string.",
        "when: zdlra_mark == 'undone' and zdlra_phase in zdlra_done":
            "When a phase must run again, takes it off phases_done (only if it is listed there).",
        "{{ (zdlra_done | union([zdlra_phase])) if (zdlra_mark == 'done' and not zdlra_dry_run)":
            "Keeps the in-memory list in step with the file (this line and the next two): adds the phase (`union` adds it once, no duplicates) when it was "
            "marked done on a real run...",
        "else (zdlra_done | difference([zdlra_phase])) if zdlra_mark == 'undone'":
            "...removes it when it was marked undone...",
        "else zdlra_done }}":
            "...and otherwise leaves the list as it was.",
    },
    "ansible/roles/zdlra_patch/tasks/controller_state.yml": {
        "zdlra_cstate: \"{{ (zdlra_cstate_raw.content | b64decode | from_json) if zdlra_cstate_raw.content is defined else {} }}\"":
            "If the controller's JSON record was read, decodes it (base64, then JSON) into a dictionary; if there was no file, starts from an empty one `{}`.",
        "when: zdlra_cstate_set is defined":
            "Saves only when the caller passed changes in `zdlra_cstate_set`; otherwise this file only reads the record.",
        "zdlra_cstate: \"{{ zdlra_cstate | combine(zdlra_cstate_set) }}\"":
            "Merges the changes into the record: keys in `zdlra_cstate_set` replace the same keys, the rest stay as they were.",
        "content: \"{{ zdlra_cstate | to_nice_json }}\\n\"":
            "Writes the record as indented, readable JSON with a newline at the end.",
    },
}


NOTES.update({
    "ansible/roles/zdlra_patch/tasks/approve.yml": {
        "Failures:     {{ zdlra_pc_fail.names | length }} (all waived, or the precheck would have stopped)":
            "Shows how many precheck failures there were (`| length` counts the list). Any failure here was waived, otherwise the precheck would already have stopped.",
        "{% for n in zdlra_pc_fail.names %}  [FAIL] {{ n }}":
            "A Jinja loop inside the prompt text: prints one `[FAIL] name` line per failure, up to the `{% endfor %}` on the next line.",
        "{% for n in zdlra_pc_warn.names %}  [WARN] {{ n }}":
            "Prints one `[WARN] name` line per warning.",
        "Staged:       {{ zdlra_staged.archive | default('?') }} (staged {{ zdlra_staged.staged_at | default('?') }})":
            "The archive and staging time from the staged record; `?` if the record doesn't have them.",
        "{% if not zdlra_dry_run and 'precheck' not in ansible_run_tags %}":
            "The lines up to `{% endif %}` are shown only on a real run that goes on past the precheck (not `--tags precheck` alone).",
        "that: zdlra_approve_input.user_input | default('') | trim == 'APPROVE'":
            "Passes only if you typed exactly APPROVE (spaces around it are trimmed). Anything else, or just Enter, stops the run.",
        "zdlra_approver: \"{{ lookup('env', 'SUDO_USER') or lookup('env', 'USER') or lookup('pipe', 'id -un') }}@{{ lookup('pipe', 'hostname') }}\"":
            "Who approved, as `user@host` on the controller: the user who ran sudo if there is one, else `$USER`, else the output of `id -un`. "
            "`or` takes the first value that isn't empty. `lookup('pipe', ...)` runs a command on the controller and returns its output.",
        "approved_epoch={{ now().timestamp() | int }}":
            "The approval time in seconds since 1970, so a later check can work out its age by subtracting.",
        "precheck_dry_run={{ zdlra_dry_run | int }}":
            "`1` if this precheck was a dry run, `0` if real (`| int` turns true/false into 1/0). A real run refuses a dry-run approval.",
        "fingerprint={{ zdlra_fingerprint }}":
            "A checksum of the precheck failure and warning names plus the staged archive's SHA-256. If any of those change later, the approval no longer matches.",
    },
    "ansible/roles/zdlra_patch/tasks/confirm.yml": {
        "when: zdlra_confirm_steps | bool and not zdlra_dry_run":
            "Asks only on a real run with confirmations turned on (`zdlra_confirm_steps`, true by default).",
        "that: zdlra_confirm_input.user_input | default('') | trim == 'YES'":
            "Goes on only if you typed exactly YES; anything else stops the run with \"Aborted by operator\".",
    },
    "ansible/roles/zdlra_patch/tasks/require_approval.yml": {
        "when: zdlra_precheck_require_approval | bool":
            "Checks the approval only when approvals are required (the default).",
        "zdlra_approval: \"{{ (zdlra_approval_raw.content | default('') | b64decode) | zdlra_kv }}\"":
            "Decodes the approval file and turns its `key=value` lines into a dictionary (empty if there is no file).",
        "_age: \"{{ now().timestamp() | int - (zdlra_approval.approved_epoch | default(0) | int) }}\"":
            "How old the approval is, in seconds: now minus the approval time. With no approval time it uses 0, which makes the age huge, so it fails.",
        "- zdlra_approval.approved_by is defined":
            "There must be an approval at all.",
        "- zdlra_dry_run or zdlra_approval.precheck_dry_run | default('') != '1'":
            "A dry run accepts any approval; a real run needs an approval of a real precheck (`precheck_dry_run` not `1`).",
        "- _age | int <= (zdlra_precheck_approval_max_age_hours | int) * 3600":
            "The approval must be no older than the limit (24 hours by default; `* 3600` turns hours into seconds).",
        "- zdlra_approval.fingerprint | default('') == zdlra_fingerprint":
            "The precheck results and staged archive must be the same as when they were approved.",
        "{% if zdlra_approval.approved_by is not defined %}Run {{ zdlra_run }} has no approved precheck.":
            "The failure message picks the first reason that applies (this line and the next three, `if` / `elif` / `else`): no approval, "
            "a dry-run approval for a real run, an approval too old, or results changed since approval.",
        "success_msg: \"Precheck approved by {{ zdlra_approval.approved_by | default('?') }}, {{ (_age | int / 60) | int }} minute(s) ago.\"":
            "When all checks pass: who approved and how many whole minutes ago (seconds divided by 60, cut to a whole number).",
    },
    "ansible/roles/zdlra_patch/tasks/refuse_if_running.yml": {
        "- 'p=$(tr -dc 0-9 < \"$1/detached.pid\" 2>/dev/null); [ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null && cat \"$1/detached.log\" 2>/dev/null; true'":
            "Reads this run's saved pid (digits only); if that process is still alive (`kill -0` only checks), prints the path of the log it writes. "
            "The final `true` makes the command succeed either way, so empty output just means nothing is running.",
        "ansible.builtin.command: \"{{ zdlra_detached }} running {{ zdlra_precheck_name }}\"":
            "Asks the helper script whether any long command (racli, patchmgr, the precheck) is running on the node, from any run. It exits 0 if one is.",
        "_own_log: \"{{ zdlra_own_running.stdout | trim | basename }}\"":
            "Just the file name of this run's running log, e.g. `cells_patch.log`, or empty.",
        "{{ _own_log in [zdlra_phase ~ '.log', 'cells_patch.log', 'switches_upgrade.log', 'admin_switches_upgrade.log']":
            "True when the running command is this phase's own (this line and the next): its log is `<phase>.log` or one of the patch logs, "
            "and the name starts with this phase's name. Then the phase waits for it instead of refusing.",
        "Still running: {{ zdlra_any_running.stdout if zdlra_any_running.rc == 0 else 'this run\\'s ' ~ _own_log }}.":
            "Names what is running: what the helper found (if it found something), else this run's own log.",
        "- zdlra_own_running.stdout | trim | length > 0 or zdlra_any_running.rc == 0":
            "Refuse when something is running (this run's command, or any long command on the node)...",
        "- not (zdlra_own_running.stdout | trim | length > 0 and _pickup | bool)":
            "...unless it is this phase's own command from an earlier attempt, which the phase picks up and waits for.",
        "when: zdlra_own_running.stdout | trim | length > 0":
            "Shown when this run's own command is still running.",
    },
    "ansible/roles/zdlra_patch/tasks/set_status.yml": {
        "content: \"{{ now(fmt='%Y-%m-%d %H:%M:%S') }}  {{ zdlra_status }}\\n\"":
            "Replaces the status file with one line: the time and the status, e.g. `2026-12-01 18:30:00  running cells`.",
    },
    "ansible/roles/zdlra_patch/tasks/step_mark_done.yml": {
        "zdlra_steps: \"{{ zdlra_steps | union([zdlra_step]) }}\"":
            "Adds this step to the in-memory list of finished steps; `union` adds it only if it isn't already there.",
    },
    "ansible/roles/zdlra_patch/tasks/finish.yml": {
        "zdlra_status: \"{{ 'completed (dry run)' if zdlra_dry_run else 'completed' }}\"":
            "The final status: `completed (dry run)` on a dry run, `completed` on a real one.",
        "when: not (zdlra_preserve_status | default(false) | bool)":
            "Writes the status unless the last step asked to keep the status as it was (e.g. a run that only showed things).",
        "msg: \"{{ (zdlra_fin_report.content | b64decode).splitlines() }}\"":
            "Decodes the report and splits it into lines, so Ansible prints it one line per row.",
        "when: zdlra_fin_report.content is defined":
            "Only if the report file was found (a missing file gives no `content`).",
        "- \"Done. Run {{ zdlra_run }}{{ ' (DRY RUN: nothing was changed)' if zdlra_dry_run else '' }}. Run folder on {{ inventory_hostname }}: {{ zdlra_run_dir }}\"":
            "The closing line; on a dry run it adds \"(DRY RUN: nothing was changed)\".",
        "- \"{{ ('WARNING: resuming the OEM jobs: ' ~ oem_jobs_problem) if oem_jobs_problem | default('') | length > 0 else '' }}\"":
            "A warning line only if resuming the OEM jobs reported a problem; otherwise an empty line.",
    },
    "ansible/roles/zdlra_patch/tasks/failed.yml": {
        "zdlra_status: \"failed in {{ zdlra_current_phase }}\"":
            "The status written on failure names the phase that was running, e.g. `failed in cells`.",
        "when: not (zdlra_preserve_status | default(false) | bool) and zdlra_run_dir is defined":
            "Writes the status only if the run folder is known (setup got that far) and the phase didn't ask to keep the status.",
        "when: zdlra_controller_state is defined":
            "Reads the controller's record only if setup got far enough to name it.",
        "ignore_unreachable: true":
            "If the node can't be reached (it may be rebooting), carry on instead of stopping the rescue here.",
        "_base: \"ansible-playbook zdlra_patch.yml -e zdlra={{ zdlra | default('?') }} -e zdlra_run_id={{ zdlra_run | default('?') }}{{ '' if zdlra_dry_run | default(true) else ' -e zdlra_execute=true' }}\"":
            "The command to carry on with this run: same appliance, this run id, and `-e zdlra_execute=true` added only if this was a real run.",
        "_paused: \"{{ zdlra_fail_paused.content | default('') | b64decode | zdlra_lines }}\"":
            "The replication servers this run paused and hasn't resumed, one per line of replication_paused.txt; empty if none.",
        "{{ ['FAILED in ' ~ zdlra_current_phase | default('setup') ~ ': ' ~ (ansible_failed_result.msg | default('see above')),":
            "Builds the failure message as a list of lines (down to the `}}`). The first line names the phase and the error of the task that failed "
            "(`ansible_failed_result` is set inside a rescue), then the command to carry on.",
        "+ ((['', 'Only to abandon this run instead (then start a new one):']":
            "Adds an \"abandon\" section with the clean-up commands, each only if it applies...",
        "+ (['  Resume replication (' ~ _paused | join(' ') ~ '):  ' ~ _base ~ ' --tags resume'] if _paused else [])":
            "...resume replication, only if servers are still paused...",
        "if zdlra_cstate.jobs_suspended | default(false) else [])":
            "...resume the OEM jobs, only if the record says they are suspended...",
        "if zdlra_cstate.blackout is defined and zdlra_cstate.oem_finished_at | default(none) is none else []))":
            "...end the blackout, only if one was started and not yet ended.",
        "if (_paused or zdlra_cstate.jobs_suspended | default(false) or zdlra_cstate.blackout is defined) and not zdlra_dry_run | default(true)":
            "The abandon section appears only on a real run that left something to undo; otherwise nothing is added (`else []`).",
    },
    "ansible/roles/zdlra_patch/tasks/fingerprint.yml": {
        "set -o pipefail;":
            "Makes the pipeline fail if any command in it fails, not only the last one.",
        "{ cat \"$1/precheck_before/failure_names.txt\" \"$1/precheck_before/warning_names.txt\" 2>/dev/null;":
            "Prints the precheck's failure and warning names (missing files are ignored), then on the next line `staged=` and the archive's SHA-256...",
        "echo \"staged=$2\"; } | sha256sum | cut -d' ' -f1":
            "...and feeds all that text into `sha256sum`. `cut -d' ' -f1` keeps only the checksum (the first word). Same inputs always give the same fingerprint.",
        "zdlra_fingerprint: \"{{ zdlra_fp.stdout | trim }}\"":
            "The checksum with the trailing newline trimmed.",
    },
})


NOTES.update({
    "ansible/roles/zdlra_patch/tasks/phase_precheck.yml": {
        "loop: [precheck_passed, precheck_approval.txt]":
            "Deletes both files (one per loop pass), so an old pass or approval can't count for this new precheck.",
        "that: zdlra_staged.archive is defined":
            "The staged record must name an archive; if staging never ran, the record is missing and so is `archive`.",
        "when: \"'ra_update' not in zdlra_done\"":
            "Only while ra_update hasn't run yet. Oracle's precheck resets the pre-install, so ra_preinstall has to be done again after it.",
        "ansible.builtin.command: df -BG --output=avail {{ zdlra_work_dir }}":
            "Prints the free space of the work folder's file system in whole gigabytes (`-BG`), e.g. a header line then `120G`.",
        "(zdlra_pc_df.stdout_lines[-1] | regex_replace('[^0-9]', '') | int) < (zdlra_min_free_gb | int)":
            "Fails when free space is below the minimum: it takes the last output line (`[-1]`), deletes everything that isn't a digit (`120G` becomes `120`), "
            "and compares it as a number with `zdlra_min_free_gb`.",
        "when: zdlra_ra_sql_connect | length > 0 and '<password>' not in zdlra_ra_sql_connect":
            "Tests SQL only when a connect string is set and it isn't still the example with `<password>` in it.",
        "content: \"dry_run={{ zdlra_dry_run | int }}\\n\"":
            "Writes `dry_run=1` or `dry_run=0`, so later checks know whether the precheck that passed was real.",
        "when: zdlra_precheck_require_approval | bool":
            "Asks for approval only when approvals are required (the default).",
    },
    "ansible/roles/zdlra_patch/tasks/precheck_script.yml": {
        "when: zdlra_precheck_script | length == 0 and zdlra_precheck_required | bool":
            "Stops only if no precheck script is set and a precheck is required.",
        "when: zdlra_precheck_script | length > 0":
            "The block runs only if a precheck script is set.",
        "_out_dir: \"{{ zdlra_run_dir }}/precheck_{{ zdlra_precheck_label }}\"":
            "The results folder: `precheck_before` for the first precheck, `precheck_after` for the one in postcheck.",
        "- \"'{sr_number}' not in zdlra_precheck_args | join(' ') or zdlra_conf.SR_NUMBER | default('') is match('^[A-Za-z0-9-]+$')\"":
            "If the arguments use `{sr_number}` (looked for in the arguments joined into one string), the conf file's SR_NUMBER must be "
            "letters, digits and dashes only. If they don't use it, this passes.",
        "when: \"'{sr_number}' in zdlra_precheck_args | join(' ') or '{patch_conf}' in zdlra_precheck_args | join(' ')\"":
            "These checks run only if the precheck arguments use the SR number or the conf file.",
        "{{ [('./' ~ zdlra_precheck_name) if zdlra_precheck_cwd | length == 0 else zdlra_precheck_script]":
            "Builds the command as a list (this line and the next two). First word: `./precheck` when it runs in the script's own folder, else the full path...",
        "+ (zdlra_precheck_args | zdlra_fill({'sr_number': zdlra_conf.SR_NUMBER | default(''), 'patch_conf': zdlra_staged.patch_conf | default('')}))":
            "...then the arguments, with `{sr_number}` and `{patch_conf}` replaced by the SR number and conf file path (`zdlra_fill` is this repo's filter)...",
        "+ ([] if zdlra_dry_run else zdlra_precheck_event_args) }}":
            "...and on a real run only, the extra arguments (`-recheck_all`). On a dry run it adds an empty list: nothing.",
        "zdlra_job_dir: \"{{ zdlra_precheck_cwd if zdlra_precheck_cwd | length > 0 else zdlra_precheck_script | dirname }}\"":
            "The folder to run in: `zdlra_precheck_cwd` if set, else the script's own folder (`dirname` drops the file name from the path).",
        "when: zdlra_job_rc | int >= 128":
            "An exit code of 128 or more means the process was killed by a signal (128 + the signal number), so its output may be cut short.",
        "plain=\"$(sed 's/\\x1b\\[[0-9;]*m//g' \"$1\")\"":
            "Reads the output with its colour codes removed: `\\x1b[...m` are the terminal escape codes for colours, and `s/...//g` deletes every one.",
        "if grep -qF -- \"$2\" <<<\"$plain\"; then":
            "Is the summary header (e.g. FAILURE SUMMARY) anywhere in the output? `-q` quiet, `-F` plain text not a regex, `<<<` feeds the text in.",
        "awk -v h=\"$2\" 'index($0, h) { buf = \"\"; next } { buf = buf $0 \"\\n\" } END { printf \"%s\", buf }' <<<\"$plain\"":
            "Prints everything after the last summary header: each time a line contains the header, awk empties its buffer; every other line is added "
            "to the buffer; at the end it prints what is left.",
        "_text: \"{{ zdlra_pc_summary.stdout_lines[1:] | join('\\n') }}\"":
            "The summary text without its first line (`[1:]` skips the `HAVE_SUMMARY=` marker), joined back into one text.",
        "zdlra_pc_have_summary: \"{{ zdlra_pc_summary.stdout_lines[0] == 'HAVE_SUMMARY=1' }}\"":
            "True when the first line says a summary section was found.",
        "zdlra_pc_fail: \"{{ _text | zdlra_summary_items(zdlra_precheck_fail_pattern) }}\"":
            "The `[FAIL]` lines of the summary and their names (the text after the tag, sorted, no repeats), as `{lines, names}`.",
        "content: \"{{ (item.lines | join('\\n') ~ '\\n') if item.lines else '' }}\"":
            "Writes the list one item per line with a newline at the end, or an empty file if the list is empty.",
        "{{ zdlra_pc_fail.names | map('regex_replace', '^', 'FAIL ') | list":
            "Every failure name with `FAIL ` put in front (`^` is the start of the text)...",
        "+ (zdlra_pc_warn.names | map('regex_replace', '^', 'WARN ') | list if zdlra_precheck_fail_on_warn | bool else []) }}":
            "...plus every warning with `WARN ` in front, but only if warnings are set to block (`zdlra_precheck_fail_on_warn`).",
        "_waived: \"{{ _items | zdlra_waived(zdlra_precheck_waivers) }}\"":
            "The items whose name contains any of the waiver texts in `zdlra_precheck_waivers`.",
        "zdlra_pc_blocking: \"{{ _items | difference(_waived) }}\"":
            "What blocks the run: every failing item that wasn't waived.",
        "+ (zdlra_pc_blocking | map('regex_replace', '^(\\S+) ', '[\\1] ') | list)":
            "Shows each blocking item as `[FAIL] name`: the regex takes the first word (`\\S+`) and puts it in brackets.",
        "+ ([] if zdlra_pc_have_summary else [\"No '\" ~ zdlra_precheck_summary_header ~ \"' section found; searched the whole output.\"]) }}":
            "Adds a note when the output had no summary section, so the whole output was searched instead.",
        "when: zdlra_precheck_label == 'after'":
            "Only for the precheck that runs after patching (in postcheck).",
        "_bf: \"{{ zdlra_pc_before.results[0].content | default('') | b64decode | zdlra_lines }}\"":
            "The failure names from before patching (the first file read in the loop above), as a list.",
        "{{ (zdlra_pc_fail.names | difference(_bf) | map('regex_replace', '^', 'new failure since before patching: ') | list)":
            "Compares before and after (this line and the next four): failures now that weren't there before are \"new\", failures before that are gone now are "
            "\"resolved\", and the same for warnings. If all four lists are empty, `or` shows \"No change\" instead.",
        "when: zdlra_pc_before.results[0].content is defined":
            "Only if the before list was found.",
        "msg: \"Precheck ({{ zdlra_precheck_label }}) found {{ zdlra_pc_blocking | length }} blocking item(s) that are not waived: {{ zdlra_pc_blocking | join('; ') }}\"":
            "Stops with the number of blocking items and their names, separated by `; `.",
        "when: zdlra_job_rc | int != 0 and not zdlra_pc_have_summary":
            "A non-zero exit with no summary to look at: something went wrong that the summary can't explain.",
        "Precheck ({{ zdlra_precheck_label }}) passed.{{ ' It exited with code ' ~ zdlra_job_rc ~ '; nothing in its summary is blocking.' if zdlra_job_rc | int != 0 else '' }}":
            "Says passed; if the exit code wasn't 0, adds that the code was non-zero but nothing in the summary blocks.",
    },
    "ansible/roles/zdlra_patch/tasks/detached.yml": {
        "_job_host: \"{{ zdlra_job_host | default(inventory_hostname) }}\"":
            "The node to run on: the one the caller named, else the patch node.",
        "_job_pid: \"{{ zdlra_job_pidfile | default(zdlra_run_dir ~ '/detached.pid') }}\"":
            "Where the command's pid is kept: the caller's pid file, else `detached.pid` in the run folder.",
        "_job_own: \"{{ zdlra_job_pidfile is not defined }}\"":
            "True when this is the run's own main command (no pid file given), which is the one the status shows.",
        "zdlra_{{ zdlra_run }}_{{ (zdlra_job_log | regex_replace('^' ~ (zdlra_run_dir | regex_escape) ~ '/', '')":
            "Names the screen session (this line and the next two): `zdlra_<run>_` plus the log's path inside the run folder (or just its file name if it is elsewhere)...",
        "| regex_replace('[.](log|txt)$', '') | regex_replace('[^A-Za-z0-9_-]', '_') }}":
            "...with `.log` or `.txt` cut off the end and any other odd character turned into `_`, e.g. `zdlra_20261201_183000_precheck_before_output`.",
        "when: _job_own":
            "Only for the run's own main command.",
        "{{ [zdlra_detached, 'start'] + (['--fresh'] if zdlra_job_fresh | default(false) | bool else [])":
            "The command as a list (this line and the next): the helper with `start`, plus `--fresh` if an old result must not be reused...",
        "+ [zdlra_job_log, _job_pid, zdlra_job_dir, '--'] + zdlra_job_cmd }}":
            "...then the log, pid file and folder, `--` to end the helper's own arguments, and the real command.",
        "changed_when: zdlra_job_start.stdout is match('STARTED')":
            "Reports changed only when the command was started now (not when it was already running or already finished).",
        "{% set _w = zdlra_job_start.stdout.split() %}{% set _watch = (' Watch it on ' ~ _job_host ~ ': screen -r ' ~ _w[2] ~ ' (leave with Ctrl-A then d)') if _w | length > 2 else '' %}":
            "Splits the helper's answer into words (`STARTED pid session`), and makes the \"Watch it\" hint only if a session name came back.",
        "{% if zdlra_job_start.stdout is match('STARTED') %}Started (pid {{ _w[1] }}) in screen session {{ _w[2] | default('?') }}":
            "Picks the message by the helper's first word: STARTED (here), RUNNING (next line) or anything else, i.e. already finished.",
        "argv: \"{{ [zdlra_detached, 'poll', zdlra_job_log, _job_pid] + ([zdlra_job_alive_re] if zdlra_job_alive_re is defined else []) }}\"":
            "Asks the helper for the command's state; if the caller gave a pattern that shows the work is still alive, adds it.",
        "until: zdlra_job_poll.stdout is not search('STATE=running')":
            "Repeats the poll until the answer no longer says `STATE=running`.",
        "retries: \"{{ ((zdlra_job_warn_minutes | int) * 60 / (zdlra_poll_seconds | int)) | round(0, 'ceil') | int }}\"":
            "How many polls fit in the warning time: minutes times 60, divided by the seconds between polls, rounded up. "
            "E.g. 60 minutes at 30 seconds = 120 polls.",
        "delay: \"{{ zdlra_poll_seconds | int }}\"":
            "Waits this many seconds between polls (30 by default).",
        "when: zdlra_job_poll.stdout is search('STATE=running')":
            "Only when it is still running after the warning time.",
        "retries: \"{{ ((zdlra_wait_max_hours | int) * 3600 / (zdlra_poll_seconds | int)) | round(0, 'ceil') | int }}\"":
            "How many polls fit in the longest wait: hours times 3600, divided by the poll interval, rounded up.",
        "when: zdlra_job_poll2.stdout is search('STATE=running')":
            "Still running even after the longest wait: stop watching (the command itself keeps running).",
        "zdlra_job_state: \"{{ zdlra_job_poll2.stdout if zdlra_job_poll2.stdout is defined else zdlra_job_poll.stdout }}\"":
            "The latest answer: from the second wait if it ran, else from the first.",
        "when: zdlra_job_state is search('STATE=gone')":
            "The process is gone and left no exit code behind.",
        "ansible.builtin.shell: echo 99 > {{ zdlra_job_log | quote }}.rc":
            "Writes 99 as its exit code, so a later run sees it as failed. `quote` protects the path from the shell.",
        "zdlra_job_rc: \"{{ zdlra_job_state | regex_search('RC=([0-9]+)', '\\\\1') | first | int }}\"":
            "Takes the exit code out of the answer: `regex_search` finds `RC=` followed by digits and returns the digits (`\\1`) in a list; "
            "`first` takes it out of the list, `int` makes it a number.",
        "when: zdlra_job_settle.stdout is match('OPEN')":
            "Only if the helper said the screen session is still open.",
        "loop: \"{{ [_job_pid] + ([zdlra_run_dir ~ '/detached.log'] if _job_own else []) }}\"":
            "Deletes the pid file, and for the run's own command also detached.log.",
        "when: zdlra_job_rc | int == 97":
            "97 is the helper's own code for \"could not cd into the folder\".",
    },
})


_SQL_MISSING = {
    "{{ (['zdlra_ra_sql_connect'] if zdlra_ra_sql_connect | length == 0 else [])":
        "Lists the SQL settings that are still empty (this line and the next five). Each line adds the setting's name in a one-item list if it is empty, "
        "or an empty list if it is set; `+` joins the lists. An empty result means everything is set.",
    "+ (['zdlra_ra_sql_connect (password)'] if '<password>' in zdlra_ra_sql_connect else [])":
        "Counts the connect string as missing too while it still holds the placeholder `<password>`.",
}
NOTES.update({
    "ansible/roles/zdlra_patch/tasks/plan.yml": dict(_SQL_MISSING, **{
        "when: zdlra_sql_missing | length == 0":
            "Runs the replication and backup queries only when every SQL setting is filled in.",
        "msg: \"{{ ['Replication pairs (ra_replication_pair):'] + (zdlra_sql_rows or ['(no replication servers)']) }}\"":
            "A heading line plus one line per row; if the query returned no rows, `or` uses \"(no replication servers)\" instead.",
        "msg: \"Replication servers to pause (running, upstream or paired): {{ zdlra_sql_rows | join(' ') or 'none' }}\"":
            "The server names on one line, or `none` if the list is empty (an empty string counts as false, so `or` takes 'none').",
        "when: zdlra_sql_rows | join('') != '0' and zdlra_active_backups_list_sql | length > 0":
            "Lists the backup sessions only if the count above wasn't 0 and a list query is set.",
        "when: zdlra_sql_missing | length > 0":
            "Shown only when some SQL setting is still empty.",
        "{{ ([zdlra_staged.ra_release] if zdlra_staged.ra_release | default('') | length > 0 else [])":
            "The files to check (this line and the next two): the RA software zip, if the staged record names one...",
        "+ (zdlra_staged.ra_gold_images | default('') | split(',') | select | map('basename')":
            "...plus each gold image: the record's comma-separated list is split into names, `select` drops empty ones, `basename` keeps only the file name...",
        "| map('regex_replace', '^', zdlra_ra_gold_images_path | regex_replace('/$', '') ~ '/') | list) }}":
            "...and each name gets the gold images folder put in front (with any trailing `/` of the folder removed first, so there is exactly one).",
        "+ (zdlra_ra_files.results | map(attribute='item') | zip(zdlra_ra_files.results | map(attribute='stat.exists'))":
            "Pairs each file checked with whether it exists, and turns each pair into a line like `/radump/x.zip present: True`.",
        "{{ ['Cell patch:   ' ~ (zdlra_loc_dir or 'NOT READY (' ~ zdlra_loc_problem ~ ')'),":
            "The cell patch folder if it was found, otherwise NOT READY with the reason.",
        "+ (zdlra_cells | map('regex_replace', '^(.*)$', '    now \\1: ') | zip(zdlra_cells | map('extract', zdlra_cell_versions) | map('default', '?'))":
            "One line per cell: `now <cell>: <version>`. `extract` looks each cell up in the versions dictionary; a cell with no version shows `?`.",
        "{{ 'WARNING: SWITCH_TYPE is IB: only RoCE switches are patched here; the switches phase will skip them'":
            "Picks one of two warnings (this line to the `}}`): one for InfiniBand switches, which are skipped, and one for a type that is neither roce nor ib, which stops the phase.",
        "when: zdlra_switch_type != 'roce'":
            "Shown for any switch type other than roce.",
        "when: zdlra_switch_type == 'roce'":
            "Only RoCE switches are patched, so only they get a plan.",
        "'Switches:     ' ~ (zdlra_sw_names | join(' ') or zdlra_switch_group_file ~ ' is missing or empty'),":
            "The switch names from the group file, or a note that the group file is missing or empty.",
        "+ zdlra_sw_results | map(attribute='name') | map('regex_replace', '^', '    now ')":
            "One line per switch: `now <switch>: <version line>`, pairing each switch's name with the line worth showing from its version output.",
        "{{ 'WARNING: zdlra_admin_switch_enabled is false: this run will NOT patch the admin switches; the commands are still placeholders'":
            "A warning when admin switch patching is off; otherwise the admin switch group file and target version.",
    }),
    "ansible/roles/zdlra_patch/tasks/phase_quiesce.yml": dict(_SQL_MISSING, **{
        "loop: [resumed_at, replication_pause_confirmed.txt]":
            "Deletes both files, so a run that is quiesced again doesn't look already resumed or already paused.",
        "when: not zdlra_dry_run and zdlra_resumed | length > 0":
            "Only on a real run, and only if resume had already run.",
        "when: zdlra_sql_missing | length > 0 and not zdlra_dry_run and not (zdlra_quiesce_allow_unconfigured | bool)":
            "Stops a real run when quiesce isn't set up, unless you allowed that with `zdlra_quiesce_allow_unconfigured=true`.",
        "when: zdlra_sql_missing | length > 0":
            "Otherwise (a dry run, or allowed) it just warns and skips quiesce.",
        "when: zdlra_sql_missing | length == 0":
            "Quiesces only when every SQL setting is filled in.",
        "that: zdlra_sql_rows | reject('match', '^[A-Za-z0-9_.$#-]+$') | list | length == 0":
            "Every server name must be letters, digits or `_ . $ # -`: `reject` keeps the names that DON'T match, and there must be none. "
            "This keeps odd text out of the pause SQL the names are put into.",
        "loop: \"{{ zdlra_sql_rows }}\"":
            "Pauses one server per loop pass.",
        "loop_var: zdlra_server":
            "Calls the loop item `zdlra_server` instead of `item`, so it doesn't clash with loops inside the included file.",
        "zdlra_confirmed: \"{{ zdlra_confirmed_raw.content | default('') | b64decode | zdlra_lines }}\"":
            "The servers this run already paused, one per line of replication_pause_confirmed.txt.",
        "when: zdlra_skip_backup_wait | bool or not (zdlra_quiesce_wait_for_backups | bool)":
            "When you chose not to wait for incoming backups (either setting).",
        "msg: \"WARNING: not waiting for incoming backups (override); {{ zdlra_sql_rows | join(' ') or '?' }} running now.\"":
            "Warns and shows how many backups are running; `?` if the count couldn't be read.",
        "when: not (zdlra_skip_backup_wait | bool) and zdlra_quiesce_wait_for_backups | bool":
            "The normal case: wait for backups to finish.",
        "stdin: \"{{ zdlra_ra_sql_connect }}\\n{{ zdlra_active_backups_sql }}\"":
            "Sends the connect string and then the SQL to the helper on its input, so the password never appears on a command line.",
        "until: zdlra_backups.rc != 0 or zdlra_backups.stdout | trim == '0' or zdlra_dry_run":
            "Asks again until the query fails, the count is 0, or it is a dry run (which asks just once).",
        "retries: \"{{ ((zdlra_quiesce_timeout_minutes | int) * 60 / (zdlra_quiesce_poll_seconds | int)) | int }}\"":
            "How many times to ask: the time limit in seconds divided by the seconds between asks (120 minutes at 60 seconds = 120 times).",
        "no_log: true":
            "Hides this step's input and output from the screen and logs, because the input holds the database password.",
        "when: zdlra_backups.rc != 0 or zdlra_backups.stdout | trim is not match('^[0-9]+$')":
            "Fails if the query failed or didn't return a plain number.",
        "{{ 'No incoming backups running.' if zdlra_backups.stdout | trim == '0'":
            "Says none are running when the count is 0; otherwise (only possible on a dry run here) says a real run would keep waiting.",
        "when: zdlra_backups.stdout | trim != '0' and not zdlra_dry_run":
            "A real run that is still not at 0 after the time limit: list the sessions and stop.",
    }),
    "ansible/roles/zdlra_patch/tasks/quiesce_pause_one.yml": {
        "when: zdlra_server in zdlra_confirmed":
            "This server is already in the run's confirmed list, so it is not paused again.",
        "when: zdlra_server not in zdlra_confirmed":
            "Not yet paused by this run: pause it.",
        "zdlra_sql_text: \"{{ zdlra_replication_pause_sql | replace('{server}', zdlra_server) }}\"":
            "The pause SQL with `{server}` replaced by this server's name.",
        "when: not zdlra_sql_ok":
            "When the pause SQL failed.",
    },
    "ansible/roles/zdlra_patch/tasks/sql.yml": {
        "- name: \"SQL (shown): {{ zdlra_sql_text | truncate(160) }}\"":
            "The task name shows the SQL cut to 160 characters, so long queries don't flood the screen.",
        "msg: \"{{ '[dry-run] ' if (zdlra_sql_mode | default('query') == 'exec' and zdlra_dry_run) else '' }}{{ zdlra_sql_mode | default('query') }}: {{ zdlra_sql_text }}\"":
            "Prints the SQL, with `[dry-run]` in front when it is SQL that changes something (`exec`) and this is a dry run. The mode is `query` unless the caller said `exec`.",
        "stdin: \"{{ zdlra_ra_sql_connect }}\\n{{ zdlra_sql_text }}\"":
            "Sends the connect string and the SQL to the helper on its input, so the password isn't on the command line.",
        "changed_when: zdlra_sql_mode | default('query') == 'exec'":
            "SQL that changes something (`exec`) reports changed; a query doesn't.",
        "no_log: true":
            "Hides the input (with its password) and output from the screen and logs.",
        "when: not (zdlra_sql_mode | default('query') == 'exec' and zdlra_dry_run)":
            "Runs queries always, but SQL that changes something only on a real run.",
        "zdlra_sql_ok: \"{{ zdlra_sql_res.skipped | default(false) or zdlra_sql_res.rc | default(1) == 0 }}\"":
            "OK if the step was skipped (a dry run of exec SQL) or it exited 0. A missing exit code counts as 1, i.e. not OK.",
        "zdlra_sql_rows: \"{{ zdlra_sql_res.stdout_lines | default([]) }}\"":
            "The result rows, one per output line; an empty list if nothing ran.",
        "when: not zdlra_sql_ok and zdlra_sql_fatal | default(true) | bool":
            "Stops on failure unless the caller passed `zdlra_sql_fatal: false`.",
        "when: not zdlra_sql_ok and not (zdlra_sql_fatal | default(true) | bool)":
            "With `zdlra_sql_fatal: false`, only warns and carries on.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_snapshot.yml": {
        "ansible.builtin.shell: \"{{ zdlra_racli }} {{ item.args }} > {{ zdlra_run_dir }}/snapshot_before/{{ item.file }} 2>&1\"":
            "Runs racli with each item's arguments and saves everything it prints (`2>&1` adds the errors to the output) to the item's file.",
    },
    "ansible/roles/zdlra_patch/tasks/racli_step.yml": {
        "zdlra_job_cmd: \"{{ [zdlra_racli] + zdlra_ra_args }}\"":
            "The command as a list: the racli path followed by the step's arguments.",
        "argv: [grep, -qF, -e, \"{{ zdlra_ra_success }}\", \"{{ zdlra_run_dir }}/ra_{{ zdlra_ra_name }}.log\"]":
            "Looks for the success text in the log: `-q` quiet, `-F` plain text (not a regex), `-e` because the text may start with a dash. Exit 0 means found.",
        "when: zdlra_job_rc | int != 0 or zdlra_ra_ok.rc != 0":
            "Failed if racli exited non-zero, or its log doesn't have the success line.",
        "{{ ('racli ' ~ zdlra_ra_name ~ ' exited with code ' ~ zdlra_job_rc) if zdlra_job_rc | int != 0":
            "Names the reason: a non-zero exit code if there was one, otherwise the missing success line.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_ra_preinstall.yml": {
        "zdlra_ra_cmd_args: \"{{ zdlra_ra_preinstall_args | zdlra_fill({'ra_release': zdlra_staged.ra_release | default(''), 'gold_images_path': zdlra_ra_gold_images_path}) }}\"":
            "The racli arguments with `{ra_release}` replaced by the software zip from the staged record and `{gold_images_path}` by the gold images folder.",
        "that: zdlra_ra_release | length > 0":
            "The staged record must name the software zip.",
        "argv: [/bin/bash, -c, '[ -f \"$1\" ] && echo zip=yes || echo zip=no; \"$2\" state \"$3/ra_preinstall.log\" \"$3/detached.pid\"', x,":
            "Prints `zip=yes` or `zip=no` (is the zip there?), then asks the helper the state of an earlier pre-install: its last line is `none` if there was none. "
            "`x` is just `$0`; the real arguments follow.",
        "- \"{{ '' if 'zip=yes' in zdlra_pi_look.stdout else 'WARNING: ZDLRA software zip not found: ' ~ zdlra_ra_release }}\"":
            "An empty line if the zip is there, otherwise a warning naming it.",
        "when: zdlra_dry_run":
            "Only on a dry run: show what would run.",
        "when: not zdlra_dry_run":
            "Only on a real run.",
        "_fresh: \"{{ zdlra_pi_look.stdout_lines[-1] == 'none' }}\"":
            "True when no earlier attempt exists (the helper's last line is `none`), so this is a fresh start rather than picking one up.",
        "that: \"'zip=yes' in zdlra_pi_look.stdout\"":
            "The software zip must exist.",
        "when: _fresh | bool":
            "Only on a fresh start; an attempt already running or finished is picked up instead.",
        "- 'grep -E -- \"$2\" \"$1\" | head -20; if [ -n \"$3\" ] && [ ! \"$3\" -nt \"$4\" ]; then echo \"NO_DONE_FILE\"; fi; true'":
            "Prints up to 20 log lines that match the failure regex. Then, if the done file isn't newer than the start marker (`-nt` = newer than), "
            "prints NO_DONE_FILE: racli didn't write it in this attempt. Empty output means it passed.",
        "when: zdlra_pi_check.stdout | trim | length > 0":
            "Anything printed above means the pre-install did not pass.",
        "if zdlra_pi_check.stdout_lines == ['NO_DONE_FILE']":
            "If the only problem is the missing done file, say that; otherwise list the failed check lines, joined with ` | `.",
    },
})


COMMON.update({
    "when: zdlra_dry_run":
        "Runs this only on a dry run (the default, until you add `-e zdlra_execute=true`): it shows what a real run would do.",
})
NOTES.update({
    "ansible/roles/zdlra_patch/tasks/phase_ra_alter.yml": {
        "zdlra_ra_cmd_args: \"{{ zdlra_ra_alter_args | zdlra_fill({'ra_release': zdlra_staged.ra_release | default(''), 'gold_images_path': zdlra_ra_gold_images_path}) }}\"":
            "The racli alter arguments, with `{gold_images_path}` (and `{ra_release}` if used) filled in.",
        "zdlra_gold_images: \"{{ zdlra_staged.ra_gold_images | default('') | split(',') | select | map('basename') | list }}\"":
            "The gold image file names: the staged record's comma-separated list, split, with empty items dropped (`select`) and any folder cut off (`basename`).",
        "d=$1 h=$2 r=$3; shift 3;":
            "Names the first three arguments (folder, helper, run folder), then `shift 3` drops them so `$@` holds only the gold image names.",
        "for f in \"$@\"; do [ -f \"${d%/}/$f\" ] || echo \"MISSING $f\"; done;":
            "Prints `MISSING <name>` for each gold image not in the folder. `${d%/}` removes a trailing `/` from the folder so the path has one slash.",
        "\"$h\" state \"$r/ra_alter.log\" \"$r/detached.pid\"":
            "Then asks the helper about an earlier alter attempt; its last line is `none` if there wasn't one.",
        "argv: \"{{ ['/bin/bash', '-c', _script, 'x', zdlra_ra_gold_images_path, zdlra_detached, zdlra_run_dir] + zdlra_gold_images }}\"":
            "Runs the script above with bash; `x` becomes `$0`, then the folder, helper and run folder, then every gold image name.",
        "zdlra_gold_missing: \"{{ zdlra_alter_look.stdout_lines | select('match', '^MISSING ') | map('regex_replace', '^MISSING ', '') | list }}\"":
            "Keeps only the `MISSING` lines of the output and cuts the word off, leaving the names of the missing gold images.",
        "- \"{{ ('WARNING: gold images not in ' ~ zdlra_ra_gold_images_path ~ ': ' ~ zdlra_gold_missing | join(' ')) if zdlra_gold_missing else 'Gold images: ' ~ zdlra_gold_images | join(' ') }}\"":
            "Warns with the missing names if any are missing; otherwise lists the gold images found.",
        "when: zdlra_alter_look.stdout_lines[-1] == 'none'":
            "Only for a fresh start (no earlier attempt to pick up).",
        "{{ 'The staged record names no gold images (ra_gold_images). Stage again with the current staging script.'":
            "Picks the message: no gold images named at all, or the names of the ones missing from the folder.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_ra_update.yml": {
        "zdlra_ra_target: \"{{ zdlra_conf.TARGET_RA_VERSION | default('') }}\"":
            "The RA version this update should reach, from the conf file; empty if it isn't set.",
        "msg: \"[dry-run] {{ zdlra_racli }} {{ zdlra_ra_cmd_args | join(' ') }}  (success: '{{ zdlra_ra_update_success }}'; target {{ zdlra_ra_target or 'not set' }})\"":
            "Shows the command a real run would start, the success line it looks for, and the target (or \"not set\").",
        "when: zdlra_up_look.stdout == 'none'":
            "Asks for confirmation only when starting fresh; an attempt already running or finished is picked up without asking again.",
        "{{ ('racli version shows ' ~ zdlra_ra_target ~ '.') if zdlra_ra_target in zdlra_up_version.stdout":
            "Checks the target version appears in `racli version`'s output; if not, warns (it doesn't stop).",
        "when: zdlra_ra_target | length > 0":
            "Only if a target is set.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_cells.yml": {
        "- zdlra_loc_dir | length > 0":
            "The cell patch folder must have been found...",
        "- zdlra_cells | length > 0":
            "...the cell group file must list at least one cell...",
        "- zdlra_conf.TARGET_CELL_VERSION | default('') | length > 0":
            "...and the conf file must give the target cell version.",
        "{{ ('Cell patch: ' ~ zdlra_loc_problem) if zdlra_loc_dir | length == 0":
            "The failure message names the first thing missing, in the same order as the checks above.",
        "- \"[dry-run] cd {{ zdlra_cell_dir }} && ./patchmgr -cells {{ zdlra_cell_group_file }} {{ zdlra_cell_prereq_step }}\"":
            "Shows the prereq check a real run would run first.",
        "- '\"$1\" state \"$2/cells_patch.log\" \"$2/detached.pid\"; [ -f \"$2/cells_patch.log\" ] && echo log=yes || echo log=no'":
            "Asks the helper the state of an earlier patch attempt (first line: `none`, running or finished), then says whether a patch log exists at all.",
        "zdlra_cp_state: \"{{ zdlra_cp_look.stdout_lines[0] }}\"":
            "The earlier attempt's state: the helper's first line.",
        "{{ 2 if (zdlra_cells | difference(zdlra_cell_versions.keys() | list)) | length > 0":
            "A code for where the cells are (this line and the next two): 2 if some cell's version couldn't be read (it is missing from the versions read)...",
        "else 0 if (zdlra_cells | map('extract', zdlra_cell_versions) | unique | list) == [zdlra_cell_target]":
            "...0 if every cell has exactly the target version (the versions, with repeats removed, are just the target)...",
        "when: \"'cells_patch' in zdlra_steps\"":
            "The patch step is already recorded as done in this run.",
        "when: \"'cells_patch' not in zdlra_steps\"":
            "The patch isn't recorded as done yet: decide what to do.",
        "when: zdlra_cp_state == 'none' and zdlra_cp_on | int == 2 and 'log=yes' in zdlra_cp_look.stdout_lines":
            "Stops if nothing is running now, a cell version can't be read, and an earlier attempt left a log: the cells may be half patched.",
        "when: zdlra_cp_state == 'none' and zdlra_cp_on | int == 0":
            "Nothing running and every cell already on target: record it done without patching.",
        "when: zdlra_cp_state != 'none' or zdlra_cp_on | int != 0":
            "An attempt to pick up, or some cell not on target: patch.",
        "when: zdlra_cp_state == 'none'":
            "Only for a new patch (not picking up a running one).",
        "zdlra_pm_name: \"{{ zdlra_cell_prereq_step | regex_replace('^-', '') }}\"":
            "The step's name without its leading dash: `-patch_check_prereq` becomes `patch_check_prereq` (used for the log's name).",
        "when: not zdlra_pm_ok":
            "When the patchmgr step above didn't complete cleanly.",
        "loop: \"{{ zdlra_cell_recovery_steps }}\"":
            "Runs each recovery step in turn (`-reset_force`, then `-cleanup`).",
        "zdlra_pm_name: \"{{ zdlra_recovery_step | regex_replace('^-', '') }}\"":
            "The recovery step's name without its leading dash.",
        "zdlra_pm_name: \"{{ zdlra_cell_prereq_step | regex_replace('^-', '') }}2\"":
            "The same prereq check's name with `2` added, so the second attempt gets its own log.",
        "zdlra_pm_args: \"{{ ['-cells', zdlra_cell_group_file, '-patch'] + zdlra_cell_patch_extra_args }}\"":
            "`-cells <group file> -patch`, plus any extra arguments you set.",
        "{{ zdlra_cells | zip(zdlra_cells | map('extract', zdlra_cell_versions) | map('default', 'no version reported')) | map('join', ': ') | list }}":
            "One `cell: version` line per cell (\"no version reported\" when a cell gave none), for the messages below.",
        "_bad: \"{{ zdlra_cells | reject('in', zdlra_cell_versions | dict2items | selectattr('value', 'equalto', zdlra_cell_target) | map(attribute='key') | list) | list }}\"":
            "The cells NOT on target: it finds the cells whose version equals the target, and `reject` keeps every cell that isn't one of those.",
        "that: _bad | length == 0":
            "Passes when no cell is off target.",
    },
    "ansible/roles/zdlra_patch/tasks/patch_location.yml": {
        "_zip: \"{{ zdlra_staged_text | regex_search('^unpacked=' ~ zdlra_loc_var ~ ':([^:\\\\n]*):', '\\\\1', multiline=True) | default([''], true) | first }}\"":
            "Finds the patch zip named in the staged record: the line `unpacked=FILES_CELL:<zip>:...` and the text between the first two colons. "
            "`multiline=True` lets `^` match at the start of any line. With no such line it gives `''`.",
        "[ -n \"$2\" ] || { echo \"ERROR the staged record names no unpacked $4 file\"; exit 0; }":
            "No zip name: print an ERROR line and stop the script (exit 0, so Ansible reads the message instead of failing).",
        "top=\"$(unzip -Z1 \"$zip\" 2>/dev/null | sed 's#^\\./##; s#/.*##' | grep -v '^$' | sort -u)\"":
            "Lists every path in the zip (`unzip -Z1`), cuts each to its first folder (removing a leading `./` and everything after the first `/`), "
            "and keeps one of each. A patch zip should have just one top folder.",
        "[ -n \"$top\" ] && [ \"$(wc -l <<<\"$top\")\" -eq 1 ] || { echo \"ERROR cannot tell the patch folder from $zip (top entries: $(tr '\\n' ' ' <<<\"$top\"))\"; exit 0; }":
            "There must be exactly one top folder (`wc -l` counts the lines); otherwise prints ERROR with the entries found on one line.",
        "[ -x \"$3/$top/patchmgr\" ] || { echo \"ERROR no patchmgr in $3/$top\"; exit 0; }":
            "The unzipped folder must hold an executable patchmgr.",
        "zdlra_loc_dir: \"{{ zdlra_loc.stdout | regex_search('^DIR=(.*)$', '\\\\1', multiline=True) | default([''], true) | first }}\"":
            "The folder from the `DIR=` line of the output, or empty if there was none (an ERROR).",
        "zdlra_loc_zip: \"{{ zdlra_loc.stdout | regex_search('^ZIP=(.*)$', '\\\\1', multiline=True) | default([''], true) | first }}\"":
            "The zip from the `ZIP=` line, or empty.",
        "zdlra_loc_problem: \"{{ zdlra_loc.stdout | regex_replace('^ERROR ', '') if zdlra_loc.stdout is match('ERROR') else '' }}\"":
            "If the output starts with ERROR, the message without that word; otherwise empty (no problem).",
    },
    "ansible/roles/zdlra_patch/tasks/cell_versions.yml": {
        "ansible.builtin.command: \"{{ zdlra_dcli }} -g {{ zdlra_cell_group_file }} -l root 'imageinfo -ver'\"":
            "Runs `imageinfo -ver` as root on every cell in the group file at once (`dcli -g`); each output line is `cell: version`.",
        "when: zdlra_cg.content is defined":
            "Only if the cell group file was read.",
        "zdlra_cells: \"{{ zdlra_cg.content | default('') | b64decode | zdlra_lines }}\"":
            "The cell names, one per non-empty line of the group file.",
        "zdlra_cell_text: \"{{ (zdlra_cv.stdout | default('')) ~ '\\n' ~ (zdlra_cv.stderr | default('')) }}\"":
            "dcli's normal output and its error output joined, so nothing it printed is lost.",
        "zdlra_cell_versions: \"{{ ((zdlra_cv.stdout | default('')) ~ '\\n' ~ (zdlra_cv.stderr | default(''))) | zdlra_image_versions }}\"":
            "Turns the `cell: version` lines into a dictionary from cell to version (this repo's `zdlra_image_versions` filter).",
    },
    "ansible/roles/zdlra_patch/tasks/patchmgr_step.yml": {
        "zdlra_job_cmd: \"{{ ['./patchmgr'] + zdlra_pm_args }}\"":
            "`./patchmgr` followed by the step's arguments.",
        "zdlra_job_warn_minutes: \"{{ zdlra_switch_patch_warn_minutes if zdlra_pm_prefix is search('switches') else zdlra_cell_patch_warn_minutes }}\"":
            "Uses the switch warning time for switch steps (the prefix contains `switches`), the cell warning time otherwise.",
        "grep -E 'FAILED' \"$1\" | head -10 | sed 's/^/FAILED_LINE /'":
            "Prints up to 10 log lines containing FAILED, each tagged with `FAILED_LINE ` so they can be picked out later.",
        "grep -q 'SUCCESS: Completed run of command' \"$1\" && grep -q 'Exit status:0' \"$1\" && echo COMPLETED":
            "Prints COMPLETED only if the log has both patchmgr's success line and `Exit status:0`.",
        "_failed: \"{{ zdlra_pm_check.stdout_lines | select('match', '^FAILED_LINE ') | map('regex_replace', '^FAILED_LINE ', '') | list }}\"":
            "The FAILED lines, with their tag removed.",
        "{%- if _failed -%}patchmgr -{{ zdlra_pm_name }} reported failures: {{ _failed | join(' | ') }}. Log: {{ _log }}":
            "Picks the first problem (this line to `endif`): FAILED lines, else a non-zero exit, else no COMPLETED. With none, the text is empty. "
            "The `-` in `{%-` and `-%}` trims the spaces and newlines around the tags.",
        "zdlra_pm_ok: \"{{ not zdlra_pm_problem }}\"":
            "OK when the problem text is empty (empty text counts as false, so `not` makes it true).",
        "when: not zdlra_pm_ok or zdlra_pm_name not in ['patch', 'upgrade']":
            "Marks the result used now for a failed step or a check step. A successful patch or upgrade is marked later, once it is recorded as done.",
        "when: not zdlra_pm_ok and zdlra_pm_fatal | default(true) | bool":
            "Stops on failure unless the caller passed `zdlra_pm_fatal: false` (the prereq check does, to try the recovery steps).",
        "msg: \"{{ ('patchmgr -' ~ zdlra_pm_name ~ ': completed.') if zdlra_pm_ok else 'WARNING: ' ~ zdlra_pm_problem }}\"":
            "Says completed, or shows the problem as a warning when the step was allowed to fail.",
    },
})


NOTES.update({
    "ansible/roles/zdlra_patch/tasks/phase_compute.yml": {
        "val() { sed -n \"s/^$1=//p\" \"$2\" 2>/dev/null | head -1 | tr -d '\\r' | sed -E \"s/^[\\\"']//; s/[\\\"']$//; s/[[:space:]]+$//\"; }":
            "A small function: `val KEY file` prints the value of the first `KEY=value` line of the file, with Windows line ends (`\\r`), "
            "quotes around it and trailing spaces removed.",
        "conf=$(val patch_conf \"$rec\"); [ -f \"$conf\" ] || { echo \"ERROR conf file not found: $conf\"; exit 0; }":
            "Reads the conf file's path from the staged record; prints ERROR and stops if that file doesn't exist.",
        "iso=$(echo \"$yum\" | cut -d, -f1 | xargs); dbs=$(echo \"$yum\" | cut -d, -f2 | xargs)":
            "FILES_YUM holds two names separated by a comma: the first (`cut -f1`) is the ISO repo, the second the db_server_patch zip. `xargs` trims spaces.",
        "top=$(unzip -Z1 \"$files/$dbs\" 2>/dev/null | sed 's#^\\./##; s#/.*##' | grep -v '^$' | sort -u)":
            "The top folder(s) inside the db_server_patch zip: each path cut to its first folder, one of each.",
        "[ \"$(echo \"$top\" | grep -c .)\" = 1 ] || echo \"ERROR cannot tell the db_server_patch folder from $files/$dbs\"":
            "There must be exactly one top folder (`grep -c .` counts the non-empty lines).",
        "_out: \"{{ zdlra_cd.results | selectattr('stdout', 'defined') | map(attribute='stdout') | first | default('ERROR no node answered') }}\"":
            "The output of the first node that answered: unreachable nodes have no `stdout`, so `selectattr` drops them. If none answered, an ERROR line.",
        "_val: \"{{ dict(_out.splitlines() | select('match', '^[A-Z]+=') | map('split', '=', 1) | list) }}\"":
            "Turns the `KEY=value` lines of the output into a dictionary: each line split at its first `=` into a key and a value.",
        "zdlra_c_errors: \"{{ _out.splitlines() | select('match', '^ERROR ') | map('regex_replace', '^ERROR ', '') | list }}\"":
            "The ERROR lines, without the word ERROR.",
        "zdlra_c_nodes: \"{{ _val.NODES | default('') | replace(' ', '') | split(',') | select | list }}\"":
            "The compute nodes from the staged record: spaces removed, split at commas, empty items dropped.",
        "- zdlra_c_nodes | length >= 2":
            "There must be at least two compute nodes, since each node is upgraded from another.",
        "- zdlra_c_nodes | reject('match', '^[A-Za-z0-9][A-Za-z0-9.-]*$') | list | length == 0":
            "Every node name must look like a host name (letters, digits, dots, dashes).",
        "- zdlra_c_nodes | difference(zdlra_nodes) | length == 0":
            "Every node in the staged record must also be in the appliance's inventory group.",
        "- zdlra_c_target is match('^[0-9][0-9.]*$')":
            "The target version must be digits and dots, e.g. `23.1.10.0.0`.",
        "- zdlra_c_iso is match('^/[A-Za-z0-9._/-]+$')":
            "The ISO path must be an absolute path with only safe characters (it goes into a command line).",
        "{{ ('Compute patch details are not ready: ' ~ zdlra_c_errors | join('; ')) if zdlra_c_errors":
            "The failure message names the first problem found, in the same order as the checks.",
        "{{ zdlra_c_nodes[1:] | map('regex_replace', '^', zdlra_c_nodes[0] ~ ' ') | list":
            "Builds the passes as `runner target` pairs (this line and the next). The first node upgrades every other node in turn: "
            "`zdlra_c_nodes[1:]` is all nodes but the first, each with the first node's name put in front...",
        "+ [zdlra_c_nodes[1] ~ ' ' ~ zdlra_c_nodes[0]] }}":
            "...then the second node upgrades the first. E.g. nodes a b c give `a b`, `a c`, `b a`.",
        "_done: \"{{ zdlra_cstate.compute_done | default([]) }}\"":
            "The passes the controller's record says are already done.",
        "+ zdlra_c_passes | map('regex_replace', '^(\\S+) (\\S+)$',":
            "Turns each pass `runner target` into a readable line: on runner, patchmgr for target only, precheck then upgrade.",
        "- '[ -f \"$1\" ] || echo \"MISSING $1\"; [ -x \"$2/patchmgr\" ] || echo \"MISSING $2/patchmgr\"; echo \"SHA $(sed -n \"s/^sha256=//p\" \"$3\" 2>/dev/null)\"'":
            "On each node: reports a MISSING ISO or patchmgr, and prints the SHA-256 of the archive that node was staged from.",
        "when: zdlra_cstate.compute_done | default([]) | length == 0":
            "Only before the first pass; once a pass is done the nodes have already been checked.",
        "{{ zdlra_c_check.results | default([]) | selectattr('stdout', 'defined')":
            "The nodes that aren't ready (this line and the next): those whose output has MISSING, or a SHA that isn't this run's archive. "
            "`SHA (?!...)` is a regex that matches `SHA ` NOT followed by the expected checksum.",
        "when: zdlra_cstate.compute_done | default([]) | length == 0 and _bad | length > 0":
            "Stops before the first pass if any node isn't ready.",
        "loop: \"{{ zdlra_c_passes }}\"":
            "Runs the passes one after another.",
        "zdlra_c_runner: \"{{ zdlra_c_pass.split()[0] }}\"":
            "The first word of the pass: the node that runs patchmgr.",
        "zdlra_c_tgt: \"{{ zdlra_c_pass.split()[1] }}\"":
            "The second word: the node being upgraded (it reboots).",
        "zdlra_ready_node: \"{{ inventory_hostname }}\"":
            "Waits for the patch node itself, which was upgraded (and rebooted) in the last pass.",
    },
    "ansible/roles/zdlra_patch/tasks/compute_check.yml": {
        "flat: true":
            "Saves the file straight to `dest`, instead of under a folder named after the host.",
        "grep -E 'has state: ' \"$1\" | grep -vE 'has state: SUCCESS' | head -5 | sed 's/^/BAD_STATE /'":
            "Lines where a node reports a state other than SUCCESS (`grep -v` drops the SUCCESS ones), tagged BAD_STATE.",
        "grep -E '^[A-Za-z0-9._-]+: WARNING:' \"$1\" | cut -c1-200 | sed 's/^/WARNING_LINE /'":
            "patchmgr's `node: WARNING:` lines, each cut to 200 characters and tagged WARNING_LINE.",
        "zdlra_cc_warnings: \"{{ _lines | select('match', '^WARNING_LINE ') | map('regex_replace', '^WARNING_LINE ', '') | list }}\"":
            "The warning lines, with their tag removed.",
        "{%- if _failed -%}{{ zdlra_cc_what }} reported failures: {{ _failed | join(' | ') }}":
            "The first problem found (to `endif`): FAILED lines, a non-zero exit, no completed run, or a node not in SUCCESS. Empty if none.",
        "when: zdlra_cc_problem | default('', true) | length > 0":
            "When there is a problem. `default('', true)` also turns an empty or undefined value into `''`.",
        "ansible.builtin.shell: echo 98 > {{ (zdlra_c_work ~ '/' ~ zdlra_cc_job ~ '.log.rc') | quote }}":
            "patchmgr exited 0 but its log shows a problem: overwrite its exit code with 98, so a later run doesn't take it as a success.",
        "when: zdlra_job_rc | int == 0":
            "Only when the exit code was 0 (a non-zero code is already recorded as a failure).",
        "msg: \"{{ ['WARNING: ' ~ zdlra_cc_what ~ ': SUCCESS WITH WARNING(S):'] + zdlra_cc_warnings }}\"":
            "A heading line, then every warning on its own line.",
        "- zdlra_compute_pause_on_warnings | bool":
            "Stops on warnings only if you turned that on...",
        "- not (zdlra_accept_warnings | bool)":
            "...and haven't accepted them with `-e zdlra_accept_warnings=true`.",
    },
    "ansible/roles/zdlra_patch/tasks/compute_pass.yml": {
        "when: zdlra_c_pass in zdlra_cstate.compute_done | default([])":
            "This pass is already in the controller's record of finished passes.",
        "when: zdlra_c_pass not in zdlra_cstate.compute_done | default([])":
            "Run the pass only if it isn't recorded as done.",
        "{{ ['-dbnodes', zdlra_c_work ~ '/db_nodes_' ~ zdlra_c_tgt, '-log_dir', 'auto',":
            "The patchmgr arguments both steps share (this line and the next): a db_nodes file holding only the target node, automatic log folder, the target version and the ISO repo.",
        "echo \"PRE=$(\"$1\" state \"$2/$4.log\" \"$2/$4.pid\")\"":
            "Asks the helper where an earlier precheck stands (none, running, or finished with a code) and prints it as `PRE=...`.",
        "out=\"$(\"$3\" -g \"$2/db_nodes_$6\" -l root 'imageinfo -ver' 2>/dev/null)\"":
            "Asks the target node its image version through dcli.",
        "echo \"VER=$(sed -n \"s/^$6:[[:space:]]*//p\" <<<\"$out\" | head -1 | tr -d '[:space:]')\"":
            "Keeps just the version: removes the `node:` prefix from dcli's line and any spaces.",
        "zdlra_cp_pre: \"{{ zdlra_cp_look.stdout | regex_search('^PRE=(.*)$', '\\\\1', multiline=True) | first }}\"":
            "Reads the text after `PRE=` from the output (the precheck's state).",
        "{{ 'upgrade' if zdlra_cp_upg is match('running|pending 0$')":
            "Where to start (this line and the next two): at the upgrade if one is running or finished with code 0 but not yet checked, "
            "at verify if the node is already on target, otherwise at the precheck.",
        "when: zdlra_cp_from == 'verify'":
            "The node is already on target.",
        "when: zdlra_cp_from == 'precheck'":
            "Start at the precheck.",
        "when: zdlra_cp_pre is not match('running|pending 0$')":
            "Prepare a new precheck only if there isn't one running or waiting to be checked.",
        "failed_when: zdlra_cp_busy.rc == 0":
            "The helper exits 0 when it finds a patchmgr running; that is a failure here.",
        "ansible.builtin.shell: \"[ ! -f dbnodeupdate.zip ] || unzip -q -o dbnodeupdate.zip\"":
            "If dbnodeupdate.zip is there, unzips it quietly, overwriting (`-o`) older copies. If it isn't, does nothing.",
        "zdlra_job_cmd: \"{{ ['./patchmgr'] + _common + ['-precheck', '-nomodify_at_prereq'] }}\"":
            "patchmgr with the shared arguments plus `-precheck -nomodify_at_prereq` (check only, change nothing).",
        "zdlra_job_fresh: \"{{ zdlra_cp_pre is not match('running|pending 0$') }}\"":
            "Start fresh unless a precheck is already running or waiting to be checked.",
        "zdlra_job_alive_re: \"[p]atchmgr .*-dbnodes\"":
            "A pattern the helper looks for in the process list to tell patchmgr is still working. `[p]` stops it matching the search itself.",
        "argv: [/bin/bash, -c, \"{{ zdlra_dcli }} -g {{ zdlra_c_work }}/db_nodes_{{ zdlra_c_tgt }} -l root 'imageinfo -ver' 2>/dev/null | sed -n 's/^{{ zdlra_c_tgt }}:[[:space:]]*//p' | head -1 | tr -d '[:space:]'\"]":
            "Reads the target node's image version through dcli and prints only the version (prefix and spaces removed); empty if it can't be read.",
        "when: zdlra_cp_upg != 'none' and zdlra_cp_ver2.stdout | length == 0":
            "An earlier upgrade ran and the version can't be read now: stop rather than guess.",
        "zdlra_cp_from: \"{{ 'verify' if zdlra_cp_ver2.stdout == zdlra_c_target else 'upgrade' }}\"":
            "After the precheck: skip to verify if the node is already on target, else go on to the upgrade.",
        "when: zdlra_cp_from == 'upgrade'":
            "Run the upgrade.",
        "zdlra_job_cmd: \"{{ ['./patchmgr'] + _common + ['-upgrade'] }}\"":
            "patchmgr with the shared arguments and `-upgrade`.",
        "until: zdlra_cp_after.stdout | length > 0":
            "Asks again until the node reports a version (it may still be rebooting).",
        "retries: \"{{ ((zdlra_compute_version_wait_minutes | int) * 60 / 60) | int }}\"":
            "One try per minute for the wait time (60 minutes by default = 60 tries).",
        "- zdlra_cp_after.stdout == zdlra_c_target":
            "The version must be exactly the target.",
        "compute_done: \"{{ zdlra_cstate.compute_done | default([]) | union([zdlra_c_pass]) }}\"":
            "Adds this pass to the record's list of finished passes (once).",
    },
    "ansible/roles/zdlra_patch/tasks/node_ready.yml": {
        "timeout: \"{{ (zdlra_node_ready_minutes | int) * 60 }}\"":
            "Waits up to this many seconds (minutes times 60) for the node to accept ssh again.",
        "until: zdlra_ready.rc == 0":
            "Repeats the ready check until it succeeds.",
        "retries: \"{{ ((zdlra_node_ready_minutes | int) * 60 / 30) | int }}\"":
            "One try every 30 seconds for the wait time (30 minutes = 60 tries).",
        "when: zdlra_ready.rc != 0":
            "Still not ready after all the tries.",
    },
})


COMMON.update({
    "when: zdlra_switch_type == 'ib'":
        "Only on an InfiniBand rack (the conf file's SWITCH_TYPE is `IB`); these switches are not patched by this repo.",
    "when: zdlra_switch_type == 'roce'":
        "Only on a RoCE rack (SWITCH_TYPE is `ROCE`): the only switch type patched here.",
    "when: zdlra_switch_type not in ['roce', 'ib']":
        "Stops when SWITCH_TYPE is missing or something other than roce or ib, since it can't tell what to do.",
    "zdlra_phase_skipped: true":
        "Tells run_phase.yml this phase had nothing to do, so it is recorded as skipped rather than done.",
})
NOTES.update({
    "ansible/roles/zdlra_patch/tasks/phase_switches.yml": {
        "msg: \"SWITCH_TYPE is '{{ zdlra_switch_type or 'not set' }}' in {{ zdlra_staged.patch_conf | default('the conf file') }}, not roce or ib: cannot tell what to do with the switches.\"":
            "Shows the SWITCH_TYPE found, or \"not set\" if it is empty, and which conf file it came from.",
        "zdlra_sw_precheck_args: \"{{ ['--roceswitches', zdlra_switch_group_file] + zdlra_switch_precheck_args }}\"":
            "patchmgr's precheck arguments: `--roceswitches <group file>` followed by the configured precheck options.",
        "zdlra_sw_upgrade_args: \"{{ ['--roceswitches', zdlra_switch_group_file] + zdlra_switch_upgrade_args }}\"":
            "The same for the upgrade: `--roceswitches <group file> --upgrade`.",
        "zdlra_sw_target: \"{{ zdlra_conf.TARGET_SWITCH_VERSION | default('') }}\"":
            "The switch version to reach, from the conf file; empty if not set (the next file stops on that).",
    },
    "ansible/roles/zdlra_patch/tasks/switch_upgrade.yml": {
        "{{ ('Switch patch: ' ~ zdlra_loc_problem) if zdlra_loc_dir | length == 0":
            "The failure message names the first thing missing: the patch folder, the switch list, or the target version.",
        "- \"{{ '[dry-run] ' if zdlra_dry_run else '' }}cd {{ zdlra_loc_dir }} && ./patchmgr {{ zdlra_sw_precheck_args | join(' ') }}\"":
            "Shows the precheck command, with `[dry-run]` in front on a dry run.",
        "_step: \"{{ zdlra_sw_prefix }}_upgrade\"":
            "The step's name, `switches_upgrade` or `admin_switches_upgrade`, used for its log and in steps_done.",
        "- '\"$1\" state \"$2/$3.log\" \"$2/detached.pid\"; [ -f \"$2/$3.log\" ] && echo log=yes || echo log=no'":
            "Asks the helper about an earlier upgrade attempt, then says whether its log exists.",
        "{{ 2 if zdlra_sw_results | rejectattr('ok') | list | length > 0":
            "Where the switches are (this line and the next two): 2 if any switch's version couldn't be read, 0 if every switch already shows the target "
            "(`zdlra_has_version` for each, and `reject` leaves the ones that don't: none), otherwise 1.",
        "when: _step in zdlra_steps":
            "The upgrade is already recorded as done in this run.",
        "when: _step not in zdlra_steps":
            "Not done yet: decide what to do.",
        "when: zdlra_su_state == 'none' and zdlra_su_on | int == 2 and 'log=yes' in zdlra_su_look.stdout_lines":
            "Nothing running, a version can't be read, and an earlier attempt left a log: stop rather than upgrade again blind.",
        "when: zdlra_su_state == 'none' and zdlra_su_on | int == 0":
            "Nothing running and every switch already on target: record it as done.",
        "when: zdlra_su_state != 'none' or zdlra_su_on | int != 0":
            "An attempt to pick up, or a switch not on target: upgrade.",
        "when: zdlra_su_state == 'none'":
            "Only for a new upgrade: run the precheck and ask first.",
        "_read: \"{{ zdlra_sw_results | selectattr('ok') | list }}\"":
            "The switches whose version was read.",
        "_bad: \"{{ _read | rejectattr('text', 'zdlra_has_version', zdlra_sw_target) | list }}\"":
            "Of those, the ones whose output doesn't show the target version.",
        "_unread: \"{{ zdlra_sw_results | rejectattr('ok') | map(attribute='name') | list }}\"":
            "The names of the switches that couldn't be read.",
        "{{ _bad | map(attribute='name') | zip(_bad | map(attribute='text') | map('zdlra_version_line')) | map('join', ': ') | join('; ') }}":
            "Lists each off-target switch as `name: version line`, separated by `; `.",
        "success_msg: \"{{ _read | map(attribute='name') | join(', ') or 'No switch' }} on {{ zdlra_sw_target }}.\"":
            "Names the switches on target, or \"No switch\" if none could be read.",
        "when: _unread | length > 0":
            "Warns about switches that couldn't be read (it doesn't stop).",
    },
    "ansible/roles/zdlra_patch/tasks/switch_versions.yml": {
        "argv: [/bin/bash, -c, \"{{ zdlra_switch_version_cmd | replace('{switch}', item) }} </dev/null 2>&1\"]":
            "Runs the version command with `{switch}` replaced by this switch's name. `</dev/null` gives ssh no input to wait on; `2>&1` keeps its errors with the output.",
        "loop: \"{{ zdlra_swg.content | default('') | b64decode | zdlra_lines }}\"":
            "One loop pass per switch named in the group file.",
        "zdlra_sw_results: \"{{ zdlra_swv.results | default([]) | zdlra_switch_results }}\"":
            "Turns the loop results into a simple list of `{name, ok, text}`: the switch, whether the command worked, and its output.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_admin_switches.yml": {
        "when: not (zdlra_admin_switch_enabled | bool)":
            "When admin switch patching is turned off (the default).",
        "- \"Placeholder commands: ./patchmgr {{ zdlra_admin_switch_precheck_args | zdlra_fill({'group': zdlra_admin_switch_group_file}) | join(' ') }}\"":
            "Shows the precheck command it would use, with `{group}` replaced by the admin switch group file.",
        "when: zdlra_admin_switch_enabled | bool":
            "Only when admin switch patching is turned on.",
        "msg: \"SWITCH_TYPE is '{{ zdlra_switch_type or 'not set' }}', not roce or ib: cannot tell what to do with the admin switches.\"":
            "Shows the SWITCH_TYPE found, or \"not set\".",
        "zdlra_sw_precheck_args: \"{{ zdlra_admin_switch_precheck_args | zdlra_fill({'group': zdlra_admin_switch_group_file}) }}\"":
            "The admin switch precheck arguments with `{group}` filled in.",
        "zdlra_sw_target: \"{{ zdlra_conf.TARGET_ADMIN_SWITCH_VERSION | default('') }}\"":
            "The admin switch version to reach, from the conf file.",
    },
})


NOTES.update({
    "ansible/roles/zdlra_patch/tasks/versions.yml": {
        "_names: \"{{ zdlra_staged.component_COMPUTE_NODE | default('') | replace(' ', '') }}\"":
            "The compute nodes from the staged record as one comma-separated string with no spaces, as dcli's `-c` wants.",
        "ansible.builtin.command: \"{{ zdlra_dcli }} -l root -c {{ _names }} 'imageinfo -ver'\"":
            "Asks every compute node its image version in one go (`-c` names the hosts instead of a group file).",
        "when: _names | length > 0":
            "Only if the staged record names compute nodes.",
        "zdlra_vt_switches: \"{{ zdlra_sw_results | default([]) if zdlra_switch_type == 'roce' else [] }}\"":
            "Keeps the RoCE switch results now, before the admin switch read below overwrites `zdlra_sw_results`.",
        "when: zdlra_admin_switch_enabled | bool and zdlra_switch_type != 'ib'":
            "Reads the admin switches only when they are being patched and the rack isn't InfiniBand.",
        "{{ (_ra_text.splitlines() | select('search', _ra_target | regex_escape) | first | default('') if _ra_target else '')":
            "Picks the line of `racli version` to show (this line and the next): the first line containing the target version (`regex_escape` makes the "
            "dots in it literal), or failing that the first line with the word version in it (`(?i)` ignores case).",
        "_compute_soft: \"{{ not zdlra_vt_expect.stat.exists }}\"":
            "If this run didn't upgrade the compute nodes (no expect_compute file), being off target is only a CHECK, not a failure.",
        "_cell_soft: \"{{ 'cells' not in zdlra_done }}\"":
            "If this run didn't finish the cells phase, a cell off target is only a CHECK.",
        "{%- set rows = [] -%}":
            "Builds the version table as a list of rows (this line down to `{{ rows }}`). `set _ = rows.append(...)` is the Jinja way to add to a list. "
            "Each row comes from `zdlra_row`, which works out OK, CHECK, MISMATCH, UNREAD or NO TARGET.",
        "{%- set _ = rows.append('RA' | zdlra_row(inventory_hostname, _ra_line | trim, _ra_target, _ra_target | length > 0 and _ra_target in _ra_text, true)) -%}":
            "The RA row: on target when the target appears anywhere in `racli version`. The last `true` makes a miss only a CHECK.",
        "{%- for n in _compute_names -%}":
            "One row per compute node. The `{%- else -%}` below runs when the list is empty, and adds a single `-` row so the table shows compute was not read.",
        "{%- set v = _compute_versions[n] | default('') -%}":
            "This node's version, or empty if it didn't report one.",
        "{%- for n in zdlra_cells -%}":
            "One row per cell, the same way.",
        "{%- if zdlra_switch_type == 'ib' -%}":
            "On InfiniBand, one SKIPPED switch row; otherwise one row per RoCE switch.",
        "{%- set _ = rows.append('switch' | zdlra_row(s.name, (s.text | zdlra_version_line) if s.ok else '', _sw_target, s.ok and (s.text is zdlra_has_version(_sw_target)), _sw_soft | bool)) -%}":
            "A switch's row: its version line if it could be read, and on target when the output shows the target as a whole version.",
        "content: \"{{ zdlra_version_rows | zdlra_table }}\"":
            "Formats the rows as a fixed-width text table, the same layout the shell version writes.",
        "msg: \"{{ (zdlra_version_rows | zdlra_table).splitlines() }}\"":
            "The same table, split into lines so it prints one row per line.",
        "zdlra_vt_bad: \"{{ zdlra_version_rows | selectattr('result', 'equalto', 'MISMATCH') | list | length }}\"":
            "Counts the rows whose result is MISMATCH (off target where it must be on target).",
        "zdlra_vt_unread: \"{{ zdlra_version_rows | selectattr('result', 'in', ['UNREAD', 'NO TARGET']) | list | length }}\"":
            "Counts the rows that couldn't be read or have no target set.",
        "{{ ([zdlra_vt_unread ~ ' version(s) could not be read or have no target; check them by hand.'] if zdlra_vt_unread | int > 0 else [])":
            "Builds a warning line for each kind of problem that has a count above 0 (this line and the next two).",
        "when: zdlra_vt_unread | int > 0 or zdlra_vt_soft | int > 0 or (zdlra_vt_bad | int > 0 and zdlra_dry_run)":
            "Shows warnings only if there is something to warn about.",
        "when: zdlra_vt_bad | int > 0 and not zdlra_dry_run":
            "A real run fails if any component is a MISMATCH. A dry run only warns, since it patched nothing.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_postcheck.yml": {
        "ansible.builtin.shell: \"{{ zdlra_racli }} {{ item.args }} > {{ zdlra_run_dir }}/snapshot_after/{{ item.file }} 2>&1\"":
            "Saves `racli version` and `racli status appliance` (output and errors) to the after-snapshot folder.",
        "[ -d snapshot_before ] || exit 0":
            "If there is no before snapshot, there is nothing to compare: stop quietly.",
        "diff -ru snapshot_before snapshot_after > snapshot.diff":
            "Compares the before and after folders file by file (`-r`) in unified format (`-u`), and saves the differences.",
        "when: zdlra_postcheck_rerun_precheck | bool":
            "Runs Oracle's precheck again only if that setting is on (the default).",
    },
    "ansible/roles/zdlra_patch/tasks/phase_verify.yml": {
        "ansible.builtin.command: date '+%F %T'":
            "The node's time now as `YYYY-MM-DD HH:MM:SS` (`%F` is the date, `%T` the time).",
        "zdlra_vf_since: \"{{ zdlra_resumed or zdlra_vf_now.stdout }}\"":
            "Counts from when resume ran; if it didn't, from now.",
        "zdlra_vf_sql_ready: \"{{ zdlra_ra_sql_connect | length > 0 and '<password>' not in zdlra_ra_sql_connect }}\"":
            "SQL can be used if the connect string is set and isn't still the `<password>` example.",
        "argv: [/bin/bash, -c, 'cat \"$1\"/replication_paused*.txt 2>/dev/null | grep -c . || true', x, \"{{ zdlra_run_dir }}\"]":
            "Counts the non-empty lines in replication_paused.txt and replication_paused_resumed.txt: how many servers this run paused. "
            "`|| true` stops `grep -c` from failing when the count is 0.",
        "_since_sql: \"to_date('{{ zdlra_vf_since }}', 'YYYY-MM-DD HH24:MI:SS')\"":
            "The start time as an Oracle date expression, to put into the SQL where it says `{since}`.",
        "{{ ([{'name': 'backups', 'sql': zdlra_verify_backups_sql | replace('{since}', _since_sql)}]":
            "The checks to run (this line to the `}}`): backups, if SQL works and a backups query is set; replication, if SQL works, a replication query "
            "is set and this run paused replication. Each check has a name and its SQL with `{since}` filled in.",
        "{{ (['not checked: zdlra_ra_sql_connect is not set up'] if not zdlra_vf_sql_ready else [])":
            "Notes for the checks that won't run, each with its reason (this line and the next three).",
        "loop: \"{{ zdlra_vf_checks }}\"":
            "Runs each check in turn.",
        "{% for n in zdlra_vf_notes %}":
            "Writes one indented line per note (up to `{% endfor %}`).",
        "{ echo; echo \"Backups and replication after patching:\"; cat verify.txt; } >> report.txt":
            "Adds a blank line, a heading and the verify results to the end of the report (`>>` appends).",
        "msg: \"{{ ['Since ' ~ zdlra_vf_since ~ ':'] + zdlra_vf_notes }}\"":
            "A heading line with the start time, then each note.",
    },
    "ansible/roles/zdlra_patch/tasks/verify_one.yml": {
        "until: (zdlra_vf_count.rc == 0 and zdlra_vf_count.stdout | trim is match('^[0-9]+$') and zdlra_vf_count.stdout | trim | int > 0) or zdlra_dry_run":
            "Asks again until the query works and returns a number above 0 (something arrived), or at once on a dry run.",
        "retries: \"{{ ((zdlra_verify_timeout_minutes | int) * 60 / (zdlra_verify_poll_seconds | int)) | int }}\"":
            "How many times to ask: the time limit in seconds divided by the seconds between asks (210 min at 300 s = 42 times).",
        "_n: \"{{ zdlra_vf_count.stdout | default('') | trim }}\"":
            "The count the query returned.",
        "{{ zdlra_vf_notes + [":
            "Adds one note to the list (down to `] }}`): OK with the count and roughly how long it took, \"none yet\" on a dry run, or a WARNING that nothing arrived in time.",
        "(zdlra_vf_check.name ~ ': OK (' ~ _n ~ ' since ' ~ zdlra_vf_since ~ ', after about ' ~ ((zdlra_vf_count.attempts | default(1) | int - 1) * (zdlra_verify_poll_seconds | int) / 60) | int ~ ' min)')":
            "The wait is worked out from the tries: (tries - 1) times the seconds between them, in whole minutes.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_resume.yml": {
        "ansible.builtin.shell: date '+%F %T' > resumed_at":
            "Writes the node's time now to resumed_at; verify counts backups from this moment.",
        "zdlra_paused: \"{{ zdlra_paused_raw.content | default('') | b64decode | zdlra_lines }}\"":
            "The servers this run paused and hasn't resumed yet, one per line.",
        "when: zdlra_paused | length == 0":
            "This run paused nothing.",
        "when: zdlra_paused | length > 0 and zdlra_replication_resume_sql | length == 0":
            "Servers are paused but there's no SQL to resume them: stop and list them so they can be resumed by hand.",
        "loop: \"{{ zdlra_paused }}\"":
            "Resumes the paused servers one at a time.",
    },
    "ansible/roles/zdlra_patch/tasks/resume_one.yml": {
        "zdlra_sql_text: \"{{ zdlra_replication_resume_sql | replace('{server}', zdlra_server) }}\"":
            "The resume SQL with `{server}` replaced by this server's name.",
    },
    "ansible/roles/zdlra_patch/tasks/phase_report.yml": {
        "loop: [precheck_approval.txt, replication_paused.txt, replication_paused_resumed.txt, versions.txt]":
            "Reads these four files of the run folder; any that is missing gives empty text.",
        "_f: \"{{ dict(zdlra_rep_files.results | map(attribute='item') | zip(zdlra_rep_files.results | map(attribute='content', default='') | map('b64decode'))) }}\"":
            "A dictionary from file name to file text: names and decoded contents paired with `zip`, then made into a dictionary.",
        "_approval: \"{{ _f['precheck_approval.txt'] | zdlra_kv }}\"":
            "The approval's `key=value` lines as a dictionary.",
        "_paused: \"{{ ((_f['replication_paused.txt'] | zdlra_lines) + (_f['replication_paused_resumed.txt'] | zdlra_lines)) | unique | sort }}\"":
            "Every server this run paused, whether still paused or resumed since: both lists joined, repeats removed, sorted.",
        "_skipped: \"{{ zdlra_skipped | difference(zdlra_done) }}\"":
            "Phases that were skipped and never done later.",
    },
})


NOTES.update({
    "ansible/roles/oem/tasks/blackout.yml": {
        "oem_dry: \"{{ oem_dry_run | default(true) | bool }}\"":
            "Dry run unless the caller set `oem_dry_run` to false; if it wasn't set at all, it is a dry run to be safe.",
        "when: oem_action == 'targets'":
            "Only for `-e oem_action=targets`: list what EM knows about this appliance.",
        "ansible.builtin.command: \"{{ oem_emcli }} get_targets -targets=%{{ zdlra }}%:%\"":
            "Lists EM targets whose name contains the appliance name, of any type: `%` is emcli's wildcard, and `name:type` is the format.",
        "when: oem_action in ['start', 'check', 'status', 'stop']":
            "Reads the blackout record for every action that needs to know about an existing blackout.",
        "when: oem_action in ['start', 'check', 'status', 'stop'] and oem_bo_raw.content is defined":
            "...and only if a blackout is recorded.",
        "oem_blackout_name: \"{{ oem_bo_raw.content | b64decode | trim }}\"":
            "The recorded blackout's name: the file's text, decoded and trimmed.",
        "oem_blackout_over: \"{{ oem_bo_details.rc == 0 and oem_bo_details.stdout is search('(?i)(^|[^a-z])(ended|stopped|expired)([^a-z]|$)') }}\"":
            "True when EM answered and its details say the blackout ended, stopped or expired, as whole words in any case "
            "(the `[^a-z]` around them stops e.g. \"unstopped\" from counting).",
        "when: oem_action in ['start', 'check']":
            "For `start`, and for `check`, which goes through the same steps but only shows the command.",
        "- oem_blackout_targets | length > 0 and '<' not in oem_blackout_targets":
            "The targets must be set and not still the `<...>` placeholder.",
        "that: oem_blackout_reason in (oem_reasons.stdout_lines | map('trim') | list)":
            "The reason must be exactly one of the reasons EM lists (each trimmed of spaces).",
        "- oem_blackout_name == oem_blackout_reuse | default('')":
            "The recorded blackout is the one this run started (passed in as `oem_blackout_reuse`)...",
        "- not oem_blackout_over":
            "...and it is still on.",
        "- oem_blackout_name != oem_blackout_reuse | default('')":
            "A different blackout (not this run's) is still on: refuse rather than start a second.",
        "when: oem_bo_raw.content is not defined or oem_blackout_over":
            "Create a blackout when none is recorded, or the recorded one has ended.",
        "_name: \"PATCH_{{ zdlra }}_{{ now(fmt='%Y%m%d_%H%M') }}\"":
            "The new blackout's name, e.g. `PATCH_zdlra09_20261201_1830`.",
        "{{ [oem_emcli, 'create_blackout', '-name=' ~ _name, '-add_targets=' ~ oem_blackout_targets,":
            "The create_blackout command as a list (down to the `}}`), with the name, targets and reason...",
        "'-schedule=' ~ ('duration:-1' if oem_blackout_hours | int < 0 else 'duration:' ~ oem_blackout_hours ~ ':00')]":
            "...a schedule of `duration:-1` (no end) when the hours are negative, else `duration:<hours>:00`, e.g. `duration:12:00`...",
        "+ (['-propagate_targets'] if oem_blackout_propagate | bool else []) }}":
            "...and `-propagate_targets` (black out members of the targets too) when that setting is on.",
        "- name: \"{{ '[dry-run] ' if oem_dry or oem_action == 'check' else '' }}create_blackout\"":
            "The task name starts with `[dry-run]` on a dry run or a check.",
        "msg: \"{{ '[dry-run] ' if oem_dry or oem_action == 'check' else '[exec] ' }}{{ _args | join(' ') }}\"":
            "Shows the full command, marked `[dry-run]` or `[exec]`.",
        "ansible.builtin.command: mv {{ oem_blackout_file }} {{ oem_blackout_file }}.stopped_{{ now(fmt='%Y%m%d_%H%M%S') }}":
            "Renames the old record with `.stopped_` and the time added, so it is kept but no longer counts as the current blackout.",
        "when: oem_bo_raw.content is defined and not oem_dry and oem_action == 'start'":
            "Only on a real start when an old (ended) record exists.",
        "when: not oem_dry and oem_action == 'start'":
            "Only on a real start.",
        "msg: \"{{ ['No blackout recorded for ' ~ zdlra ~ ' in ' ~ oem_blackout_file] if oem_bo_raw.content is not defined else ['Blackout ' ~ oem_blackout_name ~ ':'] + oem_bo_details.stdout_lines }}\"":
            "Says none is recorded, or shows the blackout's name followed by EM's details, one line each.",
        "when: not oem_dry":
            "Only on a real run.",
        "msg: \"{{ '[dry-run] ' if oem_dry else '[exec] ' }}{{ oem_emcli }} stop_blackout -name={{ oem_blackout_name | default('<the recorded blackout>') }}\"":
            "Shows the stop command; on a dry run with no record it shows a placeholder name.",
        "changed_when: oem_stop.rc == 0":
            "Counts as a change only if EM actually stopped it.",
        "failed_when: oem_stop.rc != 0 and not oem_blackout_over":
            "A failed stop is an error, unless the blackout had already ended by itself.",
        "msg: \"Blackout {{ oem_blackout_name }} {{ 'stopped' if oem_stop.rc == 0 else 'had already ended' }}.\"":
            "Says stopped, or that it had already ended.",
    },
    "ansible/roles/oem/tasks/jobs.yml": {
        "_fill: {jobs_db: \"{{ oem_jobs_db or zdlra }}\", zdlra: \"{{ zdlra }}\", action: \"{{ oem_jobs_action }}\"}":
            "The values for the `{placeholders}`: the jobs db (or the appliance name if `oem_jobs_db` is empty), the appliance, and suspend or resume.",
        "oem_jobs_cmd: \"{{ (oem_jobs_suspend_cmd if oem_jobs_action == 'suspend' else oem_jobs_resume_cmd) | zdlra_fill(_fill) }}\"":
            "Picks the suspend or resume command and fills in its placeholders.",
        "oem_jobs_pattern: \"{{ [oem_jobs_generated] | zdlra_fill(_fill) | first if oem_jobs_generated | length > 0 else '' }}\"":
            "The file name pattern of the script the command writes, with placeholders filled (`zdlra_fill` takes a list, hence `[...]` then `first`). Empty if not set.",
        "when: oem_jobs_cmd | length == 0":
            "No command is set for this action.",
        "when: oem_jobs_cmd | length > 0 and oem_dry_run | default(true) | bool":
            "Dry run: only show the commands.",
        "- name: \"{{ oem_jobs_action | capitalize }} the OEM jobs\"":
            "The task name with the action's first letter in capitals: \"Suspend the OEM jobs\".",
        "when: oem_jobs_cmd | length > 0 and not (oem_dry_run | default(true) | bool)":
            "Real run with a command set: do it.",
        "ansible.builtin.shell: \"m=$(mktemp {{ oem_jobs_dir | quote }}/.zdlra_marker.XXXXXX) && sleep 1 && echo $m\"":
            "Creates an empty marker file (mktemp fills in the X's) and waits a second. Its time lets the next steps find files written after it.",
        "when: oem_jobs_pattern | length > 0":
            "Only if the command is known to write a script to run.",
        "{{ oem_jobs_action }} OEM jobs: {{ ('exit status ' ~ oem_jobs_run.rc) if oem_jobs_run.rc != 0":
            "Says why it failed: the exit status, or that the output matched the error pattern despite exit 0.",
        "or (oem_jobs_fail_re | length > 0 and (oem_jobs_run.stdout ~ oem_jobs_run.stderr) is search(oem_jobs_fail_re))":
            "...or, with an error pattern set, the output (normal and error, joined) contains it.",
        "argv: [find, \"{{ oem_jobs_dir }}\", -maxdepth, \"1\", -type, f, -name, \"{{ oem_jobs_pattern }}\", -newer, \"{{ oem_marker.stdout }}\"]":
            "Finds files in the jobs folder (not below it) matching the pattern and newer than the marker: the script just written.",
        "that: oem_found.stdout_lines | length == 1":
            "Exactly one new script must have been written.",
        "_f: \"{{ oem_found.stdout_lines[0] | basename }}\"":
            "The script's file name.",
        "ansible.builtin.shell: \"set -o pipefail; if [ -x \\\"./$F\\\" ]; then \\\"./$F\\\"; else ksh \\\"./$F\\\"; fi > \\\"${F%.ksh}.log\\\" 2>&1\"":
            "Runs the script (directly if executable, else with ksh) and writes all its output to a log of the same name ending `.log` "
            "(`${F%.ksh}` removes `.ksh`). The name is passed in `$F` so the shell never sees it as code.",
        "f=$1; log=\"${f%.ksh}.log\"":
            "The script and its log's name.",
        "sed -n 's/.*-name=\"\\([^\"]*\\)\".*/\\1/p' \"$f\" | while IFS= read -r j; do":
            "Pulls every job name out of the script (the text inside `-name=\"...\"`) and goes through them one at a time...",
        "if grep -F \"Job \\\"$j\\\" \" \"$log\" | grep -q 'successfully'; then echo \"OK $j\"; else echo \"MISSING $j\"; fi":
            "...printing OK if the log has a line `Job \"<name>\" ...` saying successfully, else MISSING.",
        "_missing: \"{{ oem_gen_check.stdout_lines | select('match', '^MISSING ') | map('regex_replace', '^MISSING ', '') | list }}\"":
            "The names of the jobs not reported successful.",
        "oem_jobs_total: \"{{ _missing | length + _ok | length }}\"":
            "How many jobs the script named in all.",
        "oem_jobs_log: \"{{ oem_gen_check.stdout_lines[0] | regex_replace('^LOG=', '') }}\"":
            "The log's path, from the first line of the check's output.",
        "+ oem_jobs_missing[:20]":
            "At most the first 20 missing job names...",
        "+ (['... and ' ~ (oem_jobs_missing | length - 20) ~ ' more (see the log)'] if oem_jobs_missing | length > 20 else [])":
            "...and a count of the rest if there are more.",
        "when: oem_jobs_missing | length > 0 or oem_gen_run.rc != 0":
            "Warn if any job wasn't confirmed or the script itself failed.",
        "{{ 'the script names no jobs (no -name=\"...\" lines)' if oem_jobs_total | int == 0":
            "Says whether the script named no jobs at all, or none of them worked.",
        "when: oem_jobs_total | int == 0 or oem_jobs_missing | length == oem_jobs_total | int":
            "Fails only if no job is named, or every job is missing; some missing is just a warning.",
        "when: oem_jobs_action == 'resume' and oem_jobs_missing | length > 0":
            "Remembers missing resumes, so the run's closing message can warn about them.",
        "msg: \"{{ oem_jobs_action }} OEM jobs: {{ oem_jobs_total | int - oem_jobs_missing | length }} of {{ oem_jobs_total }} job(s) {{ oem_jobs_action | regex_replace('e$', '') }}ed successfully; log {{ oem_jobs_log }}\"":
            "How many jobs worked. `regex_replace('e$', '')` then `ed` turns suspend into suspended and resume into resumed.",
    },
    "ansible/roles/oem/tasks/login.yml": {
        "ansible.builtin.command: \"{{ oem_emcli }} sync\"":
            "`emcli sync` only works when emcli is already logged in, so its exit code tells whether a login is needed.",
        "when: oem_sync.rc != 0":
            "Log in only if emcli isn't logged in already.",
        "that: oem_em_user | length > 0 and oem_em_password | length > 0":
            "A user and password must be set (the password normally comes from the vault).",
        "argv: [\"{{ oem_emcli }}\", login, \"-username={{ oem_em_user }}\", \"-password={{ oem_em_password }}\"]":
            "Logs emcli in; `no_log` below keeps the password out of the output.",
    },
    "ansible/roles/zdlra_patch/templates/report.txt.j2": {
        "{% if _skipped %}":
            "The SKIPPED line is written only if some phase was skipped.",
        "Dry run:   {{ zdlra_dry_run | int }}":
            "1 for a dry run, 0 for a real one.",
        "{% if _approval.approved_by is defined %}":
            "The Approved line is written only if there was an approval.",
        "Paused:    {{ _paused | join(' ') or 'no replication servers' }}":
            "The servers this run paused, or \"no replication servers\".",
        "{% if _f['versions.txt'] %}":
            "The version table is added only if versions.txt has something in it...",
        "{% for line in _f['versions.txt'].splitlines() %}":
            "...one indented line per line of the table.",
    },
})


NOTES["zdlra_patch.sh"] = {
    "log()  { local lvl=\"$1\"; shift; printf '%s [%-5s] %s\\n' \"$(date '+%F %T')\" \"$lvl\" \"$*\" | tee -a \"${LOG_FILE:-/dev/null}\" >&2; }":
        "Every message the script prints goes through here: it writes `time [LEVEL] message` (the level padded to 5 characters), adds it to the run's "
        "log file and shows it on the screen. Before the log file is known, `${LOG_FILE:-/dev/null}` sends the copy nowhere. `>&2` puts messages on the "
        "error stream, so they never mix with output another command captures.",
    "die()  { err \"$@\"; exit 1; }":
        "Logs the message as an ERROR and stops the script with exit code 1.",
    "usage() { awk 'NR > 2 && /^#/ { sub(/^# ?/, \"\"); print; next } NR > 2 { exit }' \"$0\"; }":
        "Prints the help text from this script's own opening comment: from line 3 on, every line starting with `#` is printed with the `# ` removed, "
        "and awk stops at the first line that isn't a comment.",
    "return \"${PIPESTATUS[0]}\"":
        "Returns the exit code of the first command in the pipe above (the real command), not of `tee`, which nearly always succeeds.",
    "(( ASSUME_YES || DRY_RUN )) && return 0":
        "No question is asked with `--yes`, or on a dry run.",
    "read -r -p \"$1 [type YES to continue]: \" reply || true    # no input counts as \"no\"":
        "Shows the question and waits for a typed answer. If there is no keyboard (input closed), `read` fails and `|| true` lets the next line treat it as no.",
    "cmd=\"$(tr '\\0' ' ' 2>/dev/null < \"/proc/${pid}/cmdline\" || true)\"":
        "Reads the process's command line. Linux keeps it in `/proc/<pid>/cmdline` with NUL characters between the words; `tr` turns them into spaces.",
    "[[ \"$cmd\" == *\"$SCRIPT_NAME\"* || \"$cmd\" == *patchmgr* || \"$cmd\" == *racli* || \"$cmd\" == *precheck* ]]":
        "The pid counts as ours only if its command line mentions this script, patchmgr, racli or the precheck; a recycled pid now used by something else does not.",
    "printf '%s  %s\\n' \"$(date '+%F %T')\" \"$*\" > \"${RUN_DIR}/status\"":
        "Replaces the status file with one line: the time and the new status.",
    "trap 'on_error $LINENO $?' ERR":
        "Whenever a command fails, logs the line number and exit code before the script goes on (or stops).",
    "if (( ! STATUS_MODE && ! LOCK_HANDED_OFF )) && detached_leave_running; then":
        "If a long command was left running in screen (it carries on without this script), leave the status and lock alone and just exit.",
    "elif [[ \"$CURRENT_PHASE\" != setup ]] && (( ! PRESERVE_STATUS )); then":
        "On a failure after setup, records which phase failed and the exit code in the status file.",
    "if (( RUN_NEW && ! LOCK_HELD )) && [[ -n \"$RUN_DIR\" ]]; then rm -rf -- \"$RUN_DIR\"; fi":
        "A new run that failed before it even took the lock has nothing worth keeping, so its empty folder is deleted.",
    "trap on_exit EXIT":
        "Runs `on_exit` whenever the script ends, normally or not, to write the final status and remove the lock.",
    "trap 'exit 130' INT":
        "Ctrl-C makes the script exit with 130 (128 + signal 2), which still runs the EXIT trap above to clean up.",
    "if [[ -n \"${ZDLRA_LOCK_FROM:-}\" && ( \"$owner\" == \"$ZDLRA_LOCK_FROM\" || \"$owner\" == \"$$\" ) ]]; then":
        "If the lock holder is the parent that started this copy in the background (it passes its pid in `ZDLRA_LOCK_FROM`), or this script itself, take the lock over.",
    "elif pid_is_ours \"$owner\"; then":
        "Otherwise, if the pid in the lock is still running one of our commands, another run is active: stop.",
    "echo $$ > \"$LOCK_FILE\"":
        "Writes this script's pid (`$$`) into the lock file.",
    "phase_done() { [[ -f \"${RUN_DIR}/phases_done\" ]] && grep -qxF \"$1\" \"${RUN_DIR}/phases_done\"; }":
        "True when the phase is listed in phases_done: `-x` matches the whole line, `-F` takes it as plain text, `-q` prints nothing.",
    "phase_done \"$1\" || echo \"$1\" >> \"${RUN_DIR}/phases_done\"":
        "Adds the phase to phases_done unless it is already there.",
    "{ grep -vxF \"$1\" \"${RUN_DIR}/phases_skipped\" || true; } > \"${RUN_DIR}/phases_skipped.tmp\"":
        "Copies phases_skipped without this phase's line (`-v` keeps the lines that don't match) to a temporary file, which the next line moves into place.",
    "grep -qxsF \"$1\" \"${RUN_DIR}/phases_skipped\" || echo \"$1\" >> \"${RUN_DIR}/phases_skipped\"":
        "Adds the phase to phases_skipped unless it is already there (`-s` hides the error if the file doesn't exist yet).",
    "admin_switches) (( ! ADMIN_SWITCH_ENABLED )) || [[ \"$(switch_type || true)\" == ib ]] ;;":
        "admin_switches still has nothing to do if it is turned off or the rack is InfiniBand.",
    "done < <(cat \"${1}/phases_skipped\" 2>/dev/null || true)":
        "The loop reads phases_skipped line by line; `< <(...)` feeds it a command's output, and a missing file gives no lines.",
    "echo \"${out% }\"":
        "Prints the list with its trailing space cut off (`%` removes the shortest match from the end).",
    "sed -i \"/^$1\\$/d\" \"${RUN_DIR}/phases_done\"":
        "Deletes the line that is exactly this phase from phases_done, editing the file in place (`-i`).",
    "for i in \"${!ALL_PHASES[@]}\"; do":
        "Goes through the positions (0, 1, 2...) of the phase list; `${!array[@]}` gives the indexes, not the values.",
    "while (( $# )); do":
        "Loops while there are arguments left (`$#` is how many); each branch below removes the ones it used with `shift`.",
    "-c|--config)     CONFIG_FILE=\"$2\"; shift 2 ;;":
        "`-c FILE`: takes the next argument as the config file and drops both.",
    "all)             PHASES+=(\"${ALL_PHASES[@]}\"); shift ;;":
        "`all` adds every phase, in order.",
    "(( ${#PHASES[@]} )) || { usage; exit 1; }":
        "No phase given: show the help and stop.",
    "(( ! CONTINUE )) || [[ -n \"$RUN_ID\" ]] || die \"--continue needs --run-id ID\"":
        "Reads as: if `--continue` was given, a run id must be given too.",
    "(( idx > last )) || die \"Phases must be listed once each, in this order: ${ALL_PHASES[*]}\"":
        "Each phase must come later in the fixed order than the one before it, so phases can't be repeated or run backwards.",
    "source \"$CONFIG_FILE\"":
        "Runs the config file in this shell, so the settings in it replace the defaults above.",
    "[[ -z \"${CELL_PREP_STEPS[*]+x}\" ]] || warn":
        "`${VAR+x}` gives `x` only if the variable is set at all; so this warns when an old config still sets the setting that is no longer used.",
    "CONFIG_FILE=\"$(cd \"$(dirname \"$CONFIG_FILE\")\" && pwd)/$(basename \"$CONFIG_FILE\")\"":
        "Turns the config path into a full path (its folder's real path plus its name), so a background copy started elsewhere still finds it.",
    "[[ \"$RA_SQL_CONNECT\" == [!/]*/?* ]] || return 0":
        "Only checks when the connect string looks like `user/password...` (something before a `/` and something after it).",
    "mode=\"$(stat -c %a \"$CONFIG_FILE\" 2>/dev/null)\" || return 0":
        "The file's permissions as an octal number, e.g. `644`.",
    "if (( (8#$mode & 8#077) != 0 )); then":
        "`8#` reads the number as octal; `& 077` keeps the group and other permissions. Anything left means people other than the owner can read the file.",
    "RUN_ID=\"$(date +%Y%m%d_%H%M%S)\"":
        "A new run is named after the time it started, e.g. `20261201_183000`.",
    "[[ \"$(id -un)\" == \"$REQUIRED_USER\" ]] || die \"Run as $REQUIRED_USER (current: $(id -un)).\"":
        "Stops unless the script runs as the required user (root by default).",
    "status_is_live \"$status\" || { echo \"$status\"; return 0; }":
        "If the status doesn't say running or `pre-precheck`, it is final: print it as it is.",
    "status_is_live() { [[ \"$1\" == *running* || \"$1\" == *pre-precheck* ]]; }":
        "True for a status that means the run's process is still at work: `running ...`, or `pre-precheck: ...` (the precheck phase has started but Oracle's precheck hasn't yet).",
    "if [[ \"${BG_PHASES[0]}\" == precheck ]]; then":
        "A detached precheck: its status says `pre-precheck`, not running, until Oracle's precheck really starts.",
    "pid_is_ours \"$pid\" && { echo \"$status\"; return 0; }":
        "If the run's own process (or its long command) is still alive, \"running\" is true.",
    "echo \"failed: the run's process is gone (last status: $status)\"":
        "The status says running but no process is left: the run died without updating it.",
    "dir=\"$(ls -1d \"${WORK_DIR}\"/*/ 2>/dev/null | sort | tail -1 || true)\"":
        "With no run id given, takes the newest run folder: the names are dates, so sorting puts the newest last.",
    "dir=\"${dir%/}\"":
        "Cuts the trailing `/` that `ls -d .../*/` adds.",
    "[[ -s \"${dir}/phases_done\" ]] && echo \"Done:    $(paste -sd' ' \"${dir}/phases_done\")\"":
        "If phases_done isn't empty, prints its lines joined on one line with spaces.",
    "tail -n 15 \"$log\" 2>/dev/null | sed 's/^/  /'":
        "The last 15 lines of the log, each indented by two spaces.",
    "grep -E \"$2\" <<<\"$1\" > \"$3\" || true":
        "Saves the summary lines that match the pattern (e.g. `[FAIL]`) to the first file. `|| true`: no match is not an error.",
    "sed -E \"s/.*${2}[[:space:]]*//; s/[[:space:]]+$//\" \"$3\" | LC_ALL=C sort -u > \"$4\"":
        "Makes the names list: cuts everything up to and including the tag from each line, trims trailing spaces, and sorts with repeats removed. "
        "`LC_ALL=C` sorts byte by byte, the same on every machine, so `comm` below can compare the lists.",
    "LC_ALL=C comm -13 \"$1\" \"$2\" | while IFS= read -r name; do warn \"  new $3 since before patching: $name\"; done":
        "`comm -13` prints the lines only in the second (after) list: items that are new since before patching.",
    "LC_ALL=C comm -23 \"$1\" \"$2\" | while IFS= read -r name; do info \"  $3 resolved by patching: $name\"; done":
        "`comm -23` prints the lines only in the first (before) list: items patching resolved.",
    "if [[ \" ${PRECHECK_ARGS[*]-} \" == *\"{sr_number}\"* ]]; then":
        "Joins the precheck arguments into one string and asks whether `{sr_number}` appears anywhere in it.",
    "[[ \"$sr\" =~ ^[A-Za-z0-9-]+$ ]] || die \"Unexpected SR_NUMBER in $conf: $sr\"":
        "The SR number may only hold letters, digits and dashes, since it goes on a command line.",
    "for a in ${PRECHECK_ARGS[@]+\"${PRECHECK_ARGS[@]}\"}; do":
        "Goes through each precheck argument. The `${X[@]+...}` form expands to nothing when the list is empty, which avoids an error under `set -u`.",
    "a=\"${a//\\{patch_conf\\}/$conf}\"":
        "Replaces every `{patch_conf}` in the argument with the conf file's path (`//` replaces all matches; the braces are escaped).",
    "a=\"${a//\\{sr_number\\}/$sr}\"":
        "Replaces every `{sr_number}` with the SR number.",
    "args+=(${PRECHECK_EVENT_ARGS[@]+\"${PRECHECK_EVENT_ARGS[@]}\"})":
        "On a real run, adds the extra precheck arguments (`-recheck_all` by default) to the end.",
    "local cwd=\"${PRECHECK_CWD:-$(dirname \"$PRECHECK_SCRIPT\")}\" cmd=\"./$(basename \"$PRECHECK_SCRIPT\")\"":
        "Runs in `PRECHECK_CWD` if set, otherwise in the script's own folder as `./precheck`.",
    "DETACHED_QUIET=1 DETACHED_FRESH=1 run_detached \"precheck ($label)\" \"$cwd\" \"$out_file\" \\":
        "Runs the precheck in its own screen session and waits for it. The two settings in front apply to this call only: "
        "show less output, and never reuse an old result.",
    "(( rc < 128 )) || die \"Precheck was killed by a signal":
        "An exit code of 128 or more means the precheck was killed by a signal (128 + its number), so its output may be cut short.",
    "plain=\"$(sed 's/\\x1b\\[[0-9;]*m//g' \"$out_file\")\"":
        "The output with its colour codes removed (`ESC[...m` sequences), so patterns like `[FAIL]` match.",
    "summary=\"$(awk -v h=\"$PRECHECK_SUMMARY_HEADER\" 'index($0, h) { buf = \"\"; next } { buf = buf $0 \"\\n\" } END { printf \"%s\", buf }' <<<\"$plain\")\"":
        "Keeps only what comes after the last summary header: each header line empties awk's buffer, every other line is added, and the buffer is printed at the end.",
    "while read -r tag name; do":
        "Reads each item as two parts: the first word (FAIL or WARN) into `tag`, the rest of the line into `name`.",
    "if [[ \"$tag\" == WARN ]] && (( ! PRECHECK_FAIL_ON_WARN )); then":
        "A warning only counts as blocking if `PRECHECK_FAIL_ON_WARN` is set; otherwise it is shown and counted, then skipped.",
    "if [[ \"$name\" == *\"$waiver\"* ]]; then":
        "The item is waived if its name contains the waiver text.",
    "continue 2":
        "Skips to the next item of the outer loop (2 loops up), so a waived item isn't also counted as blocking.",
    "done < <(sed 's/^/FAIL /' \"${out_dir}/failure_names.txt\"; sed 's/^/WARN /' \"${out_dir}/warning_names.txt\")":
        "Feeds the loop every failure name with `FAIL ` in front, then every warning with `WARN ` in front.",
    "(( have_summary )) || die \"Precheck exited with code $rc and printed no summary. See $out_file\"":
        "A non-zero exit is accepted only when there was a summary to check; with none, there's no way to tell what went wrong.",
    "| sha256sum | cut -d' ' -f1":
        "Makes a SHA-256 checksum of the failure and warning names plus the staged archive's checksum; `cut` keeps just the checksum. "
        "If any of them change, the fingerprint changes and the approval no longer matches.",
    "staged_value() { { sed -n \"s/^$1=//p\" \"$STAGED_RECORD\" 2>/dev/null || true; } | head -1; }":
        "`staged_value KEY` prints the value of the first `KEY=value` line of the staged record: `sed -n 's/^KEY=//p'` prints only lines it changed, with `KEY=` removed.",
}


NOTES["zdlra_patch.sh"].update({
    "[[ -t 0 ]] || die \"Precheck approval needs an interactive terminal.\"":
        "`-t 0` is true when the script's input is a terminal (someone at a keyboard). Without one, nobody can type APPROVE.",
    "[[ -f \"${dir}/failure_names.txt\" ]] && fails=$(wc -l < \"${dir}/failure_names.txt\")":
        "Counts the failure names (one per line). Reading the file with `<` makes `wc` print just the number, without the file name.",
    "} >&2":
        "Everything printed inside the `{ ... }` above goes to the error stream, so it shows on screen even when normal output is captured.",
    "[[ \"$reply\" == \"APPROVE\" ]] || die \"Precheck not approved.\"":
        "Only the exact word APPROVE goes on; anything else stops the script.",
    "local approver=\"${SUDO_USER:-$(logname 2>/dev/null || id -un)}\"":
        "Who approved: the user who ran sudo if there is one, else the login name, else the current user.",
    "echo \"approved_epoch=$(date +%s)\"":
        "The approval time as seconds since 1970, so its age is easy to work out later.",
    "echo \"precheck_dry_run=$(sed -n 's/^dry_run=//p' \"${RUN_DIR}/precheck_passed\" 2>/dev/null)\"":
        "Copies the `dry_run=` value the precheck recorded (1 or 0) into the approval.",
    "if (( ! DRY_RUN )) && [[ \"$(sed -n 's/^precheck_dry_run=//p' \"$f\")\" == 1 ]]; then":
        "A real run refuses an approval of a dry-run precheck (a dry precheck ran without the real-run arguments).",
    "age=$(( $(date +%s) - epoch ))":
        "How old the approval is, in seconds: now minus the approval time.",
    "max=$(( PRECHECK_APPROVAL_MAX_AGE_HOURS * 3600 ))":
        "The age limit in seconds (hours times 3600).",
    "(( age <= max )) || die \"Precheck approval is $(( age / 3600 ))h old":
        "Stops if the approval is older than the limit; the message shows its age in whole hours.",
    "[[ \"$fp\" == \"$(precheck_fingerprint)\" ]] || die":
        "Works out the fingerprint again now; if it differs from the approved one, the precheck results or the staged archive changed.",
    "sql_ready() { [[ -n \"$RA_SQL_CONNECT\" && \"$RA_SQL_CONNECT\" != *\"<password>\"* ]]; }":
        "SQL can be used when the connect string is set and isn't still the `<password>` example.",
    "line=\"$(ps -eo pid=,args= 2>/dev/null | awk '$2 ~ /^ora_pmon_/ { print $1, $2; exit }' || true)\"":
        "Finds the running database: lists every process as `pid command`, and awk prints the first whose command starts `ora_pmon_` "
        "(every Oracle instance has one, named `ora_pmon_<SID>`).",
    "[[ -n \"$sid\" ]] || sid=\"${line##*ora_pmon_}\"":
        "If no SID is set, takes it from that process name: `##*ora_pmon_` cuts everything up to and including `ora_pmon_`, leaving the SID.",
    "exe=\"$(readlink \"/proc/${line%% *}/exe\" 2>/dev/null || true)\"":
        "The program file that process runs: `${line%% *}` keeps the pid (everything before the first space), and `/proc/<pid>/exe` links to the program.",
    "[[ \"$exe\" != */bin/oracle ]] || home=\"${exe%/bin/oracle}\"":
        "If the program is `.../bin/oracle`, the Oracle home is that path with `/bin/oracle` cut off the end.",
    "export ORACLE_HOME=\"$home\" PATH=\"${home}/bin:${PATH}\" LD_LIBRARY_PATH=\"${home}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}\"":
        "Sets up the Oracle environment: its bin folder first on the PATH, its lib folder for libraries. `${X:+:$X}` adds `:` and the old value only if there was one.",
    "out=\"$(sql_env_set; \"$SQLPLUS\" -S -L /nolog <<EOF":
        "Runs sqlplus silently (`-S`), trying the login once (`-L`), not logged in yet (`/nolog`). The lines up to `EOF` are its input; the result goes into `out`.",
    "whenever sqlerror exit failure":
        "Makes sqlplus exit with a failure code on any SQL error, so the script can tell it failed.",
    "connect $RA_SQL_CONNECT":
        "Logs in inside sqlplus, so the password never shows on a command line (where `ps` could see it).",
    "set heading off feedback off pagesize 0 linesize 400 trimspool on verify off":
        "Plain output: no column headings, no \"n rows selected\", no page breaks, long lines, no trailing spaces. Just the values.",
    ")\" || { err \"SQL failed: $1\"; printf '%s\\n' \"$out\" | sed 's/^/  /' >&2; return 1; }":
        "If sqlplus failed, logs the SQL and its output (indented) and returns failure.",
    "if grep -qE '^(ORA|SP2)-[0-9]+' <<<\"$out\"; then":
        "Also treats any `ORA-` or `SP2-` error code in the output as a failure, even if sqlplus exited 0.",
    "sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//; /^$/d' <<<\"$out\"":
        "Prints the result rows with spaces trimmed from both ends and empty lines removed.",
    "[[ \"$n\" =~ ^[0-9]+$ ]] || { err \"Expected a number from: $1 (got: $n)\"; return 1; }":
        "The query must return just a whole number.",
    "if grep -qiE '^[[:space:]]*(begin|declare)([[:space:]]|$)' <<<\"$stmt\" && [[ \"$stmt\" != */ ]]; then":
        "A PL/SQL block (starting with begin or declare) needs a `/` on its own line to run in sqlplus. If it has none...",
    "stmt+=$'\\n/'":
        "...adds a newline and `/`. `$'...'` lets `\\n` mean a real newline.",
    "[[ -n \"${!v}\" ]] || missing+=(\"$v\")":
        "`${!v}` is the value of the variable whose NAME is in `v`. So this adds each setting's name to the list if that setting is empty.",
    "echo \"${missing[*]-}\"":
        "Prints the missing names separated by spaces; the `-` avoids an error if the list is empty.",
    "while IFS= read -r line; do info \"    $line\"; done <<<\"${servers:-(no replication servers)}\"":
        "Logs each row indented; if there were none, logs \"(no replication servers)\" instead.",
    "info \"Replication servers to pause (running, upstream or paired): $(tr '\\n' ' ' <<<\"${servers:-none}\")\"":
        "The server names on one line (`tr` turns newlines into spaces), or `none`.",
    "local label=\"$1\" query=\"$2\" list=\"${3:-}\" n waited=0 limit=$(( QUIESCE_TIMEOUT_MINUTES * 60 ))":
        "The time limit in seconds; `${3:-}` makes the third argument optional.",
    "while :; do":
        "Loops forever (`:` always succeeds); the `return` and `die` inside are the ways out.",
    "if (( waited >= limit )); then":
        "Waited the whole time limit and still not 0: list what is running and stop.",
    "free_gb=$(df -BG --output=avail \"$WORK_DIR\" | tail -1 | tr -dc '0-9')":
        "Free space of the work folder's file system in whole GB: `df` prints a header then e.g. `120G`; `tail -1` takes the number line, `tr -dc '0-9'` keeps only digits.",
    "if ! phase_done ra_update; then":
        "Until ra_update has run, Oracle's precheck resets the pre-install, so ra_preinstall must run again after it.",
    "echo \"dry_run=$DRY_RUN\" > \"${RUN_DIR}/precheck_passed\"":
        "Marks the precheck as passed, noting whether it was a dry run (1) or real (0).",
    "if (( ! DRY_RUN )) && [[ -f \"${RUN_DIR}/resumed_at\" ]]; then":
        "On a real run, if this run had already resumed, forget that, since quiesce pauses replication again.",
    "if (( DRY_RUN || QUIESCE_ALLOW_UNCONFIGURED )); then":
        "A dry run, or a site that allows patching without quiesce, only warns and skips it; a real run otherwise stops.",
    "local name_re='^[A-Za-z0-9_.$#-]+$'    # in a variable: inside [[ =~ ]] bash would expand $#":
        "The allowed characters for a server name, kept in a variable: written straight into `[[ =~ ]]`, bash would read `$#` as the argument count.",
    "[[ \"$server\" =~ $name_re ]] || die \"Unexpected replication server name: $server\"":
        "The name must match that pattern, since it is put into the pause SQL. Note the pattern is unquoted: quoted, it would be matched as plain text.",
    "if grep -qxsF \"$server\" \"$confirmed\"; then":
        "This server is already in the confirmed-paused list from an earlier attempt: don't pause it twice.",
    "if (( ! DRY_RUN )) && ! grep -qxF \"$server\" \"$paused\"; then echo \"$server\" >> \"$paused\"; fi":
        "Lists the server as paused BEFORE pausing it, so if the script dies mid-way, resume still knows to resume it.",
    "if ! sql_exec \"${REPLICATION_PAUSE_SQL//\\{server\\}/$server}\"; then":
        "Runs the pause SQL with every `{server}` replaced by this server's name. If it fails...",
    "{ grep -vxF \"$server\" \"$paused\" || true; } > \"${paused}.tmp\" && mv -f \"${paused}.tmp\" \"$paused\"":
        "Takes the server off the list: copies the file without its line, then moves the copy over the original.",
    "(( DRY_RUN )) || echo \"$server\" >> \"$confirmed\"":
        "On a real run, records the server as confirmed paused.",
    "done <<<\"$servers\"":
        "Feeds the loop the list of servers, one per line.",
    "if (( SKIP_BACKUP_WAIT || ! QUIESCE_WAIT_FOR_BACKUPS )); then":
        "When told not to wait for incoming backups, only count them and warn.",
    "n=\"$(sql_count \"$ACTIVE_BACKUPS_SQL\")\" || n=\"?\"":
        "The count of incoming backups, or `?` if it couldn't be read.",
    "(( DRY_RUN )) || date '+%F %T' > \"${RUN_DIR}/resumed_at\"":
        "On a real run, records the time now; verify later looks for backups since this moment.",
    "if [[ ! -s \"$paused\" ]]; then":
        "The paused list is missing or empty (`-s` means exists and not empty).",
    "mapfile -t servers < \"$paused\"":
        "Reads every line of the paused list into the array `servers` (`-t` drops the newlines). Reading it all first lets the loop edit the file safely.",
    "sql_exec \"${REPLICATION_RESUME_SQL//\\{server\\}/$server}\" || die":
        "Runs the resume SQL with `{server}` replaced by this server's name.",
    "echo \"$server\" >> \"${paused%.txt}_resumed.txt\"":
        "Adds the server to `replication_paused_resumed.txt` (`${paused%.txt}` cuts `.txt` off the name first).",
    "\"$RACLI\" version          > \"${snap}/racli_version.txt\"  2>&1 || true":
        "Saves racli's version output and errors to the snapshot; `|| true` keeps going even if racli fails.",
    "ra_gold_image_names() { staged_value ra_gold_images | tr ',' '\\n' | sed 's#.*/##' | sed '/^$/d'; }":
        "The gold image names from the staged record: the comma list split onto lines, each cut to its file name (everything up to the last `/` removed), empty lines dropped.",
    "[[ -f \"${RA_GOLD_IMAGES_PATH%/}/$name\" ]] || echo \"$name\"":
        "Prints the name if that gold image isn't in the folder. `%/` removes a trailing slash from the folder so the path has one.",
    "a=\"${a//\\{ra_release\\}/$rel}\"":
        "Replaces every `{ra_release}` in the argument with the software zip's path.",
    "printf '%s\\n' \"${a//\\{gold_images_path\\}/$RA_GOLD_IMAGES_PATH}\"":
        "Prints the argument with `{gold_images_path}` filled in, one per line, so the caller can read them into an array with mapfile.",
    "names=\"$(ra_gold_image_names | paste -sd' ')\"":
        "All the gold image names on one line, separated by spaces.",
    "sed -n \"s/^$1=//p\" \"$conf\" | head -1 | tr -d '\\r' | sed -E \"s/^[\\\"']//; s/[\\\"']$//; s/[[:space:]]+$//\"":
        "`conf_value KEY` prints KEY's value from the conf file: the first `KEY=` line, with Windows line ends, surrounding quotes and trailing spaces removed.",
})


NOTES["zdlra_patch.sh"].update({
    "local name=\"$1\" warn_min=\"$2\" success=\"$3\"; shift 3":
        "Names the first three arguments, then `shift 3` drops them so `\"$@\"` is just racli's own arguments.",
    "if ! grep -qF \"$success\" \"$log\"; then":
        "Exit code 0 isn't enough: racli must also have written its success line to the log.",
    "mapfile -t args < <(ra_args \"${RA_PREINSTALL_ARGS[@]}\")":
        "Fills in the placeholders of each racli argument (ra_args prints one per line) and reads them back into the array `args`.",
    "pending_result \"${RUN_DIR}/ra_preinstall.log\" || [[ -f \"$rel\" ]] || die":
        "Reads as: unless an earlier attempt's result is waiting, the software zip must exist.",
    "if ! pending_result \"${RUN_DIR}/ra_preinstall.log\"; then":
        "Only when starting fresh (no earlier result waiting): ask first, and mark the start time.",
    "failed=\"$(grep -E \"$RA_PREINSTALL_FAIL_RE\" \"$log\" | head -20 || true)\"":
        "Up to 20 log lines that match the failure pattern (e.g. `CHECK: ... FAIL`).",
    "if [[ -n \"$RA_PREINSTALL_DONE_FILE\" && ! \"$RA_PREINSTALL_DONE_FILE\" -nt \"$marker\" ]]; then":
        "racli writes a done file when the pre-install passes. If it isn't newer (`-nt`) than the start marker, this attempt didn't write it.",
    "pending_result \"${RUN_DIR}/ra_update.log\" || confirm":
        "Asks first, unless an earlier attempt's result is waiting to be picked up.",
    "printf '%s\\n' \"$ver\" >> \"$LOG_FILE\"":
        "Adds the racli version output to the run's log.",
    "zip=\"$(sed -n \"s/^unpacked=${var}:\\([^:]*\\):.*/\\1/p\" \"$STAGED_RECORD\" 2>/dev/null | head -1)\"":
        "From the staged record line `unpacked=FILES_CELL:<zip>:...`, takes the zip name between the first two colons.",
    "top=\"$(unzip -Z1 \"$zip\" 2>/dev/null | sed 's#^\\./##; s#/.*##' | grep -v '^$' | sort -u)\"":
        "Lists the zip's paths, cuts each to its first folder, one of each. A patch zip has one top folder: the one staging unzipped.",
    "[[ -n \"$top\" && \"$(wc -l <<<\"$top\")\" -eq 1 ]] || {":
        "There must be exactly one top folder; otherwise it can't tell which folder is the patch.",
    "echo \"$zip ${tmp_dir}/${top}\"":
        "Prints the zip and the unzipped patch folder, separated by a space; callers split them with `${loc%% *}` and `${loc#* }`.",
    "info \"Cell patch:   ${loc#* } (from $(basename \"${loc%% *}\"))\"":
        "`${loc#* }` is the folder (after the first space), `${loc%% *}` the zip (before it).",
    "cell_versions() { \"$DCLI\" -g \"$CELL_GROUP_FILE\" -l root 'imageinfo -ver' 2>&1; }":
        "Asks every cell in the group file its image version as root; each line comes back as `cell: version`.",
    "if command -v \"$DCLI\" >/dev/null 2>&1 && [[ -s \"$CELL_GROUP_FILE\" ]]; then":
        "Only if dcli is installed (`command -v` finds it) and the cell group file isn't empty.",
    "screen_session_exists() { \"$SCREEN\" -ls 2>/dev/null | grep -q \"[0-9]\\.${1}[[:space:]]\"; }":
        "True if `screen -ls` lists a session with this name (lines look like `12345.name  (Detached)`).",
    "DETACHED_WRAPPER='trap \"\" INT QUIT TSTP HUP; echo $$ > \"$1\"; cd \"$2\" || { echo 97 > \"$0\"; exit 97; }; l=$3; shift 3; \"$@\" >> \"$l\" 2>&1; echo $? > \"$0\"; \"$ZDLRA_SCREEN\" -S \"$STY\" -X quit >/dev/null 2>&1'":
        "The small script screen runs for a long command. It ignores Ctrl-C and hang-ups (so a stray key or lost ssh can't kill patchmgr), saves its pid, "
        "moves into the folder (exit code 97 if it can't), runs the command adding all output to the log, saves the exit code to the `.rc` file, "
        "then closes its own screen session (`$STY` is the session's name).",
    "pid_is_ours \"$pid\" && { echo \"pid $pid\"; return 0; }":
        "Reports the command as running only if that pid is still alive and is one of ours.",
    "[[ -z \"$DETACHED_WHAT\" || -n \"$DETACHED_PID\" ]] || DETACHED_PID=\"$(cat \"$(detached_pidfile)\" 2>/dev/null || true)\"":
        "If a command was started but its pid isn't known yet, reads it from the pid file.",
    "[[ -n \"$DETACHED_PID\" ]] && kill -0 \"$DETACHED_PID\" 2>/dev/null || return 1":
        "Nothing to leave running unless that process is still alive.",
    "echo \"$DETACHED_PID\" > \"$LOCK_FILE\"":
        "Hands the lock to the still-running command, so no other run starts while it works.",
    "pending_result() { [[ -s \"${1}.rc\" ]]; }":
        "True when a command finished and left an exit code (`<log>.rc`) that nobody has used yet.",
    "collect_result() { [[ ! -f \"${1}.rc\" ]] || mv -f -- \"${1}.rc\" \"${1}.rc.collected\"; }":
        "Marks a result as used by renaming its `.rc` file, so a later run starts the command fresh instead of reusing it.",
    "if (( ! DETACHED_FRESH )) && pending_result \"$log\"; then":
        "An earlier attempt already finished this command: use its exit code instead of running it again.",
    "DETACHED_RC=\"$(tr -dc '0-9' < \"$rcfile\")\"":
        "The saved exit code, digits only.",
    "[[ ! -s \"$log\" ]] || mv -f -- \"$log\" \"${log}.$(date +%Y%m%d_%H%M%S)\"":
        "Keeps an old log by renaming it with the time added, so the new run starts a clean one.",
    ": > \"$log\"":
        "Creates the log empty (`:` does nothing; `>` creates or empties the file).",
    "base=\"${log#\"${RUN_DIR}/\"}\"; base=\"${base%.log}\"":
        "The log's path inside the run folder, without `.log`, e.g. `precheck_before/output.txt` becomes part of the session name.",
    "session=\"zdlra_${RUN_ID}_$(tr -c 'A-Za-z0-9_\\n-' '_' <<<\"$base\")_$(date +%H%M%S)\"":
        "The screen session's name: run id, the log name with odd characters turned into `_` (`tr -c` changes every character NOT in the list), and the time.",
    "trap detached_on_signal INT TERM HUP":
        "While the command runs, Ctrl-C or a hang-up stops only this script, and leaves the command running in screen.",
    "if ! ZDLRA_SCREEN=\"$SCREEN\" \"$SCREEN\" -dmS \"$session\" bash -c \"$DETACHED_WRAPPER\" \\":
        "Starts a new detached screen session (`-d -m`, named with `-S`) running the wrapper script with bash. The next line passes its arguments: "
        "rc file (`$0`), pid file, folder, log, then the command.",
    "while [[ ! -s \"$pidfile\" && ! -s \"$rcfile\" ]]; do":
        "Waits for the wrapper to write its pid (or, for a very quick command, its exit code).",
    "if ! screen_session_exists \"$session\" && (( waited >= 10 )); then break; fi":
        "Gives up after 10 seconds if the screen session has disappeared.",
    "\"$SCREEN\" -S \"$session\" -X screen -t log tail -n +1 -F \"$log\" >/dev/null 2>&1 \\":
        "Adds a second window to the session that follows the log, so `screen -r` shows the output live.",
    "(( total > shown )) && sed -n \"$(( shown + 1 )),${total}p\" \"$log\" >&2":
        "Prints only the log lines added since the last look (from line shown+1 to the last).",
    "if ! kill -0 \"$DETACHED_PID\" 2>/dev/null; then":
        "The command's process is gone but there's no exit code yet: wait 2 seconds for it, else it was killed.",
    "if (( ! warned && $(date +%s) - start > warn_min * 60 )); then":
        "Warns once when the command has run longer than its warning time. It never stops it.",
    "while screen_session_exists \"$session\" && (( closing < 30 )); do sleep 1; closing=$((closing + 1)); done":
        "Waits up to 30 seconds for the screen session to close by itself.",
    "if (( DETACHED_RC == 97 )); then":
        "97 is the wrapper's code for \"could not cd into the folder\".",
    "awk -v pc=\"$1\" '{":
        "Looks through the process list for any long command (this line to the closing `}'`): a patchmgr working on cells, switches or db nodes, "
        "a racli preinstall/alter/update, or the precheck script (passed in as `pc`). It prints the first such process and stops.",
    "if ($i ~ /(^|\\/)patchmgr$/ && $0 ~ / (-cells|--roceswitches|-dbnodes) /) { print; exit }":
        "A word that is `patchmgr` (or ends in `/patchmgr`), on a line that also has `-cells`, `--roceswitches` or `-dbnodes`.",
    "if ($i ~ /(^|\\/)racli$/ && ($(i+1) \" \" $(i+2)) ~ /^(run preinstall|alter appliance|update appliance)/) { print; exit }":
        "A racli whose next two words are one of the long steps.",
    "if (pc != \"\" && substr($i, length($i) - length(pc)) == \"/\" pc) { print; exit }":
        "A word that ends in `/<precheck name>`.",
    "[[ -n \"$line\" ]] && { echo \"pid ${line# }\"; return 0; }":
        "Found one: prints `pid` and the line (with a leading space removed).",
    "case \"$1\" in ra_*|quiesce|cells|switches|admin_switches) return 0 ;; esac":
        "The phases that change the appliance need an approved precheck.",
    "phase_needs_approval \"$1\" && [[ \"$1\" != quiesce && -f \"${RUN_DIR}/resumed_at\" ]] || return 0":
        "Only refuses a patching phase (not quiesce) once resume has run; otherwise returns at once.",
    "step_done() { [[ -f \"${RUN_DIR}/steps_done\" ]] && grep -qxF \"$1\" \"${RUN_DIR}/steps_done\"; }":
        "True when this step is listed in the run's steps_done file.",
    "patchmgr_attempt \"$@\" || die \"$PATCHMGR_PROBLEM\"":
        "Runs the patchmgr step and stops with its problem if it failed.",
    "[[ \"$prefix\" == *switches ]] && warn_min=\"$SWITCH_PATCH_WARN_MINUTES\"":
        "Switch steps use their own warning time.",
    "failed=\"$(grep -E 'FAILED' \"$log\" | head -10 || true)\"":
        "Up to 10 log lines saying FAILED.",
    "if ! { grep -q 'SUCCESS: Completed run of command' \"$log\" && grep -q 'Exit status:0' \"$log\"; }; then":
        "Fails unless the log has both patchmgr's success line and `Exit status:0`.",
    "[[ \"$name\" == patch || \"$name\" == upgrade ]] || collect_result \"$log\"":
        "A check step's result is used now; a patch or upgrade result is kept until it is recorded as done.",
    "[[ \"$line\" =~ ^[[:space:]]*([A-Za-z0-9._-]+):[[:space:]]*([0-9][0-9.]*)[[:space:]]*$ ]] || continue":
        "Only lines shaped `cell: version`; the two parts in brackets are captured into `BASH_REMATCH[1]` and `[2]`.",
    "cell=\"${BASH_REMATCH[1]}\"; ver=\"${BASH_REMATCH[2]}\"; seen+=\"$cell \"":
        "The cell and its version from that match; the cell is added to the list of cells seen.",
    "[[ \"$seen\" == *\" $cell \"* ]] && continue":
        "This cell reported a version already. The spaces around the name stop `cel1` matching inside `cel10`.",
    "done < <(sed -e 's/\\r$//' -e 's/[[:space:]]*$//' -e '/^[[:space:]]*$/d' \"$CELL_GROUP_FILE\")":
        "Feeds the loop the cell group file with Windows line ends, trailing spaces and empty lines removed.",
    "ver=\"$(sed -nE \"s/^[[:space:]]*${cell//./[.]}:[[:space:]]*([0-9][0-9.]*)[[:space:]]*$/\\1/p\" <<<\"$text\" | head -1 || true)\"":
        "This cell's version from dcli's output. `${cell//./[.]}` turns each dot of the name into `[.]`, so a dot only matches a dot in the regex.",
    "[[ -n \"$ver\" ]] || return 2":
        "A cell with no version: return 2 (can't tell).",
    "esc=\"$(sed 's/[][\\.*^$()+?{}|/]/\\\\&/g' <<<\"$1\")\"":
        "Puts a backslash before every character that means something in a regex, so the version is matched as plain text.",
    "grep -Eq \"(^|[^0-9A-Za-z.])${esc}([^0-9A-Za-z.]|$)\" <<<\"$2\"":
        "True if the version appears as a whole version: not right after or before another digit, letter or dot. So `10.2` is not found inside `10.25`.",
    "text=\"$(switch_version \"$sw\")\" || return 2":
        "A switch that doesn't answer: return 2 (can't tell).",
    "0) return 1 ;;":
        "0 means everything is already on target: no need to patch.",
    "2) if [[ -f \"$2\" ]]; then":
        "2 means a version can't be read. If an earlier attempt left a log, stop instead of patching blind.",
    "if DETACHED_FRESH=1 patchmgr_attempt cells \"$dir\" \"$name\" -cells \"$CELL_GROUP_FILE\" \"$CELL_PREREQ_STEP\"; then":
        "Runs patchmgr's prereq check, always fresh. If it passes, the cells are ready.",
})


NOTES["zdlra_patch.sh"].update({
    "DETACHED_FRESH=1 run_patchmgr cells \"$dir\" \"${step#-}\" -cells \"$CELL_GROUP_FILE\" \"$step\"":
        "Runs each recovery step (`-reset_force`, `-cleanup`); `${step#-}` drops the leading dash for the log's name.",
    "DETACHED_FRESH=1 patchmgr_attempt cells \"$dir\" \"${name}2\" -cells \"$CELL_GROUP_FILE\" \"$CELL_PREREQ_STEP\" \\":
        "Runs the prereq check a second time (its log gets `2` added). If it fails again, the next line stops for review.",
    "loc=\"$(cell_patch_location)\" || die \"Cell patch: $loc\"":
        "Finds the cell patch; on failure the function printed the reason, which is in `loc`.",
    "dir=\"${loc#* }\"":
        "The patch folder: the part of `loc` after the first space.",
    "elif ! pending_result \"$patch_log\" && { on=0; cells_on_target \"$target\" || on=$?; ! must_patch \"$on\" \"$patch_log\" \"patchmgr -patch\"; }; then":
        "Skips patching when no earlier result is waiting and every cell is already on target. `cells_on_target` returns 0, 1 or 2; "
        "`|| on=$?` keeps that number, and `must_patch` turns it into patch or don't patch (stopping on 2 after an earlier attempt).",
    "if ! pending_result \"$patch_log\"; then":
        "For a new patch only (not picking up a finished one): run the prereq check and ask first.",
    "run_patchmgr cells \"$dir\" patch -cells \"$CELL_GROUP_FILE\" -patch ${CELL_PATCH_EXTRA_ARGS[@]+\"${CELL_PATCH_EXTRA_ARGS[@]}\"}":
        "Runs `./patchmgr -cells <group file> -patch` plus any extra arguments (none by default). The cells reboot.",
    "sed -n '/Current image version on cell(s) is:/,/For details/p' \"${RUN_DIR}/cells_patch.log\" | sed -E 's/^.*:INFO *: *//' \\":
        "Prints the part of patchmgr's log from \"Current image version on cell(s) is:\" to \"For details\", with the log prefix removed; "
        "the next line keeps only `cell: version` lines. This is just shown; imageinfo below decides.",
    "switch_type() { conf_value SWITCH_TYPE | tr '[:upper:]' '[:lower:]'; }":
        "The conf file's SWITCH_TYPE in lower case: `roce` or `ib`.",
    "for a in \"${SWITCH_VERSION_CMD[@]}\"; do cmd+=(\"${a//\\{switch\\}/$1}\"); done":
        "Builds the version command for this switch, replacing `{switch}` in each word with its name.",
    "\"${cmd[@]}\" 2>&1 < /dev/null":
        "Runs it with no input (so ssh never waits for a password) and errors added to the output.",
    "line=\"$(grep -iE 'nxos|version' <<<\"$1\" | head -1 || true)\"":
        "The line worth showing from a switch's output: the first that mentions NXOS or version (any case); failing that, the first line.",
    "elif ! pending_result \"${RUN_DIR}/switches_upgrade.log\" && { on=0; switches_on_target":
        "Skips the upgrade when no earlier result is waiting and every switch already shows the target (the same test as for the cells).",
    "for a in \"$@\"; do printf '%s\\n' \"${a//\\{group\\}/$ADMIN_SWITCH_GROUP_FILE}\"; done":
        "Prints each argument with `{group}` replaced by the admin switch group file, one per line.",
    "if (( DRY_RUN && ! ADMIN_SWITCH_ENABLED )); then":
        "A dry run with admin switches turned off still shows the placeholder commands.",
    "diff -ru \"${RUN_DIR}/snapshot_before\" \"$snap\" > \"${RUN_DIR}/snapshot.diff\" || true":
        "Saves the differences between the before and after snapshots. `diff` exits 1 when there are differences, so `|| true` keeps that from counting as an error.",
    "if [[ -z \"$3\" ]]; then":
        "Works out the row's result: no version is UNREAD, no target is NO TARGET, on target is OK, off target is CHECK for a soft row or MISMATCH otherwise.",
    "VERSION_ROWS+=(\"$(printf '%-9s %-20s %-34s %-24s %s' \"$1\" \"$2\" \"${3:-?}\" \"${4:-<not set>}\" \"$result\")\")":
        "Adds a fixed-width row to the table: each `%-Ns` pads a column to N characters.",
    "ver=\"$(sed -nE \"s/^[[:space:]]*${name//./[.]}:[[:space:]]*([0-9][0-9.]*)[[:space:]]*$/\\1/p\" <<<\"$text\" | head -1 || true)\"":
        "This host's version from dcli's `name: version` output (dots in the name escaped so they only match dots).",
    "line=\"$(grep -F -- \"${target:-@@none@@}\" <<<\"$text\" | head -1 || true)\"":
        "The racli version line that shows the target. With no target, `@@none@@` is searched, which matches nothing.",
    "IFS=',' read -r -a names <<<\"$(staged_value component_COMPUTE_NODE | tr -d ' ')\"":
        "Splits the staged record's comma-separated compute nodes into the array `names` (`IFS=','` makes the comma the separator, `-a` reads into an array).",
    "text=\"$(\"$DCLI\" -l root -c \"$(IFS=,; echo \"${names[*]}\")\" 'imageinfo -ver' 2>&1 || true)\"":
        "Asks every compute node its version at once; `${names[*]}` with `IFS=,` joins the names with commas, as `dcli -c` wants.",
    "[[ ! -f \"${RUN_DIR}/expect_compute\" ]] || mode=\"\"":
        "If this run upgraded the compute nodes, being off target is a MISMATCH, not just a CHECK.",
    "! phase_done cells || mode=\"\"":
        "If this run patched the cells, an off-target cell is a MISMATCH.",
    "grep -qs . \"${RUN_DIR}\"/replication_paused*.txt":
        "True if any of the run's replication_paused files has at least one character: the run paused something.",
    "since=\"$(cat \"${RUN_DIR}/resumed_at\" 2>/dev/null || date '+%F %T')\"":
        "Counts from the time resume ran; if it hasn't, from now.",
    "since_sql=\"to_date('${since}', 'YYYY-MM-DD HH24:MI:SS')\"":
        "That time as an Oracle date, for the verify SQL's `{since}`.",
    "while (( ${#pending[@]} )); do":
        "Keeps going while some check hasn't seen anything arrive yet.",
    "if n=\"$(sql_count \"${q//\\{since\\}/$since_sql}\")\"; then":
        "Runs the check's count SQL with `{since}` filled in.",
    "pending=(${left[@]+\"${left[@]}\"})":
        "Only the checks still waiting go round again.",
    "paused=\"$(cat \"${RUN_DIR}\"/replication_paused*.txt 2>/dev/null | sort -u | paste -sd' ' || true)\"":
        "Every server this run paused (still paused or resumed since), each once, on one line.",
    "local args=(-c \"$CONFIG_FILE\" --run-id \"$RUN_ID\" --bg-child)":
        "The arguments for the background copy of this script: same config, same run, marked as the background child.",
    "command -v setsid >/dev/null 2>&1 && launcher=(setsid nohup)":
        "Uses `setsid` too when there is one, so the background copy is fully cut off from this terminal; `nohup` keeps it alive when you log out.",
    "ZDLRA_LOCK_FROM=$$ \"${launcher[@]}\" \"$SCRIPT_PATH\" \"${args[@]}\" \\":
        "Starts the copy in the background (`&` on the next line), output to background.out, no input. `ZDLRA_LOCK_FROM=$$` lets it take over this script's lock.",
    "local pid=$!":
        "`$!` is the pid of the background command just started.",
    "for q in \"${PHASES[@]}\"; do":
        "With `--continue`, drops the phases already done and keeps the rest.",
    "[[ \" ${PHASES[*]} \" == *\" precheck \"* ]] || split=1":
        "With `--background`: phases up to and including precheck run here (precheck needs you to approve); the rest go to the background. "
        "Without a precheck in the list, everything goes to the background.",
    "if phase_needs_approval \"$p\" && ! phase_still_skips \"$p\"; then require_approval; break; fi":
        "Checks the approval now, before going to the background, so a missing approval is reported here and not in a log.",
    "for p in ${fg_phases[@]+\"${fg_phases[@]}\"}; do":
        "Runs each phase meant for this terminal, in order.",
    "phase_needs_approval \"$p\" && require_approval":
        "A phase that changes the appliance needs a valid precheck approval.",
    "phase_is_guarded \"$p\" && refuse_if_running \"$p\"":
        "And it must not start while a long command (racli, patchmgr, precheck) is still running.",
    "\"phase_${p}\"":
        "Calls the phase's function by building its name: with `p=cells` this runs `phase_cells`.",
    "[[ \"$p\" != ra_* ]] || collect_result \"${RUN_DIR}/${p}.log\"":
        "After a racli phase is recorded as done, its result is marked as used.",
    "main \"$@\"":
        "Everything above only defines things; this line starts the script, passing it all the command-line arguments.",
})


NOTES["jump/zdlra_patch_run.sh"] = {
    "if [[ \"$p\" == postcheck || \"$p\" == resume || \"$p\" == report ]] && has_compute && (( ! compute_seen )); then":
        "True when the list reaches postcheck, resume or report, compute is somewhere in the list, but the loop hasn't passed it yet: so compute comes too late.",
    "usage() { awk 'NR > 2 && /^#/ { sub(/^# ?/, \"\"); print; next } NR > 2 { exit }' \"$0\"; }":
        "Prints the help from this script's opening comment: from line 3, each `#` line with the `# ` removed, stopping at the first non-comment line.",
    "[[ \"$ZDLRA\" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die \"Bad appliance name: $ZDLRA\"":
        "The appliance name must start with a letter or digit and hold only letters, digits, dots and dashes, since it goes into ssh and file names.",
    "[[ \"$PHASES\" =~ ^[a-z0-9_\\ ]+$ ]] || die \"Bad phase list: $PHASES\"":
        "The phase list may only hold lower-case letters, digits, `_` and spaces.",
    "[[ \" $PHASES \" != *\" precheck \"* ]] || die":
        "precheck must not be listed: this script always runs it first. Spaces are added around the list so whole words match.",
    "[[ \"$(grep -o '\\bcompute\\b' <<<\"$PHASES\" | wc -l)\" -le 1 ]] || die":
        "Counts how many times the word compute appears (`grep -o` prints each match on its own line); it may appear at most once.",
    "[[ \" $PHASES \" != *\" verify \"* || \"$(xargs <<<\"$PHASES\")\" == *verify ]] || die":
        "If verify is listed, it must be last (`xargs` trims the list's spaces so the end can be checked).",
    "(( (${#RESUME_RUN_ID} > 0) + (${#WATCH_RUN_ID} > 0) + (${#CONTINUE_RUN_ID} > 0) <= 1 )) \\":
        "Each comparison gives 1 when that option was given (its value isn't empty); adding them counts the options. At most one of --resume, --watch and --continue.",
    "NODE=\"${PATCH_NODE[$ZDLRA]:-}\"":
        "The patch node set for this appliance in the config (`PATCH_NODE` is a lookup table by appliance), or empty.",
    "NODE=\"$(awk -v z=\"$ZDLRA\" '$1 == z { print $2; exit }' \"$INVENTORY\")\"":
        "If not, looks the appliance up in the inventory file: the first line whose first word is the appliance gives the node (its second word).",
    "[[ -n \"$NODE\" ]] || die \"No node for $ZDLRA":
        "If still not found, stops. The appliance name is not a node, so it is never used as the host to ssh to.",
    "status_field() { awk -v k=\"$1:\" '$1 == k && !done { $1 = \"\"; sub(/^ +/, \"\"); print; done = 1 }'; }":
        "Picks one field from the patch script's `--status` output, e.g. `status_field Status`: prints the rest of the first line whose first word is `Status:`. "
        "It keeps reading to the end so the command feeding it isn't cut off.",
    "jobs_db() { echo \"${OEM_JOBS_DB[$ZDLRA]:-$ZDLRA}\"; }":
        "The appliance's db value for the OEM jobs script, from the `OEM_JOBS_DB` table; the appliance name if it isn't set.",
    "for a in \"$@\"; do a=\"${a//\\{zdlra\\}/$ZDLRA}\"; printf '%s\\n' \"${a//\\{jobs_db\\}/$db}\"; done":
        "Replaces `{zdlra}` and `{jobs_db}` in each word of the command and prints the words one per line, for `mapfile`.",
    "( if [[ -n \"$OEM_JOBS_DIR\" ]]; then cd \"$OEM_JOBS_DIR\" || exit 1; fi; [[ -x \"$c\" ]] )":
        "In a subshell `( ... )`, so the cd doesn't change the script's own folder: goes into OEM_JOBS_DIR (if set) and checks that the job command is an executable file there. A full path like `/u01/jobs/sr_jobs_new.ksh` works too, since `-x` on a full path ignores the folder.",
    "info \"[dry-run] $label OEM jobs: ${OEM_JOBS_DIR:+cd $OEM_JOBS_DIR && }${cmd[*]}\"":
        "`${X:+text}` adds `cd <dir> && ` only when OEM_JOBS_DIR is set.",
    "mapfile -t found < <(find \"$dir\" -maxdepth 1 -type f -name \"$pattern\" -newer \"$marker\" 2>/dev/null)":
        "Finds the job scripts that are newer than the marker made just before sr_jobs_new.ksh ran: the one it just wrote. An older one is never run.",
    "f=\"${found[0]##*/}\"; log=\"${f%.ksh}.log\"":
        "The script's file name (`##*/` cuts the folder off) and its log's name (`.ksh` replaced with `.log`).",
    "( cd \"$dir\" || exit 1; if [[ -x \"$f\" ]]; then \"./$f\"; else ksh \"./$f\"; fi ) 2>&1 | tee \"$dir/$log\"":
        "Runs the script in its folder (in brackets, so the `cd` doesn't change this script's folder), with ksh if it isn't executable; "
        "its output shows on screen and goes to the log.",
    "rc=${PIPESTATUS[0]}":
        "The exit code of the script, not of `tee`.",
    "mapfile -t jobs < <(sed -n 's/.*-name=\"\\([^\"]*\\)\".*/\\1/p' \"$dir/$f\")":
        "Every job name in the script: the text inside `-name=\"...\"` on each emcli line.",
    "grep -F \"Job \\\"$j\\\" \" \"$dir/$log\" | grep -q 'successfully' \\":
        "A job is fine if the log has a line `Job \"<name>\" ... successfully`; otherwise it is added to `missing`.",
    "info \"$label OEM jobs: $f finished, $(( total - ${#missing[@]} )) of $total job(s) ${label%e}ed successfully; log $dir/$log\"":
        "`${label%e}ed` turns suspend into suspended and resume into resumed.",
    "no_verify()     { awk '{ for (i = 1; i <= NF; i++) if ($i != \"verify\") printf \"%s \", $i }' | xargs; }":
        "Removes the word verify from a list of phases (verify runs on its own, after the OEM jobs are resumed).",
    "phases_before() { sed -E 's/(^| )compute( |$).*//' <<<\"$PHASES\" | no_verify; }":
        "The phases before compute: cuts the list at the word compute.",
    "phases_after()  { [[ \" $PHASES \" == *\" compute \"* ]] && sed -E 's/.*(^| )compute( |$)//' <<<\"$PHASES\" | no_verify || true; }":
        "The phases after compute (everything after the word compute), or nothing if compute isn't listed.",
    "state_file() { echo \"${STATE_DIR}/${ZDLRA}_${RUN_ID}.state\"; }":
        "The jump server's record of where this run is, so `--resume`, `--watch` and `--continue` can pick it up.",
    "state_get()  { { sed -n \"s/^$1=//p\" \"$(state_file)\" 2>/dev/null || true; } | head -1; }":
        "`state_get KEY` prints KEY's value from the run's state file.",
    "if [[ -n \"$pid\" && \"$pid\" != \"$$\" ]] && kill -0 \"$pid\" 2>/dev/null; then":
        "Another copy of this script (a different pid that is still running) is already looking after this run: stop.",
    "RUN_LOCK=\"$f\"     # removed by on_exit":
        "Remembers the lock file, so `on_exit` removes this script's claim on the run when the script ends.",
    "on() { local n=\"$1\"; shift; ssh_master \"$n\" || return 255; ssh \"${SSH_OPTS[@]}\" \"${SSH_USER}@${n}\" \"$@\"; }":
        "`on <node> <command>` runs a command on that node over ssh with the configured options. With SSH_PASSWORD_CMD set, `ssh_master` first makes sure a connection to the node is open (else 255, ssh's own code for \"could not connect\"), and the ssh goes through it.",
    "on_script() { local n=\"$1\"; shift; ssh_master \"$n\" || return 255; ssh \"${SSH_OPTS[@]/#-n/-T}\" \"${SSH_USER}@${n}\" \"$@\"; }":
        "The same, but for feeding a script to the node on its input: `${SSH_OPTS[@]/#-n/-T}` swaps the `-n` option (which throws input away) for `-T`.",
    "[[ -n \"$SSH_PASSWORD_CMD\" ]] || return 0":
        "No password command set: ssh uses keys, as before, and nothing else here changes.",
    "SSH_MUX_DIR=\"$(mktemp -d \"${TMPDIR:-/tmp}/zdlra_ssh.XXXXXX\")\"":
        "A new private folder (mode 700) for the open connections' sockets. A socket lets an ssh use a connection that is already logged in.",
    "SSH_MUX_OPTS=(-o ControlMaster=no -o \"ControlPath=${SSH_MUX_DIR}/%C\" -o BatchMode=yes)":
        "Options that send an ssh through the node's open connection (`%C` is a name ssh makes from user, host and port). BatchMode=yes: if no connection is open, fail rather than ask for a password at the terminal.",
    "ssh \"${SSH_MUX_OPTS[@]}\" -O check \"${SSH_USER}@${n}\" 2>/dev/null && return 0":
        "`-O check` asks whether a connection to this node is already open. If so, there is nothing to do, and the password command does not run.",
    "cmd=\"${SSH_PASSWORD_CMD//\\{node\\}/$n}\"; cmd=\"${cmd//\\{zdlra\\}/$ZDLRA}\"":
        "The password command for this node: `{node}` becomes the node's name and `{zdlra}` the appliance's.",
    "ZDLRA_SSH_PASSWORD_CMD=\"$cmd\" setsid ssh \\":
        "Opens the connection. The settings on the line before (SSH_ASKPASS and the rest) apply to this one ssh only: when it asks for the password, ssh runs ssh_askpass.sh, which runs the command. `setsid` takes the terminal away, so older ssh versions use SSH_ASKPASS too, instead of asking you.",
    "-o ControlMaster=yes -o \"ControlPath=${SSH_MUX_DIR}/%C\" -o ControlPersist=10m \\":
        "This ssh becomes the node's shared connection, with its socket in SSH_MUX_DIR. ControlPersist keeps it open in the background after its command ends, until 10 minutes go by unused.",
    "-o BatchMode=no -o NumberOfPasswordPrompts=1 -o ForwardX11=no \\":
        "Allows the password prompt, and tries the password only once, so a wrong password can't count up failed logins on root.",
    "[[ -S \"$s\" ]] && ssh -o \"ControlPath=$s\" -O exit \"${SSH_USER}@node\" >/dev/null 2>&1":
        "`-O exit` closes the open connection behind that socket (`-S` = it is a socket). The host name is required but not used.",
    "ssh_master \"$NODE\" || die \"Cannot ssh to ${SSH_USER}@${NODE}: $(ssh_error) Continue later: $0 -z $ZDLRA --resume $RUN_ID$(xflag)\"":
        "With SSH_PASSWORD_CMD, makes sure the patch node's connection is open, so the review below goes through it without a password prompt.",
    "trap on_exit EXIT":
        "When the script ends, for any reason, `on_exit` runs: it removes the run's lock and closes the open ssh connections.",
    "IFS=',' read -r -a saved <<<\"$( [[ -z \"$RUN_ID\" ]] || state_get compute_nodes )\"":
        "The compute nodes saved for this run, split at commas into an array (empty for a new run).",
    "on_script \"$1\" \"bash -s -- '$NODE_STAGED_RECORD' '$COMPUTE_FILES_DIR' '$COMPUTE_TMP_DIR'\" <<'REMOTE'":
        "Runs the lines below, up to `REMOTE`, on the node with bash (`-s` reads the script from input; after `--` come its arguments). "
        "The quotes around `'REMOTE'` stop `$` in those lines being filled in here: they are filled in on the node.",
    "IFS=',' read -r -a C_NODES <<<\"$(sed -n 's/^NODES=//p' <<<\"$out\")\"":
        "The compute nodes from the node's `NODES=a,b,c` line, split into an array.",
    "[[ \"$C_ISO\" =~ ^/[A-Za-z0-9._/-]+$ && \"$C_DIR\" =~ ^/[A-Za-z0-9._/-]+$ ]] || die":
        "Both paths must be absolute and hold only safe characters, since they go into commands run over ssh.",
    "for a in \"$@\"; do args+=\" '$a'\"; done":
        "Quotes each patchmgr argument in single quotes, so it arrives on the node as one word.",
    "on_script \"$runner\" \"bash -s -- '$NODE_SCREEN' '$session' '$C_DIR' '$work' '$job' $args\" <<'REMOTE'":
        "Runs the script below (to `REMOTE`) on the runner node: it starts patchmgr in a screen session there, so a lost connection or a reboot of this server can't stop it.",
    "if ps -eo args= 2>/dev/null | grep -Eq '[p]atchmgr .*(-dbnodes|-cells|--roceswitches)'; then":
        "Refuses if a patchmgr is already running on that node. `[p]` stops grep finding its own command line.",
    "w='trap \"\" INT QUIT TSTP HUP; echo $$ > \"$1\"; cp \"$1\" \"$(dirname \"$1\")/running.pid\"; cd \"$2\" || { echo 97 > \"$0\"; exit 97; }; l=$3; shift 3; ./patchmgr \"$@\" >> \"$l\" 2>&1; echo $? > \"$0\";":
        "The small script screen runs: ignores Ctrl-C and hang-ups, saves its pid, moves to the patch folder (97 if it can't), runs patchmgr into the log, "
        "saves the exit code to the `.rc` file, then closes its screen session.",
    "if out=\"$(on \"$runner\" \"echo RC=\\$(cat '$work/$job.rc' 2>/dev/null); echo TOTAL=\\$(wc -l < '$work/$job.log');":
        "One ssh call reports the exit code (empty while running), how many lines the log has, and whether patchmgr is alive. "
        "The `\\$` are filled in on the node, not here. If the ssh fails (e.g. a reboot), it just tries again later.",
    "on \"$runner\" \"sed -n '$(( shown + 1 )),${total}p' '$work/$job.log'\" 2>/dev/null | sed \"s|^|  ${runner}: |\" >&2 || true":
        "Shows only the new log lines, each starting with the node's name.",
    "if grep -qx 'ALIVE=0' <<<\"$out\"; then gone=$((gone + 1)); else gone=0; fi":
        "Counts how many checks in a row found no patchmgr; two in a row with no exit code means it was killed.",
    "\"rc 0\"|started) ;;":
        "A precheck that finished with 0 or is still going is picked up as it is.",
    "on \"$runner\" \"mkdir -p '$work' && echo '$target' > '$work/db_nodes_${target}'\" \\":
        "Writes a db_nodes file on the runner that lists only the node to upgrade, so patchmgr touches nothing else.",
    "(( rc != 1 )) || return 2":
        "Exit code 1 means the patch script itself said no such run (ssh's own failures are 255).",
    "finished=\" $(status_field Done <<<\"$out\") $(status_field Skipped <<<\"$out\") \"":
        "The node's done and skipped phases on one line, with spaces around so whole names can be matched.",
    "[[ \"$finished\" == *\" $p \"* ]] || NODE_LEFT+=\"$p \"":
        "Each watched phase not yet done or skipped is added to `NODE_LEFT`.",
    "trap on_interrupt INT":
        "Ctrl-C runs `on_interrupt`, which says what is still running on the node and how to pick it up, rather than just stopping.",
}


NOTES['staging/zdlra_stage.sh'] = {
    'usage() { awk \'NR > 2 && /^#/ { sub(/^# ?/, ""); print; next } NR > 2 { exit }\' "$0"; }':
        "Prints the help from this script's opening comment: from line 3, each `#` line with the `# ` removed, stopping at the first non-comment line.",
    'trap \'err "Failed at line $LINENO (exit $?). Log: ${LOG_FILE:-none}"\' ERR':
        'If any command fails (set -E carries this into functions), report the line number and exit code, and where the log is.',
    'safe_path()  { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* ]]; }':
        'A safe path: absolute, only letters, digits, dot, underscore, slash and dash, and no `..` so it cannot climb out of a folder. These checks guard every value that goes into an ssh command.',
    'safe_host()  { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]]; }':
        'A safe host name: starts with a letter or digit, then letters, digits, dots and dashes only.',
    'safe_name()  { [[ "$1" =~ ^[A-Za-z0-9._*-]+$ && "$1" != *..* ]]; }':
        'A safe file name or pattern: letters, digits, dot, underscore, `*` and dash, and no `..`.',
    'safe_value() { [[ "$1" =~ ^[A-Za-z0-9_.,:@-]*$ ]]; }':
        'A safe setting value (may be empty): letters, digits and `_ . , : @ -` only, so it can be written into the conf file without quoting trouble.',
    'on_node "$1" "[ -f \'$REMOTE_ARCHIVE\' ] && sha256sum \'$REMOTE_ARCHIVE\' | cut -d\' \' -f1" 2>/dev/null || true':
        'Hashes the archive on the node if it is there; prints nothing (and does not fail) if the file is missing or the node does not answer.',
    'on_node "$1" "sed -n \'s/^sha256=//p\' \'${STAGE_DIR}/${STAGED_RECORD_NAME}\' 2>/dev/null; true" 2>/dev/null \\':
        'Reads the `sha256=` line from the staged record on the node. Unlike remote_sha, a node that does not answer stops the script, because treating it as not staged would replace its folder.',
    'sed -n "s/^$2=//p" <<<"$1" | head -1 | sed -E "s/^\\"(.*)\\"$/\\\\1/; s/^\'(.*)\'$/\\\\1/"':
        'Takes the first `KEY=` line from the conf text, keeps what follows the `=`, and strips one pair of surrounding double or single quotes.',
    '*.tar) tar -tf "$ARCHIVE" ;;':
        'A .tar archive: `tar -tf` lists the files in it.',
    '*) if command -v unzip >/dev/null 2>&1; then unzip -Z1 "$ARCHIVE"':
        'A zip: `unzip -Z1` lists one file name per line, if unzip is installed.',
    'else python3 -c \'import sys, zipfile; print("\\n".join(zipfile.ZipFile(sys.argv[1]).namelist()))\' "$ARCHIVE"; fi ;;':
        "No unzip on this server: Python's zipfile module lists the names instead.",
    'case "$ARCHIVE" in':
        'A .tar archive: `tar -xOf` prints one file from it to the screen instead of unpacking it.',
    '*) if command -v unzip >/dev/null 2>&1; then unzip -p "$ARCHIVE" "$1"':
        'A zip: `unzip -p` prints one file from it, if unzip is installed.',
    'else python3 -c \'import sys, zipfile; sys.stdout.write(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]).decode())\' "$ARCHIVE" "$1"; fi ;;':
        "No unzip on this server: Python's zipfile module reads the file instead.",
    'EXPECTED_SHA="$(awk \'NR == 1 { print tolower($1) }\' "$SHA_FILE")"':
        'The expected SHA-256 is the first word of the first line of the .sha256 file, made lower case.',
    '[[ "$EXPECTED_SHA" =~ ^[0-9a-f]{64}$ ]] || die "No SHA-256 found in $SHA_FILE"':
        'That word must be exactly 64 hex characters, or the .sha256 file is not usable.',
    'actual="$(sha256sum "$ARCHIVE" | cut -d\' \' -f1)"':
        'Hashes the archive on the jump server and keeps only the hash (the part before the first space).',
    'list="$(zip_list | sed -E \'s#^\\./##\')" || die "Cannot read the file list of $ARCHIVE"':
        "The archive's file list, with any leading `./` removed from each name.",
    'tops="$(sed -E \'s#/.*##\' <<<"$list" | grep -v \'^$\' | sort -u)"':
        'The top-level names in the archive: everything after the first `/` is cut off, blank lines dropped, duplicates removed.',
    'if [[ "$(grep -c . <<<"$tops")" == 1 ]] && grep -q "^${tops}/" <<<"$list"; then':
        'True when there is exactly one top-level name and it is a folder (some entry starts with `name/`).',
    'UNPACK_INTO="${EXTRACT_ROOT}/${REMOTE_ARCHIVE_NAME%.*}_zip"':
        'No single top folder: unzip into a folder of its own, named after the archive without its extension plus `_zip`.',
    'pattern="^${ZIP_PREFIX}${CONF_SUBDIR}/${CONF_GLOB//\\*/[^/]+}$"':
        'Turns CONF_GLOB (such as `patch.conf_*`) into a regex: each `*` becomes `[^/]+` (one or more characters, no slash). The result must match a whole path in the archive, under the top folder and the conf subfolder.',
    'confs="$(grep -E "$pattern" <<<"$list" | grep -v \'[.]orig$\' || true)"':
        "The matching conf files, leaving out `.orig` copies that this script keeps when it sets up a conf file. `|| true` stops grep's no-match exit from stopping the script.",
    '[[ "$(grep -c . <<<"$confs")" == 1 ]] || die "More than one conf file in the archive: $(tr \'\\n\' \' \' <<<"$confs")"':
        '`grep -c .` counts non-empty lines: there must be exactly one conf file.',
    "while IFS='=' read -r key value; do":
        "Reads each `KEY=VALUE` line of the conf file: IFS='=' splits at the first `=`, the rest of the line goes into value.",
    '[[ "$key" =~ $FILE_VARS_RE ]] || continue':
        'Only settings whose names match FILE_VARS_RE (the settings that name patch files) are looked at.',
    'value="$(sed -E "s/^\\"(.*)\\"$/\\\\1/; s/^\'(.*)\'$/\\\\1/" <<<"$value")"':
        'Strips one pair of surrounding double or single quotes from the value.',
    'IFS=\',\' read -r -a parts <<<"$value"    # comma-separated; no globbing of the raw value':
        'Splits the value at commas into the parts array, without expanding `*` or other wildcards in it.',
    'f="$(sed -E \'s/^[[:space:]]+//; s/[[:space:]]+$//\' <<<"$f")"':
        'Trims spaces from the start and end of each file name.',
    'done < <(grep -E \'^[A-Z_][A-Z0-9_]*=\' <<<"$CONF_TEXT")':
        'Feeds the loop only lines that look like `NAME=`, so comments and blank lines are skipped.',
    'mapfile -t PATCH_FILES < <(printf \'%s\\n\' "${PATCH_FILES[@]}" | sort -u)':
        'Sorts the list and removes duplicates, so a file named by several settings is checked once.',
    'line="$(awk -v z="$z" \'$1 == z { $1 = ""; print; exit }\' "$INVENTORY")"':
        'Finds the inventory line that starts with this appliance name and prints the rest of it (the node names). `exit` stops at the first match.',
    '[[ -n "$line" ]] && read -r -a NODES <<<"$line"':
        'Splits that line at spaces into the NODES array.',
    'die "${z}: no nodes listed. Add a line to $INVENTORY':
        'An appliance missing from the inventory stops staging. The appliance name is not a host, so there is no node to ask (with olsnodes or anything else).',
    'COMP[COMPUTE_NODE]="$(IFS=,; echo "${NODES[*]}")"':
        'All node names joined with commas: IFS=, inside the $( ) makes `${NODES[*]}` join with a comma.',
    'value="$(tr -d \'\\r\' <<<"$out" | sed -E \'s/^[[:space:]]+//; s/[[:space:]]+$//\' | grep -v \'^$\' | paste -sd, -)"':
        "Cleans the command's output: drops carriage returns, trims each line, drops blank lines, and joins what is left with commas.",
    "while IFS='=' read -r key value; do":
        "Reads `KEY=VALUE` lines from the appliance's own components file, if one exists.",
    'key="${key//[[:space:]]/}"':
        'Removes all spaces from the key.',
    'value="$(sed -E "s/^[[:space:]]+//; s/[[:space:]]+$//; s/^\\"(.*)\\"$/\\\\1/; s/^\'(.*)\'$/\\\\1/" <<<"$value")"':
        'Trims the value and strips one pair of surrounding quotes.',
    '[[ "${COMP[RA_DATABASE]}" != *,* ]]         || die "${z}: more than one database found for RA_DATABASE (${COMP[RA_DATABASE]}). Set it in $file."':
        '`*,*` means the value has a comma, so more than one database was found and the script cannot guess which one to use.',
    'listed="$(tr \',\' \'\\n\' <<<"${COMP[COMPUTE_NODE]}" | sed \'s/\\..*//\' | sort -u | paste -sd\' \' -)"':
        'The nodes in COMPUTE_NODE, one per line, cut to short names (everything from the first dot removed), sorted, deduplicated and joined with spaces.',
    'staged="$(printf \'%s\\n\' "${NODES[@]}" | sed \'s/\\..*//\' | sort -u | paste -sd\' \' -)"':
        'The same for the nodes being staged, so the two lists can be compared as text.',
    'if [ -s "$lock" ] && kill -0 "$(cat "$lock")" 2>/dev/null; then echo "a patch run holds $lock (pid $(cat "$lock"))"; fi':
        'If the lock file has a process id and that process is still alive (`kill -0` only tests), a patch run is going on.',
    "ps -eo pid=,args= | awk '{":
        'Looks through every running process for a patchmgr, racli or precheck command that means patching is active.',
    'if ($i ~ /(^|\\/)patchmgr$/ && $0 ~ / (-cells|--roceswitches|-dbnodes) /) { print "running: " $0; exit }':
        'A patchmgr process that patches cells, switches or database nodes.',
    'if ($i ~ /(^|\\/)racli$/ && ($(i+1) " " $(i+2)) ~ /^(run preinstall|alter appliance|update appliance)/) { print "running: " $0; exit }':
        'A racli process whose next two words are run preinstall, alter appliance or update appliance.',
    'echo CHECKED':
        'The marker that proves the remote check ran to the end; without it the script cannot trust an empty answer.',
    "local d='[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]' t='[0-9][0-9][0-9][0-9][0-9][0-9]'":
        'Patterns for an 8-digit date and a 6-digit time, so only real backups (`<path>.YYYYMMDD_HHMMSS.bak`) match, and not something like `patches.zip.<date>.bak`.',
    'baks="$(on_node "$node" "ls -1d \'$path\'.${d}_${t}.bak 2>/dev/null | sort" || true)"':
        'Lists the existing backups of this path on the node, oldest first (the date in the name sorts in time order).',
    'oldest="$(head -1 <<<"$baks")"':
        'The oldest backup is the one that is kept.',
    'extra="$(tail -n +2 <<<"$baks")"':
        'Every backup after the first one is extra.',
    'change_on_node "$first" "scp -q -o BatchMode=yes -o ServerAliveInterval=30 \'$REMOTE_ARCHIVE\' \'${SSH_USER}@${node}:$part\'" || return 1':
        "With --relay, the first node copies the archive to this node (as `.part`), so it does not cross the jump server's network twice.",
    'sha="$(on_node "$node" "sha256sum \'$part\' | cut -d\' \' -f1" 2>/dev/null || true)"':
        'Hashes the copied `.part` file on the node; it gets its real name only if this matches the expected hash.',
    'on_node "$1" "d=\'$2\'; while [ ! -d \\"\\$d\\" ]; do d=\\$(dirname \\"\\$d\\"); done; df -Pk \\"\\$d\\"" | awk \'NR == 2 { print $4 }\'':
        'Free space for a path that may not exist yet: walks up to the nearest folder that does, then reads the free kilobytes (column 4 of the second line of df -Pk).',
    'k=${kv%%=*}; v=${kv#*=}':
        'Splits `KEY=VALUE`: `%%=*` keeps what is before the first `=`, `#*=` keeps what is after it.',
    'cur=$(grep -m1 "^$k=" "$c" || true)':
        'The current line for this key in the conf file, if there is one.',
    'case "$old" in':
        'Notes whether the old value was in double quotes, single quotes or none, so the new value is written the same way.',
    'sed -i "s|^$k=.*|$k=$q$v$q|" "$c" || fail "cannot update $k in $c"':
        'Replaces the whole `KEY=` line in the file with the new value, in the same quotes.',
    'diff "$c.orig" "$c" | sed \'s/^/   /\'':
        'Shows what changed, indented by three spaces.',
    'got=$(sed -n "s/^$k=//p" "$c" | head -1 | sed -E "s/^\\"(.*)\\"$/\\1/; s/^\'(.*)\'$/\\1/")':
        'Reads the value back from the file, without quotes, to check the edit worked.',
    'need=$(( need + $(stat -c %s "$src/$f") ))':
        'Adds up the size in bytes of every file to be copied.',
    'free=$(( $(df -Pk "$dest" | awk \'NR == 2 { print $4 }\') * 1024 ))':
        'Free bytes in the destination: free kilobytes from df times 1024.',
    'if cmp -s "$src/$f" "$dest/$f"; then':
        '`cmp -s` is true when the two files are byte for byte the same, so nothing needs copying.',
    'baks=$(ls -1d "$dest/$f".${d}_${t}.bak 2>/dev/null | sort)':
        'Lists existing dated backups of this file, oldest first.',
    '[ -n "$baks" ] && printf \'%s\\n\' "$baks" | tail -n +2 | while IFS= read -r b; do rm -f -- "$b"; done':
        'Removes every backup except the oldest one.',
    'line="$(awk -v f="$f" \'$1 == f { print; exit }\' <<<"$out")"':
        'The line of the remote answer that starts with this file name.',
    'read -r name result <<<"$line"':
        'Splits that line into the file name and the result word (release, other, notzip, moved or missing).',
    'RA_GOLD_IMAGES="$(IFS=,; echo "${gold[*]/#/${dir}/}")"':
        'Gold images joined with commas, each with the folder put in front: `${gold[*]/#/${dir}/}` adds `${dir}/` to the start of every element.',
}


NOTES['jump/ssh_askpass.sh'] = {
    "case \"${prompt,,}\" in":
        "Looks at ssh's prompt in lower case (`,,`): only a password prompt gets an answer.",
    "pw=\"$(bash -c \"$ZDLRA_SSH_PASSWORD_CMD\" </dev/null)\" \\":
        "Runs the configured password command and keeps what it prints in a variable of this short-lived helper. It is never written anywhere.",
    "pw=\"${pw%%$'\\n'*}\"":
        "Keeps only the first line of the output.",
    "printf '%s\\n' \"$pw\"":
        "Hands the password to ssh, which reads this helper's output. printf is built into bash, so the password is never on a command line.",
}

NOTES['jump/oem_blackout.sh'] = {
    'log()  { local lvl="$1"; shift; printf \'%s [%-5s] %s\\n\' "$(date \'+%F %T\')" "$lvl" "$*" >&2; }':
        'Writes a log line to stderr: date and time, the level padded to 5 characters in brackets, then the message.',
    'usage() { awk \'NR > 2 && /^#/ { sub(/^# ?/, ""); print; next } NR > 2 { exit }\' "$0"; }':
        "Prints the help from this script's opening comment: from line 3, each `#` line with the `# ` removed, stopping at the first non-comment line.",
    '[[ "$ZDLRA" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die "Bad appliance name: $ZDLRA"':
        'The appliance name must start with a letter or digit and hold only letters, digits, dots and dashes, since it goes into file and blackout names.',
    'if "$EMCLI" sync >/dev/null 2>&1; then':
        'If `emcli sync` works, emcli already has a logged-in session and nothing more is needed.',
    '"$EMCLI" login -username="$EM_USER" || die "emcli login failed."':
        'Logs in to Enterprise Manager as EM_USER (emcli asks for the password).',
    'state_file() { echo "${STATE_DIR}/${ZDLRA}.blackout"; }':
        "The file that records this appliance's current blackout name, such as `<STATE_DIR>/zdlra01.blackout`.",
    'out="$("$EMCLI" get_blackout_details -name="$1" 2>/dev/null)" || return 1':
        'Asks EM about the blackout. If emcli fails, the function returns 1 (not over), so a blackout is never taken as ended by mistake.',
    'grep -qiE \'(^|[^a-z])(ended|stopped|expired)([^a-z]|$)\' <<<"$out"':
        'Over only if the details contain the word ended, stopped or expired (any case, as a whole word).',
    'retire_record() { mv "$(state_file)" "$(state_file).stopped_$(date +%Y%m%d_%H%M%S)"; }':
        'Renames the record file with a `.stopped_<date>_<time>` ending, so the next start sees no current blackout but the history is kept.',
    '"$EMCLI" get_targets -targets="%${ZDLRA}%:%"':
        "Lists EM targets whose name contains the appliance name, of any type (`%` is EM's wildcard), to help fill in BLACKOUT_TARGETS.",
    'local targets="${BLACKOUT_TARGETS[$ZDLRA]:-}"':
        "This appliance's target list from the config, or empty if it has none.",
    '[[ -n "$targets" && "$targets" != *"<"* ]] || die "No BLACKOUT_TARGETS entry for $ZDLRA in $CONFIG_FILE. List candidates with: $0 targets -z $ZDLRA"':
        'The targets must be set and must not still hold a `<...>` placeholder from the example config.',
    'reasons="$(sed -E \'s/^[[:space:]]+//; s/[[:space:]]+$//\' <<<"$reasons")"':
        'Trims spaces from the start and end of each reason line.',
    'grep -Fxq -- "$BLACKOUT_REASON" <<<"$reasons" \\':
        '`-Fxq`: the reason must match one whole line exactly, as plain text, not as a pattern.',
    'if ! blackout_over "$(cat "$f")"; then':
        'A blackout is already recorded: refuse to start a second one unless EM says the recorded one has ended.',
    'name="PATCH_${ZDLRA}_$(date +%Y%m%d_%H%M)"':
        'The blackout name: PATCH_, the appliance, and the start date and time, such as `PATCH_zdlra01_20261201_0930`.',
    'if (( BLACKOUT_HOURS < 0 )); then':
        'BLACKOUT_HOURS below 0 means the blackout has no end time (`duration:-1`); otherwise it ends by itself after that many hours.',
    'local args=(create_blackout -name="$name" -add_targets="$targets" -reason="$BLACKOUT_REASON" -schedule="$schedule")':
        'The emcli command as an array, so each argument stays one word even with spaces in it.',
    '(( BLACKOUT_PROPAGATE )) && args+=(-propagate_targets)':
        'With BLACKOUT_PROPAGATE on, the blackout also covers the targets that belong to the ones listed.',
    'echo "$name" > "$f"':
        'Records the blackout name, so status and stop know which blackout belongs to this appliance.',
    'if ! "$EMCLI" stop_blackout -name="$name"; then':
        'If stop_blackout fails and EM says the blackout has already ended, that is fine; otherwise the script stops with an error.',
}


def attach(files, only_known=False):
    """Put the notes into each file record as rec["explain"] = {line index: text}.

    files is the builder's {path: record}. Returns warnings for entries that match no line. With
    only_known, paths not in files are passed over quietly (the Bash tracer holds only some files).
    """
    warnings = []
    for path, entries in sorted(NOTES.items()):
        rec = files.get(path)
        if rec is None:
            if not only_known:
                warnings.append("%s: no such file" % path)
            continue
        ex = rec.setdefault("explain", {})
        for piece, text in entries.items():
            hits = [i for i, ln in enumerate(rec["lines"]) if piece in ln]
            if not hits:
                warnings.append("%s: no line contains %s" % (path, piece))
            for i in hits:
                ex[i] = text
    common = dict((k.strip(), v) for k, v in COMMON.items())
    for path, rec in files.items():
        if rec.get("lang") not in ("yaml", None):
            continue
        ex = rec.setdefault("explain", {})
        for i, ln in enumerate(rec["lines"]):
            text = common.get(ln.strip().lstrip("- ").strip()) or common.get(ln.strip())
            if text and i not in ex:
                ex[i] = text
    return warnings


def report(warnings):
    for w in warnings:
        print("line_notes.py: " + w)
    if warnings:
        print("line_notes.py: %d explanation(s) no longer match their line; reword or delete them." % len(warnings))
