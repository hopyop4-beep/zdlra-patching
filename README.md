# zdlra-patching

A phased Bash script to automate patching of the Oracle Zero Data Loss Recovery Appliance (ZDLRA).

> **Status: not yet run on a real appliance.** Everything has been tested with stand-ins only. See [docs/testing-notes.md](docs/testing-notes.md) for what to test, and [docs/known-bugs.md](docs/known-bugs.md) for what was found and fixed. Do not run it against a production appliance yet.

> **Ansible version.** The [ansible/](ansible/) folder holds an Ansible version of the same patch, run from the jump server. It is a separate version: the scripts here are unchanged. See [ansible/README.md](ansible/README.md), and [docs/how-it-works-ansible.html](docs/how-it-works-ansible.html) for a walkthrough. It has not been run on a real appliance either.

## Code tracer

Click any line of the code to see what it does, the Ansible or Bash idea behind it, and where it connects. Each tracer is a single HTML file with no Claude, no AI and no network calls, so it also works offline.

| Tracer | Open in your browser | File in the repo |
|--------|----------------------|------------------|
| **Ansible** (and the shell scripts) | [Open the Ansible code tracer](https://htmlpreview.github.io/?https://github.com/hopyop4-beep/zdlra-patching/blob/main/docs/code-tracer.html) | [docs/code-tracer.html](docs/code-tracer.html) |
| **Bash** (`zdlra_patch.sh`, `jump/`, `staging/`) | [Open the Bash code tracer](https://htmlpreview.github.io/?https://github.com/hopyop4-beep/zdlra-patching/blob/main/docs/code-tracer-bash.html) | [docs/code-tracer-bash.html](docs/code-tracer-bash.html) |

The "Open" links show the page straight from this repo's `main` branch, through htmlpreview.github.io, as GitHub itself shows HTML only as source. Offline, download the file and open it in a browser.

- **Ansible tracer:** for each line, the variable's definition, the file an include runs, and the chain of includes from the playbook.
- **Bash tracer:** each line gets a plain-words reading ("If `$DRY_RUN` is on, leaves the function..."), the Bash idea behind it, and, for every function, who calls it and the chain of calls from the script you run (`zdlra_patch.sh` → `main()` → `phase_cells()` → `run_patchmgr()` → ...).

How they are built: [tools/code_tracer/README.md](tools/code_tracer/README.md). (The copies under `docs/trainer/` are a separate build with an Ask Claude panel, for the Exadata Trainer only; the links above are not those.)

## How it works

For a detailed walkthrough with diagrams, see [docs/how-it-works.html](docs/how-it-works.html). It covers how the scripts and functions connect, the stages, failure handling and the files they leave behind, and section 13 traces a real run step by step through the code. GitHub shows HTML as source, so download it and open it in a browser. It describes v0.8.0, so its line numbers may drift as the scripts change.

The script breaks a patch into phases. You can run them one at a time or all together:

| Phase | What it does |
|-------|--------------|
| `precheck` | Checks that the patches were staged (the record left by `zdlra_stage.sh`), appliance status and free space. Runs Oracle's precheck script, which confirms the staged files are in place, and shows the replication and incoming-backup activity. Then asks you to approve the results, including which archive was staged |
| `quiesce` | Pauses replication and records which servers it paused. Then waits, up to a time limit, for incoming backups to finish (it doesn't wait for replication already in progress). `--skip-backup-wait` skips the backup wait |
| `snapshot` | Saves configuration and state before patching |
| `ra_preinstall` | Runs `racli run preinstall --zdlra_release_file=<ZDLRA software zip>`, with the zip staging recorded as `ra_release=`. Success: the log reaches `End: ra_preinstall post cleanup`, no `CHECK:`/`HOST:` line says `FAIL`, and `/root/.ra_preinstall.install` is written. It must come after the precheck, which rolls back the RPM it installs |
| `ra_alter` | Checks that both gold images (named in `ra_gold_images=`) are in `/radump`, where the precheck moves them. Then runs `racli alter appliance --online_updates --gold_images_path=/radump/`, which installs the new grid and DB homes. Success: `End: Alter Appliance` |
| `ra_update` | Runs `racli update appliance --ignore_incidents`, which patches the appliance (about 2 hours). Success: `End: Patch Recovery Appliance - Step [Patch]`. Afterwards `racli version` should show `TARGET_RA_VERSION` from the conf file (a warning if not) |
| `cells` | Patches the storage cells from the first compute node. Each `patchmgr` runs in a screen session of its own and is never stopped by the script (see below). In the cell patch folder (worked out from the `FILES_CELL` zip, because its name changes per release), it runs `patchmgr -cells /root/cell_group -patch_check_prereq`. Only if that fails does it run `-reset_force` and `-cleanup`, then the check again; a second failure stops for review. Then `-patch` (plus `CELL_PATCH_EXTRA_ARGS`). Each step must report a completed run with exit status 0 and no `FAILED` lines. Afterwards every cell must be on `TARGET_CELL_VERSION` from the conf file, according to `dcli ... imageinfo -ver`, and every cell in the group must answer (`patchmgr`'s own version text is only logged) |
| `switches` | Upgrades the RoCE switches from the first compute node, in the switch patch folder (worked out from the `FILES_SWITCH` zip, e.g. `patch_switch_24.1.14.0.0.250706`): `patchmgr --roceswitches /root/switch_group --upgrade --roceswitch-precheck` (about 12 minutes in one sample), then `--upgrade`. Each runs in a screen session of its own and is never stopped by the script, and must report a completed run with exit status 0 and no `FAILED` lines. Afterwards each switch's version (`SWITCH_VERSION_CMD`, by default `ssh admin@<switch> show version`) must show `TARGET_SWITCH_VERSION` from the conf file; a switch that can't be read only gives a warning. On an InfiniBand rack (`SWITCH_TYPE` is `IB`) the phase only warns that the switches were not patched; any other value that isn't `roce` stops it. From the jump server it runs after `compute` |
| `admin_switches` | **Placeholder.** Upgrades the admin switches listed in `ADMIN_SWITCH_GROUP_FILE`, but its commands (`ADMIN_SWITCH_PRECHECK_ARGS`, `ADMIN_SWITCH_UPGRADE_ARGS`) are only copies of the RoCE ones, to be replaced. A real run skips it with a warning until `ADMIN_SWITCH_ENABLED=1`. Each switch must then show `TARGET_ADMIN_SWITCH_VERSION` from the conf file. From the jump server it runs after `switches` |
| `postcheck` | Runs the checks again and compares the result with the snapshot. Then shows a table of every component's version against its target: RA (`racli version`, `TARGET_RA_VERSION`), each compute node and cell (`imageinfo -ver`, `TARGET_COMPUTE_VERSION` and `TARGET_CELL_VERSION`), and each RoCE switch (`TARGET_SWITCH_VERSION`). A component this run patched that is on another version fails the phase. Anything else off target is marked `CHECK`, a warning: the RA line, what this run left out, and anything that can't be read. Saved to `versions.txt` |
| `resume` | Resumes only the replication servers that this run paused |
| `report` | Writes a summary of the run, with the version table. `zdlra_patch.sh --report --run-id <id>` shows it |
| `verify` | After the OEM backup jobs are resumed: waits for new backups to arrive (`VERIFY_BACKUPS_SQL`), and replication too if this run paused it (`VERIFY_REPLICATION_SQL`), counted from when `resume` ran. It checks every `VERIFY_POLL_SECONDS` (5 min) for up to `VERIFY_TIMEOUT_MINUTES` (210, as archivelog backups run every 3 hours). Nothing arriving in time is a warning only. The result is added to the report. Both queries are still `TODO` |

You must list phases in this order. You can leave phases out, but you can't reorder them.

**Dry run is the default.** The script only logs commands that change something. Read-only commands such as `racli status` still run. To run every command, pass `--execute`.

## Usage

```bash
cp zdlra_patch.conf.example zdlra_patch.conf
vi zdlra_patch.conf

# Dry run of every phase
./zdlra_patch.sh all

# Prechecks only
./zdlra_patch.sh precheck

# Real run up to the RA pre-install (prompts before each racli step)
./zdlra_patch.sh --execute precheck quiesce snapshot ra_preinstall

# Later: continue the same run
./zdlra_patch.sh --execute --run-id 20261028_140211 ra_alter ra_update cells postcheck resume report

# After a failure is fixed: rerun the same list; the finished phases are skipped
./zdlra_patch.sh --execute --run-id 20261028_140211 --continue all
```

**This script does not upgrade the compute nodes; the jump server does.** So run a real patch from the jump server ([below](#running-a-patch-from-the-jump-server-oms)). Run on the node alone, as above, compute nodes off target are only a warning in the version table.

Each run writes its log, snapshots and report to `$WORK_DIR/<run id>/`.

The patches must be staged first with `staging/zdlra_stage.sh` (see [Staging the patches](#staging-the-patches-windows-pc)). The approval covers the staged archive: if a different bundle is staged after you approve, the patch steps refuse to run.

## Commands that must not be interrupted

An interrupted `patchmgr` session or `racli` upgrade step can cause major problems. So the scripts run each one, and the Oracle precheck, in a detached `screen` session of its own, as Oracle recommends for `patchmgr`. The command has a terminal (the screen window) for anything that needs one, and its output is written straight to a log file:

- **Watch it:** the script prints the session's name. `screen -r <name>` on that node shows the log as it grows; leave with **Ctrl-A then d**. Ctrl-C there only stops the log view, and the command itself ignores Ctrl-C, Ctrl-\, Ctrl-Z and hangups, so even ending the screen session doesn't stop it. `--status` names the session too.
- **No screen, no start:** a node without `screen` refuses these steps. The jump server's preflight checks the patch node and every compute node for it, and the precheck phase checks before it starts.

- **Nothing reaches it:** stopping the script, a dropped SSH session or a closed terminal doesn't affect the command. The script only waits for it, shows its log as it grows, and reads its exit status from a file.
- **No time limit stops it:** past `CELL_PATCH_WARN_MINUTES` (or `SWITCH_PATCH_WARN_MINUTES`, `RA_PREINSTALL_WARN_MINUTES`, `RA_ALTER_WARN_MINUTES`, `RA_UPDATE_WARN_MINUTES`, `PRECHECK_WARN_MINUTES`), the script only logs a warning and keeps waiting.
- **Nothing starts over it:** the `precheck`, `postcheck`, `cells`, `switches`, `admin_switches` and `ra_*` phases refuse to start while the Oracle precheck, a `patchmgr` run or a `racli` upgrade step is still running on the node, and staging refuses to replace `/radump/patches` while one is, or while a run holds the lock.
- **A finished command is not run again:** if the script stopped while a command ran on to the end, the next attempt (`--continue`) picks up that command's result rather than running it again. A cells `-patch` or switches `--upgrade` that has worked is never repeated in the same run. The log of an earlier attempt is kept, with a date on its name.
- **If the script itself stops while the command runs,** it says so, and leaves the command running. The run's status becomes "… still running (pid …), do not start it again until it finishes". The lock passes to the command, so nothing can start over it until it ends.

## Replication and incoming backups

The `precheck`, `quiesce` and `resume` phases run SQL with `sqlplus` as the raAutomation account. Root over plain ssh has no Oracle environment, and the DB home changes during `ra_update`, so each SQL step finds `ORACLE_HOME` and `ORACLE_SID` from the running database's `ora_pmon_<sid>` process; set `RA_ORACLE_HOME` and `RA_ORACLE_SID` only if that doesn't work. `RA_SQL_CONNECT` sets the connection: `raAutomation/<password>` for now, in `zdlra_patch.conf` (not in git). The script warns unless that file is `chmod 600`, and passes the connection to `sqlplus` on stdin, so the password never shows in the process list or the log. A wallet alias (`/@raAutomation`) can replace it later. The queries and statements are settings in `zdlra_patch.conf`. All of them have defaults. There is no wait for replication already in progress: pausing it is enough. The settings:

| Setting | What it must do |
|---|---|
| `REPLICATION_SERVERS_SQL` | Print the replication to pause, one `remote_ra_dbname` per line. Default: from `ra_replication_pair`, every server whose state is running and whose role is upstream or paired |
| `REPLICATION_STATUS_SQL` | Shown in the precheck review: every pair with its state and role (read only) |
| `REPLICATION_PAUSE_SQL` / `REPLICATION_RESUME_SQL` | Statement to run for each one; `{server}` is the `remote_ra_dbname`. Default: `dbms_ra.pause_replication_server` / `resume_replication_server` |
| `ACTIVE_BACKUPS_SQL` | Print one number: incoming backups still running. Default: active RMAN sessions in `gv$session` (status `ACTIVE`, program or module like `rman`, any case), on all instances |
| `ACTIVE_BACKUPS_LIST_SQL` | Optional: those sessions one per line (instance, sid, program, machine, event, wait), shown in the precheck review and when the wait gives up |

While any of these are empty, a dry run warns and skips `quiesce`, and a real run stops before patching. Set `QUIESCE_ALLOW_UNCONFIGURED=1` to override that.

If a run fails after `quiesce`, replication stays paused. Once the appliance is healthy, resume it with `zdlra_patch.sh --run-id <id> resume --execute`.

## Precheck approval and background runs

After the precheck, the script shows the failures, warnings and exit code, then waits for you to type `APPROVE`. `--yes` does not skip this. The approval is saved in `<run id>/precheck_approval.txt` with who approved it, when, and a fingerprint of the results.

`quiesce`, the `ra_*` phases, `cells`, `switches` and `admin_switches` refuse to run unless the run has an approval that:

- belongs to the same run, either the current one or the one named with `--run-id`
- is no older than `PRECHECK_APPROVAL_MAX_AGE_HOURS` (24 by default)
- matches the precheck results that were reviewed

With `--background`, the precheck runs in your terminal. After you approve it, the remaining phases continue in a detached process. That process keeps running if your SSH session drops. **It does not prompt again**, because nobody is there to answer; your approval covers the patch steps, and the review screen says so.

```bash
# Precheck in the terminal; after approval, everything else in the background
./zdlra_patch.sh --execute --background all

# Follow it (a long step such as racli update has a log of its own: --status names it,
# and shows its last lines; it reaches this log when the step ends)
tail -f /radump/zdlra_patch_runs/<run id>/zdlra_patch.log

# Check its state: phase, process, approval, recent log lines
./zdlra_patch.sh --status
./zdlra_patch.sh --status --run-id <run id>
```

If you leave `precheck` out, for example to continue an approved run with `--run-id`, the approval is checked before the script detaches. A problem then shows up right away in your terminal.

## Continuing after a failure

Every phase that finishes in a real run is recorded in `<run id>/phases_done` (and shown by `--status`). Once the problem is fixed, run the same phases again with `--continue`: the finished ones are skipped and the one that failed runs again. All three `racli` steps can be rerun; `racli update appliance` carries on from where it stopped.

```bash
./zdlra_patch.sh --execute --run-id <run id> --continue all
```

From the jump server, `zdlra_patch_run.sh -z <appliance> --continue <run id> -x` does the same: it keeps the blackout and the suspended OEM jobs from the first attempt, starts the node phases again with `--continue`, and then carries on as usual (compute, the remaining phases, resuming the jobs, ending the blackout). A failed run prints this command.

- **Approval:** the approval must still be valid (`PRECHECK_APPROVAL_MAX_AGE_HOURS`). If it has expired, run the precheck again in the same run (`--execute --run-id <run id> precheck`) and approve it, then continue.
- **Precheck and pre-install:** the precheck rolls back the RPM that `ra_preinstall` installs. So running the precheck again marks `ra_preinstall` as not done, and continuing runs it again before `ra_alter`. Once `ra_update` has finished, this no longer applies.
- **A run whose process has gone:** if the script and its command have both gone (killed, or a reboot), `--status` shows `failed: the run's process is gone`, and the jump server stops watching and prints the `--continue` command. A command that finished after the script stopped has its result picked up.
- **Compute:** a `patchmgr` that was killed, or that ended badly with exit 0, is started again by `--watch` or `--continue`, unless the node is already on its target version: nothing is patched twice. The same goes for cells and switches: if every one is already on target, `patchmgr` isn't run. A log that can't be read from the node says nothing about the result, so it isn't counted as a failure. If one stopped on warnings (`COMPUTE_PAUSE_ON_WARNINGS=1`), review them, then add `--accept-warnings` to `--watch`.
- **Blackout:** a record of a blackout that has already ended no longer blocks `start`. It ends by itself after `BLACKOUT_HOURS`. If continuing takes longer than that, start a new one with `jump/oem_blackout.sh start -z <appliance> -x`.

## External precheck script

The `precheck` phase calls a precheck script you provide, such as the one Oracle supplies to support customers. Set it in the config:

```bash
PRECHECK_SCRIPT="/radump/patches/bin/precheck"
PRECHECK_ARGS=(-srnumber={sr_number})
PRECHECK_WAIVERS=("a failure you have reviewed and accepted")
```

The precheck is run as `./precheck -srnumber=<SR>` from its own folder (`PRECHECK_SCRIPT`, default `/radump/patches/bin/precheck`). The SR number is `SR_NUMBER=` from the conf file staging set up, and staging checks it is there. On the actual patching event (a run with `--execute`) `-recheck_all` is added (`PRECHECK_EVENT_ARGS`). A dry run, such as a rehearsal ahead of time, runs without it.

The script reads failures from the summary at the end of the precheck output:

```
FAILURE SUMMARY
***********************************
<date> [FAIL] <failure name>
<date> [WARN] <warning name>
```

Each failure and warning is listed in the run log. The phase fails if:

- there is any failure that is not in `PRECHECK_WAIVERS`
- the script exits with a non-zero code and prints no summary
- the script is killed by a signal, even if it printed a summary

Warnings and waived failures are logged but do not stop the run. To make warnings stop the run as well, set `PRECHECK_FAIL_ON_WARN=1`; waivers then apply to warnings too. If your version of the script uses a different header or tags, change `PRECHECK_SUMMARY_HEADER`, `PRECHECK_FAIL_PATTERN` or `PRECHECK_WARN_PATTERN`.

Results are saved to `<run id>/precheck_before/`: the full output, plus the failure and warning lines and sorted lists of their names. By default `postcheck` runs the script again and saves the results to `precheck_after/`. It then logs which failures and warnings are new since patching and which were resolved.

The script runs in dry-run mode too, so a dry run gives real answers. It is not read-only, though: it installs and rolls back an RPM and moves the gold images, so even a dry run changes the system. So, like `patchmgr` and `racli`, it runs in a screen session of its own and is never stopped by the script; past `PRECHECK_WARN_MINUTES` the script only logs a warning. **Do not commit the script or its output to this repo.** Get it from Oracle and keep it on the appliance.

## Running a patch from the jump server (OMS)

Start patching from the jump server, which is also the OMS. `jump/zdlra_patch_run.sh` runs `zdlra_patch.sh` on the appliance's compute node over SSH and puts an OEM blackout around it:

```bash
cp jump/zdlra_jump.conf.example jump/zdlra_jump.conf   # then edit it
./jump/oem_blackout.sh targets -z zdlra01               # find EM target names and types for the config

./jump/zdlra_patch_run.sh -z zdlra01                    # dry run: no blackout, dry run on the node
./jump/zdlra_patch_run.sh -z zdlra01 --execute          # real run
```

1. **Preflight:** checks SSH to the node, that the patch script and its config are there, the `emcli` login, the blackout reason, and the targets.
2. **Precheck:** starts on the node detached from your session, because it can take a long time. It keeps running if your connection to the jump server drops. The script checks its status every `POLL_SECONDS`.
3. **Approve:** when the precheck finishes, the review screen opens in your terminal and you type `APPROVE`. If the precheck failed, or you don't approve, nothing has changed and no blackout exists.
4. **Blackout:** created after you approve, before anything changes. By default it ends by itself after `BLACKOUT_HOURS` (12), as a safety net.
5. **OEM backup jobs:** `sr_jobs_new.ksh -z <zdlra db> -a s` suspends them, run in `OEM_JOBS_DIR`; at the end `-a r` resumes them. Each appliance's zdlra db value for that script (for example `RA1GF2`) is set in `OEM_JOBS_DB`, and a run stops before it starts if its appliance isn't listed. That script writes another one, `<zdlra db>_suspend_job_<stamp>.ksh`, with one `emcli suspend_job` per job, and the run then executes it (only the file it just created), with the output in the matching `.log`; about 30 minutes is normal. That script runs every command even if some fail, so the run checks the log for a `Job "<name>" suspended successfully` line for every job the script names. Jobs without one are listed as warnings and the run carries on. Resuming at the end works the same way with `-a r`. A dry run only shows what would run. Without `-t`, all the appliance's backup jobs are suspended. A failure is a nonzero exit, the script's usage text in its output (what it prints for a wrong value, matched by `OEM_JOBS_FAIL_RE`), a generated script naming no jobs, or none of its jobs reporting success. If suspending fails, patching does not start. The `emcli` session is refreshed first, since it can expire during a window. If resuming fails, or some jobs did not resume, the run says so again as its very last line.
6. **Patch:** the phases before `compute` start on the node in the background, and the script prints each phase as the node reports it.
7. **Compute:** the compute nodes are upgraded from the jump server (see below).
8. **Patch again:** the phases after `compute` (`switches`, `admin_switches`, `postcheck`, `resume`, `report`) run on the node. Once the compute nodes are done, the patch node must be back up, database included (`NODE_READY_CMD`), before these start.
9. **Finish:** when the run completes, `OEM_JOBS_RESUME_CMD` resumes the jobs and then the blackout ends. Pass `--keep-blackout` to leave both as they are. If the run fails, both stay as they are while you investigate, and the script prints the commands to undo them.
10. **Verify:** `verify` runs on the node, waiting for new backups and replication (up to 3.5 hours by default). Then the report is shown here: the summary, the version table, and the backup and replication results. With `--keep-blackout`, `verify` is not run, as the jobs are still suspended; the script prints the command to run it later.

Ctrl-C only stops watching; the work on the node carries on. What it prints matches where the run is: before the precheck was started it says nothing was started; during the precheck it reads the node's status first, so it says whether Oracle's precheck is still in the pre-precheck checks, running, finished or failed. To pick up again:

- `--resume <run id>`: the precheck is still running, finished, or approved (for example, you were away when it finished, or you declined at first).
- `--watch <run id>`: the patch phases are already running.
- `--continue <run id>`: the run failed and the problem is fixed. The node phases start again and skip the ones already done (see [Continuing after a failure](#continuing-after-a-failure)).

Picking up a run uses how it was started: its phase list, `--keep-blackout` and `--skip-backup-wait` are saved on the jump server from the precheck on, so phases you left out stay left out. `--keep-blackout` or `--skip-backup-wait` added on a pickup is saved too. `-p` on a pickup is ignored with a warning. A real run must be picked up with `-x`, and a dry run without it. Only one `zdlra_patch_run.sh` at a time can handle a run.

What decides that a stage has finished is the node's `phases_done`, not its status word, because any command run by hand that works writes `completed`. So if nothing is running on the node and a stage's phases aren't all finished, `--watch` reports that and stops, and `--continue` starts them. A phase that was skipped, such as `admin_switches` with `ADMIN_SWITCH_ENABLED=0`, is listed as `Skipped` in `--status` and the report, not as done. If it wouldn't be skipped any more, for example once enabled, `--continue` runs it.

A pickup, by `--watch` or `--continue`, refuses a run that looks abandoned: no blackout recorded (or another run's), or replication resumed while patching is unfinished. Start a new run instead. If a cell or switch version can't be read and an earlier attempt left a log, patching stops rather than risk patching twice, until they can all be read. If resuming the OEM jobs fails outright, the run stays open and `--continue` tries again.

**Don't mix undoing and continuing.** After a failure, the script prints both `--continue` and the commands to put things back. Those are for abandoning the run, so use one or the other. Once the blackout is ended, `--continue` refuses; and once `resume` has run, the patch phases refuse.

On the node itself, the same split is available as `zdlra_patch.sh --detach precheck`, followed by `zdlra_patch.sh --approve --run-id <run id>`.

While the precheck is being watched, its status goes through these stages: `pre-precheck: ...` while the quick checks run (appliance status, staged patches, free space, SQL) and Oracle's precheck has not started yet, then `running precheck: Oracle's precheck has started`, then `awaiting approval` (or `failed ...`). A `pre-precheck` status whose process has gone reads as failed, like a running one.

### Compute nodes

The order in the window is: RA upgrade, cells, compute, switches. `compute` in the phase list marks where the compute nodes are upgraded, and must come before `postcheck`, `resume` and `report`; the script refuses any other list before the precheck starts. It runs from the jump server, because the first node reboots during its own upgrade:

| Pass | `patchmgr` runs on | `db_nodes` file (written for this run) | Reboots |
|---|---|---|---|
| 1 | node 1 | only node 2 (then each further node, one pass each) | node 2 |
| 2 | node 2 | only node 1 | node 1 |

Each pass works like this:

1. In the db_server_patch folder (the 2nd `FILES_YUM` file, unzipped by staging on every node), run `unzip -q dbnodeupdate.zip`.
2. Run `patchmgr -dbnodes <file> -precheck -log_dir auto -target_version <TARGET_COMPUTE_VERSION> -iso_repo <full path of the 1st FILES_YUM file> -nomodify_at_prereq`.
3. Run the same with `-upgrade` (without `-nomodify_at_prereq`).
4. `dcli ... imageinfo -ver` must show the target on the patched node.

- **Success:** `SUCCESS: Completed run of command`, `Exit status:0`, and every node in state `SUCCESS`. `SUCCESS WITH WARNING(S)` is accepted, and the warnings are listed. That is allowed for now, because the prechecks were already reviewed; it is to be revisited. `COMPUTE_PAUSE_ON_WARNINGS=1` stops for review instead.
- **Nothing can cut it short:** each `patchmgr` runs detached on its node, with its own log and exit-status file there. The jump server only starts it and checks on it over SSH, through the reboots.
- **Picking up:** if the jump-server script stops (Ctrl-C, a dropped session), `--watch <run id>` continues the pass where it was. It skips finished passes, waits for a `patchmgr` that's still running rather than starting another, and starts a failed step again once you've fixed the problem.

`jump/oem_blackout.sh start|status|stop -z <appliance>` also works on its own. The jump server needs root SSH access to the compute nodes: with an SSH key, or, if `SSH_PASSWORD_CMD` is set in `jump/zdlra_jump.conf`, with the password that command prints (for example a CyberArk script; `{node}` and `{zdlra}` are filled in). The command runs only when ssh asks for the password, through `jump/ssh_askpass.sh`, so the password is never on a command line, in a file or in a log. One connection per node is kept open for the run, so the command runs once per node and again after a reboot. The nodes must allow root to log in with a password, and their host keys must already be in `~/.ssh/known_hosts`. The OS user running the scripts needs `emcli` access, either logged in already or through `EM_USER`. `jump/zdlra_jump.conf` is in `.gitignore`.

#### Root password from an encrypted file (no CyberArk)

Where CyberArk can't be reached, as in the cleanroom, keep each appliance's root password in a file encrypted with gpg, and point `SSH_PASSWORD_CMD` at it. Use a passphrase only you know: anyone who can run as the jump account can read the file, so the passphrase is what protects it.

1. Once per appliance, encrypt its root password. `read -s` keeps it off the screen and out of the shell history; gpg asks for the passphrase twice.

   ```bash
   export GPG_TTY=$(tty)
   mkdir -p -m 700 ~/.zdlra
   read -rsp 'RA root password: ' pw; echo
   printf '%s' "$pw" | gpg -c -o ~/.zdlra/zdlra01_root.gpg; unset pw
   chmod 600 ~/.zdlra/zdlra01_root.gpg
   ```

2. In `jump/zdlra_jump.conf` for that environment (`{zdlra}` becomes the appliance name):

   ```bash
   SSH_PASSWORD_CMD='gpg -q --batch -d ~/.zdlra/{zdlra}_root.gpg'
   ```

3. gpg-agent forgets a passphrase after 10 minutes unused and 2 hours at most, and a run takes longer. Raise both once, in `~/.gnupg/gpg-agent.conf`:

   ```
   default-cache-ttl 43200
   max-cache-ttl 43200
   ```

   then `gpgconf --reload gpg-agent`.

4. Before each run, decrypt the file once by hand, so gpg-agent caches the passphrase. It must be typed at gpg's own prompt; `--passphrase` on the command line does not cache it.

   ```bash
   export GPG_TTY=$(tty)
   gpg -q -d ~/.zdlra/zdlra01_root.gpg >/dev/null && echo cached
   ```

   During the run, `gpg --batch` then decrypts without asking, also after the nodes reboot. If the passphrase is not cached, the ssh login fails, and preflight stops with gpg's message.

5. After the run, make gpg-agent forget the passphrase: `gpgconf --kill gpg-agent`. While it is cached, anyone logged in as the same account could decrypt the file, so keep that window to the run.


## Staging the patches (Windows PC)

The firewall stops patches from moving between hosts directly, so they go through a Windows PC. `staging/Copy-ZdlraPatches.ps1` does the first hop, from a ZDLRA to the PC. It uses the OpenSSH client built into Windows.

```powershell
.\staging\Copy-ZdlraPatches.ps1 -ZdlraName zdlra01 -SshHost zdlra01db01 -RemotePath /radump/patches
```

The script:

1. Connects to the ZDLRA and checks that the folder exists, holds at least one `.zip`, and holds every file in the manifest (for example the precheck script). If anything is missing, it stops before zipping.
2. Checks free space on the ZDLRA and on the PC.
3. Zips the whole folder on the ZDLRA in `-RemoteWorkDir` (default `/radump`). It uses `zip -0` (stored, because patch zips are already compressed), or `tar` if zip is not installed.
4. Downloads the archive with `scp` to `C:\ZDLRA\staging\<ZdlraName>\`.
5. Checks that the size and SHA-256 match the values from the ZDLRA and that the archive opens. It writes `<archive>.sha256` in `sha256sum` format.
6. Deletes the archive on the ZDLRA. Pass `-KeepRemoteArchive` to leave it.

**Manifest (optional):** `staging/manifests/<ZdlraName>.txt` lists one path per line, relative to the remote folder. See `staging/manifests/example.txt`. Real manifests are in `.gitignore`.

Each step opens its own SSH connection, so set up key authentication (`-SshKey`). Otherwise you type the password several times. For other options, run `Get-Help .\staging\Copy-ZdlraPatches.ps1 -Full`.

### Staging on the appliances (jump server)

Copy the archive and its `.sha256` file to a Linux jump server that can reach the appliances. Then run `staging/zdlra_stage.sh` there for one or more appliances:

```bash
# Dry run for two appliances
./staging/zdlra_stage.sh -a ~/patches.zip -z zdlra01 -z zdlra02

# Real run; carry on to the next appliance if one fails
./staging/zdlra_stage.sh -a ~/patches.zip -z zdlra01 -z zdlra02 --keep-going --execute
```

| Step | What it does, for each appliance |
|------|--------------|
| verify | Checks the archive's SHA-256 against the `.sha256` file, once, on the jump server |
| nodes | Finds the compute nodes in `staging/appliances.conf`. An appliance that is not listed stops the run, because the appliance name is not a host |
| distribute | Copies the archive to `/radump/patches.zip` on every node, skipping nodes that already have an identical copy. An older `patches.zip` there is backed up as `patches.zip.<date>.bak`, or overwritten if `OLD_VERSION_ACTION=overwrite`. With `--relay`, it copies to the first node only, and that node copies on to the others |
| check | On every node: verifies the SHA-256 and free space. Nodes already staged with this archive are skipped from here on |
| extract | Unzips it in `/radump` on every node. The zip holds one top folder, so this gives `/radump/patches/`; an older `/radump/patches/` is backed up or replaced first. A zip without a single top folder is unzipped into `/radump/patches_zip/` instead |
| configure | On every node: checks that every patch file named in the conf file's `FILES_*` settings is in `/radump/patches/patches/`, then rewrites the component settings in `/radump/patches/conf/patch.conf_<SR>` for this appliance. The original is kept as `.orig` and the change is logged |
| unzip | Unzips into `/radump/patches/tmp/`: the db_server_patch (2nd file of `FILES_YUM`) on every node, and the cell patch (`FILES_CELL`) and switch patch (`FILES_SWITCH`) on the first node. The computepatch (1st file of `FILES_YUM`) stays in `patches/` and is checked to be there. Each setting's archives are integrity-tested before any is unzipped |
| move | Moves the 3 `FILES_RA` files to `/raacfs/raadmin/tmp/`. That's ACFS, shared by the nodes, so the move runs once from the first node and the others check the files are there. An identical file already there is left alone; a different one is backed up (oldest backup kept) or replaced |
| identify | Finds the ZDLRA software among the `FILES_RA` files: the one zip with `ra_automation` `.pl` files. The other two are the GI and DB gold images, in their `FILES_RA` order (normally GI, DB, software; another position only gives a warning). No such zip, or more than one, stops staging |
| record | Writes `/radump/patches/ZDLRA_STAGED.txt` on every node, last. It includes `ra_release=` (the ZDLRA software) and `ra_gold_images=` (GI, DB) for the RA upgrade. These are where staging put them; the precheck later moves the gold images to `/radump`. If any step above fails, the node isn't marked as staged, and the next run starts over |

**Before touching any node**, the jump server reads `patch.conf_<SR>` from the zip and checks that every file its `FILES_*` settings name (plus `STAGE_FILE` and `FRAMEWORK_FILE`) is in `patches/patches/`. It then works out each appliance's component settings and shows them as old → new:

The values come from the appliance itself, read on the first compute node:

| Setting | Source |
|---|---|
| `COMPUTE_NODE` | `/root/dbs_group` |
| `COMPUTE_NODE_01`, `CELL_PATCH_LAUNCH_NODE` | First line of `/root/dbs_group` |
| `CELL_NODE` | `/root/cell_group` |
| `SWITCHES`, `IB_SWITCHES` | The switch group file. On a RoCE rack, both hold the RoCE switch names |
| `SWITCH_TYPE` | Network interface names: `re*` means `roce`, `ib*` means `IB` |
| `RA_DATABASE` | The database's pmon process: `ora_pmon_<db><n>` with the instance number cut off. More than one database is refused |

- **Missing group files:** if a group file is missing or empty, the script **pauses**. It names the files to create on that node, waits for you to press Enter, and checks again; type `q` to stop. With no terminal attached, it stops instead.
- **Mismatch check:** `dbs_group` must list the compute nodes being staged. If it doesn't, the appliance is refused.
- **Overrides:** `staging/components/<appliance>.conf` can override any value (see `components/example.conf`). Each command can be changed in `zdlra_stage.conf` (`COMPONENT_CMDS`).

If any value can't be found, the appliance is refused, so a conf file never keeps another appliance's components.

> **Admin switch on X8 and below:** on an InfiniBand rack, the admin switch is a different type from the IB switches. The script does not handle it: it warns, and **manual changes are required for the admin switch.**

**Older versions:** with `OLD_VERSION_ACTION=backup` (the default), the first older `patches.zip` and `/radump/patches/` are kept as `<name>.<date>.bak`. After that, only that oldest backup is kept.

Running the same archive again is safe, because nodes that are already staged are skipped. That holds after a precheck too: gold images it has moved on to `/radump` (`FILE_ALT_DIR`) don't count as missing. Staging refuses to start on a node with a patch run active. The archive is copied as `patches.zip.part`, and only gets its name once its SHA-256 is right. At the end, the script prints a summary marking each appliance OK or FAILED. The jump server needs SSH access to the nodes without a password; the user is `root` by default and you can change it with `-u`. See `staging/appliances.conf.example` for the inventory format. Real inventories are in `.gitignore`.

## Before you use it

- Read the README that comes with your patch bundle, and the current Oracle note on ZDLRA patching and upgrades on My Oracle Support. Check every `racli` command in the script against them, because the steps can change between releases.
- Run it as `root` on the first compute node.
- Remove every `TODO` that applies to your environment.

## Roadmap

- [x] Call an external precheck script and fail on errors
- [x] Replication and incoming-backup SQL (no wait for replication already in progress, by choice)
- [x] Verify the bundle checksum (in staging)
- [x] Staging unzips `patches.zip` in `/radump` and rewrites `patch.conf_<SR>` for the appliance; the patch script relies on the staged record (the `stage` phase is gone)
- [x] Unzip the compute, cell and switch patches into `tmp/`, and move the RA patches to `/raacfs/raadmin/tmp`
- [ ] What to do with the `FILES_PATCHBASE`, `STAGE_FILE` and `FRAMEWORK_FILE` files, if anything
- [x] RA software upgrade (3 steps, as root on node 1): the `ra_preinstall`, `ra_alter` and `ra_update` phases, each run through `run_detached`, like `patchmgr`, so nothing can cut it short:
  - [x] Step 1, pre-install: `racli run preinstall --zdlra_release_file=/raacfs/raadmin/tmp/<zip>`.
    - Success: the output reaches `End: ra_preinstall post cleanup`, every `CHECK:`/`HOST:` line says PASS, and it writes `/root/.ra_preinstall.install`.
    - The precheck rolls back the RPM that pre-install installs. So pre-install must run after the precheck, in the window, never ahead of it. Any later precheck run (for example a recheck before continuing) undoes it again, and pre-install must then run again before `alter`.
    - The release zip is the ZDLRA software, which staging finds and records as `ra_release=` (see "identify" above).
  - [x] Step 2, alter: `racli alter appliance --online_updates --gold_images_path=/radump/`.
    - It validates the gold images and installs the new grid and DB homes (about 13 min in one sample).
    - Success: the output reaches `End: Alter Appliance`, prints the new home paths, and ends with "Please run 'racli update appliance' to finish patch process".
  - [x] Step 3, update: `racli update appliance --ignore_incidents` (always with `--ignore_incidents`). It runs Patch Appliance step 1 (prechecks) and step 2 (stops services, switches homes, installs the patch, datapatch, OS/AHF updates, re-enables services).
    - Success: the output reaches `End: Patch Recovery Appliance - Step [Patch]`.
    - On an error it stops; running it again carries on from where it failed. About 2h in one sample.
    - If step 2 wasn't run first, `update` runs Alter Appliance itself.
  - All three run in the maintenance window. Step 2 doesn't need to run ahead of it.
  - `FILES_RA` is the GI gold image, the DB gold image and the ZDLRA software, in that order. Staging moves all three to `/raacfs/raadmin/tmp`; the precheck then moves the gold images to `/radump`, which is why `alter` uses `--gold_images_path=/radump/`. Before `alter`, check that both gold images (named in `ra_gold_images=`) are in `/radump`.
  - [x] Continue after a failure (see "Continuing after a failure" above):
    - The node records each finished phase, and `zdlra_patch.sh --continue --run-id <id>` skips them, reruns the one that failed, and carries on. For `update`, `racli` resumes on its own.
    - `zdlra_patch_run.sh --continue <run id>` does the same from the jump server. It reuses the blackout and the suspended OEM jobs from the first attempt, then watches, resumes jobs and ends the blackout as usual.
    - The approval must still be valid (today 24h), possibly with a separate limit for continuing.
    - All three `racli` steps (`preinstall`, `alter`, `update`) can be run again after a failure, so continuing simply reruns the failed one.
    - If continuing reruns the precheck, it also marks pre-install as not done, so pre-install runs again (the precheck rolled back its RPM).
- [x] Check success markers in the logs after each step
- [ ] Wait for services after step 2, with a timeout
- [ ] Wider before/after comparison (CRS resources, policies, replication)
- [x] Operator approval of the precheck, and background runs
- [ ] Email or webhook notification (most useful for background runs)
- [x] Version table after patching (`postcheck`), shown in the report
- [ ] Backups and replication arrive after patching (`verify`): the two queries are still to be filled in
- [x] Exadata infrastructure patching with `patchmgr`. The order in the window is: RA upgrade, cells, compute, switches. The node runs the RA upgrade, then `cells`; the jump server then runs `compute`; then the node runs `switches`:
  - [x] Storage cells (`cells` phase; non-rolling on ZDLRA, the command is still to be checked in testing)
  - [x] Compute nodes (`compute`, from the jump server; see "Compute nodes" above). Both passes are run from the jump server, with each `patchmgr` detached on the node so nothing can cut it short:
    - Pass 1: on node 1, `patchmgr -dbnodes` (the other nodes) `-precheck ... -nomodify_at_prereq`, then `-upgrade`. Node 2 reboots.
    - Pass 2: on node 2, the same against node 1. Node 1 reboots.
    - Both run from the db_server_patch folder after `unzip -q dbnodeupdate.zip`, with `-log_dir auto`, `-target_version` set to `TARGET_COMPUTE_VERSION`, and `-iso_repo` set to the full path of the computepatch (1st `FILES_YUM` file). Afterwards `dcli ... imageinfo -ver` must show the target.
    - Order: after the cells. `db_nodes`: a per-run file with only the node being patched. After each pass, the image version is checked, and `NODE_READY_CMD` must succeed on the node that rebooted before the next pass starts.
    - To revisit: `SUCCESS WITH WARNING(S)` carries on for now (`COMPUTE_PAUSE_ON_WARNINGS=0`), since the prechecks were already reviewed
  - [x] RoCE switches (`switches` phase): `--roceswitch-precheck`, then `--upgrade`, with `/root/switch_group`
  - [ ] Admin switches (`admin_switches` phase): placeholder, with copies of the RoCE commands; the real ones are still to be added
  - [ ] InfiniBand switches (X8 and below): not automated; the `switches` phase skips them with a warning
  - [x] Check each switch is on `TARGET_SWITCH_VERSION` after the upgrade

## Disclaimer

This is not an Oracle product and Oracle does not support it. Use it at your own risk, and test it on a non-production appliance first.

## License

MIT. See [LICENSE](LICENSE).
