#!/usr/bin/env bash
#
# zdlra_patch.sh - phased automation for Zero Data Loss Recovery Appliance (ZDLRA) patching
#
# STATUS: not yet run on a real appliance (see docs/testing-notes.md). Real commands run
# only with --execute. Check each racli command against the README that ships with your
# patch and the current Oracle patching note before use.
#
# Usage:
#   ./zdlra_patch.sh [options] <phase> [<phase> ...]
#   ./zdlra_patch.sh [options] all
#   ./zdlra_patch.sh --status [--run-id ID]
#
# Phases (run in this order by "all"; phases you list must keep this order):
#   precheck    appliance health and the external precheck script, then operator approval
#   quiesce     pause replication, wait for incoming backups
#               to finish (needs an approved precheck)
#   snapshot    save configuration and state so you can compare after patching
#   ra_preinstall  racli run preinstall with the ZDLRA software from the staged
#               record (ra_release=). Must follow the precheck: the precheck rolls
#               back the RPM it installs
#   ra_alter    racli alter appliance --online_updates, with the gold images the
#               precheck put in /radump: installs the new grid and DB homes
#   ra_update   racli update appliance --ignore_incidents: patches the appliance
#               (about 2 hours). The three racli steps need an approved precheck,
#               run in screen sessions of their own and are never cut short
#   cells       patch the storage cells with patchmgr from the cell patch folder,
#               then check every cell is on TARGET_CELL_VERSION (needs an approved
#               precheck)
#   switches    upgrade the RoCE switches with patchmgr from the switch patch folder
#               (--roceswitch-precheck, then --upgrade); InfiniBand racks are skipped
#               with a warning (needs an approved precheck). The jump server upgrades
#               the compute nodes between cells and switches
#   admin_switches  upgrade the admin switches. TODO(site): placeholder, with copies of the
#               RoCE commands; a real run skips it until ADMIN_SWITCH_ENABLED=1
#   postcheck   rerun health checks, compare with the snapshot, and show a table of
#               every component's version against its target (RA, compute nodes,
#               cells, switches); a compute node, cell or switch on another version
#               fails it
#   resume      resume the replication that quiesce paused
#   report      write a summary of this run, with the version table
#   verify      after the OEM backup jobs are resumed: wait for new backups to
#               arrive, and replication too if this run paused it (up to
#               VERIFY_TIMEOUT_MINUTES). Nothing arriving in time is a warning only.
#               The jump server runs it after resuming the jobs and ending the blackout
#
# Options:
#   -c, --config FILE   config file (default: ./zdlra_patch.conf)
#   -x, --execute       run commands for real (default is dry run)
#   -y, --yes           do not prompt before patch steps (precheck approval is still asked)
#   -b, --background    after precheck approval, run the remaining phases detached
#                       from the terminal, with no further prompts
#   -d, --detach        run only the precheck, detached from the terminal; approve it
#                       afterwards with --approve (for long prechecks)
#   -a, --approve       review and approve the precheck of --run-id ID (after --detach)
#   -r, --run-id ID     continue an existing run (reuses its folder and approval)
#       --continue      with --run-id: skip the phases this run already finished, so
#                       the one that failed runs again (racli update carries on where
#                       it stopped). Rerunning the precheck marks ra_preinstall as not
#                       done, because the precheck rolls back what it installed
#   -s, --status        show the state of the latest run, or of --run-id ID
#       --report        show the report of the latest run, or of --run-id ID
#       --list-phases   print the phase names, in order (for the jump server's checks)
#       --check-approval  with --run-id: exit 0 only if the run's approval is still good
#       --skip-backup-wait  quiesce does not wait for incoming backups to finish
#       --expect-compute    this run upgrades the compute nodes (the jump server passes
#                       it), so one off target fails the version table; without it,
#                       that is a warning, as this script does not upgrade them
#   -h, --help          show this help

set -Eeuo pipefail

SCRIPT_NAME="$(basename "$0")"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_PATH="${SCRIPT_DIR}/${SCRIPT_NAME}"
VERSION="0.8.0"

ALL_PHASES=(precheck quiesce snapshot ra_preinstall ra_alter ra_update cells switches admin_switches postcheck resume report verify)

# ---------------------------------------------------------------------------
# Defaults (override in the config file)
# ---------------------------------------------------------------------------
CONFIG_FILE="${SCRIPT_DIR}/zdlra_patch.conf"
DRY_RUN=1
ASSUME_YES=0
BACKGROUND=0
DETACH=0
APPROVE_MODE=0
BG_CHILD=0                      # set internally on the detached process
STATUS_MODE=0
APPROVAL_CHECK_MODE=0
PHASE_SKIPPED=0                 # set by a phase that did nothing this time, so it isn't recorded as done
RUN_NEW=0                       # 1 = this invocation created the run's folder
EXPECT_COMPUTE=0
REPORT_MODE=0
FINAL_STATUS=""                 # status to record on success instead of "completed"
PRESERVE_STATUS=0               # 1 = a failure now leaves the run's status unchanged
SKIP_BACKUP_WAIT=0
CONTINUE=0

RACLI="/opt/oracle.RecoveryAppliance/bin/racli"
# The Oracle precheck, the racli upgrade steps and patchmgr run in screen sessions; a
# node without screen refuses to start them.
SCREEN="screen"
# Written by staging/zdlra_stage.sh once the patches and precheck are in place.
# It names the archive and the patch.conf_<SR> it set up (patch_conf=...).
STAGED_RECORD="/radump/patches/ZDLRA_STAGED.txt"
WORK_DIR="/radump/zdlra_patch_runs"
MIN_FREE_GB=50                  # free space needed in WORK_DIR's filesystem
REQUIRED_USER="root"

# External precheck script (e.g. the Oracle-supplied precheck). Not shipped in this repo.
# Oracle's precheck, run as ./precheck from its own folder. In PRECHECK_ARGS,
# {sr_number} is SR_NUMBER= from the conf file staging set up, and {patch_conf} is
# that conf file's path (both via the staged record).
PRECHECK_SCRIPT="/radump/patches/bin/precheck"   # full path; empty = skip with a warning
PRECHECK_ARGS=(-srnumber={sr_number})
PRECHECK_CWD=""                 # folder to run it from; empty = the script's own folder
# Added for the actual patching event (a run with --execute), not for dry runs.
PRECHECK_EVENT_ARGS=(-recheck_all)
PRECHECK_WARN_MINUTES=60        # a warning only: the precheck is never stopped
PRECHECK_SUMMARY_HEADER="FAILURE SUMMARY"   # failures are read from after this line
PRECHECK_FAIL_PATTERN='\[FAIL\]'            # extended regex for a failure line
PRECHECK_WARN_PATTERN='\[WARN\]'            # extended regex for a warning line
PRECHECK_WAIVERS=()             # failure names (substrings) accepted as known; logged, not fatal
PRECHECK_FAIL_ON_WARN=0         # 1 = treat warnings like failures (waivers apply)
PRECHECK_REQUIRED=1             # 1 = stop if PRECHECK_SCRIPT is not set
PRECHECK_REQUIRE_APPROVAL=1     # 1 = operator must type APPROVE after the precheck
PRECHECK_APPROVAL_MAX_AGE_HOURS=24   # patch steps refuse an approval older than this
POSTCHECK_RERUN_PRECHECK=1      # 1 = run the same script again after patching

# RA software upgrade (ra_preinstall, ra_alter, ra_update). In the arguments,
# {ra_release} is the ZDLRA software zip from the staged record (ra_release=) and
# {gold_images_path} is RA_GOLD_IMAGES_PATH. Each step runs in a screen session of its
# own and is never stopped by this script; past its WARN minutes a warning is logged.
RA_PREINSTALL_ARGS=(run preinstall --zdlra_release_file={ra_release})
RA_PREINSTALL_SUCCESS="End: ra_preinstall post cleanup"
RA_PREINSTALL_FAIL_RE='(CHECK|HOST):.*FAIL'     # any such line fails the step
RA_PREINSTALL_DONE_FILE="/root/.ra_preinstall.install"   # written by a good preinstall
RA_PREINSTALL_WARN_MINUTES=60
# The precheck moves the gold images (the first two FILES_RA files) here.
RA_GOLD_IMAGES_PATH="/radump/"
RA_ALTER_ARGS=(alter appliance --online_updates --gold_images_path={gold_images_path})
RA_ALTER_SUCCESS="End: Alter Appliance"
RA_ALTER_WARN_MINUTES=60        # about 13 minutes in one sample
RA_UPDATE_ARGS=(update appliance --ignore_incidents)
RA_UPDATE_SUCCESS="End: Patch Recovery Appliance - Step [Patch]"
RA_UPDATE_WARN_MINUTES=240      # about 2 hours in one sample

# Storage cells (cells phase). Runs from the first compute node, in the folder the
# cell patch (FILES_CELL) unzipped to under /radump/patches/tmp; the folder's name is
# read from the zip, as it changes with every release.
CELL_GROUP_FILE="/root/cell_group"
CELL_PATCH_TMP_DIR="/radump/patches/tmp"     # where staging unzipped the cell patch
CELL_PATCH_FILES_DIR="/radump/patches/patches"
# Before the patch: the prereq check. Only if it fails: these steps, in order, then the
# prereq check again; a second failure stops for review.
CELL_PREREQ_STEP=-patch_check_prereq
CELL_RECOVERY_STEPS=(-reset_force -cleanup)
# Added to "patchmgr -cells <group> -patch", e.g. (-ignore_alerts) or
# (-smtp_from "addr" -smtp_to "addr1 addr2").
CELL_PATCH_EXTRA_ARGS=()
# patchmgr is never stopped by this script; past this long a warning is logged.
CELL_PATCH_WARN_MINUTES=360     # per patchmgr command (about 2 hours for 17 cells)
# -ignore_alerts is not needed (checked by the site), so nothing is added by default.
DCLI="dcli"

# RoCE switches (switches phase). Runs from the first compute node, in the folder the
# switch patch (FILES_SWITCH) unzipped to under /radump/patches/tmp, e.g.
# patch_switch_24.1.14.0.0.250706; the folder's name is read from the zip.
SWITCH_GROUP_FILE="/root/switch_group"         # the RoCE switches, one per line
SWITCH_PATCH_TMP_DIR="/radump/patches/tmp"
SWITCH_PATCH_FILES_DIR="/radump/patches/patches"
SWITCH_PRECHECK_ARGS=(--upgrade --roceswitch-precheck)   # about 12 minutes in one sample
SWITCH_UPGRADE_ARGS=(--upgrade)
SWITCH_PATCH_WARN_MINUTES=180   # per patchmgr command; a warning only, never stopped
# After the upgrade, each switch's version must contain TARGET_SWITCH_VERSION from the
# conf file. This command prints a switch's version; {switch} is its name. A switch
# that cannot be read gives a warning; one that is read but not on the target fails.
SWITCH_VERSION_CMD=(ssh -o BatchMode=yes -o ConnectTimeout=15 admin@{switch} "show version")

# Admin switch (admin_switches phase, after switches). TODO(site): the commands below are
# only copies of the RoCE ones, to be replaced with the real admin switch commands. A real
# run skips this phase, with a warning, until ADMIN_SWITCH_ENABLED=1. {group} is the group
# file. Each command runs as ./patchmgr <args> from the switch patch folder. If it no longer
# uses --roceswitches, also add its option to find_long_command here and to
# step_no_active_run in staging, so a running one is still detected.
ADMIN_SWITCH_ENABLED=0
ADMIN_SWITCH_GROUP_FILE="/root/admin_switch_group"   # the admin switches, one per line
ADMIN_SWITCH_PRECHECK_ARGS=(--roceswitches {group} --upgrade --roceswitch-precheck)
ADMIN_SWITCH_UPGRADE_ARGS=(--roceswitches {group} --upgrade)

# SQL on the appliance, as the raAutomation account (see the config example).
SQLPLUS="sqlplus"
# Root over plain ssh has no Oracle environment, and the DB home changes during
# ra_update. So by default each SQL step finds them from the running database: the SID
# from its ora_pmon_<sid> process, the home from that process's binary. Set these only
# if that doesn't work.
RA_ORACLE_HOME=""
RA_ORACLE_SID=""
RA_SQL_CONNECT=""               # e.g. raAutomation/<password>; empty = SQL steps not set up
# Each query prints one value per line; the count queries print a single number.
# {server} in the statements is a remote_ra_dbname from REPLICATION_SERVERS_SQL.
# Replication to pause: every running upstream or paired replication server.
REPLICATION_SERVERS_SQL="select remote_ra_dbname from ra_replication_pair where upper(replication_server_state) = 'RUNNING' and upper(replication_server_role) in ('UPSTREAM','PAIRED');"
# Shown in the precheck review: every replication server with its state and role.
REPLICATION_STATUS_SQL="select remote_ra_dbname || '  state=' || replication_server_state || '  role=' || replication_server_role from ra_replication_pair;"
# Pause/resume each one by its remote_ra_dbname.
REPLICATION_PAUSE_SQL="begin dbms_ra.pause_replication_server(replication_server_name => '{server}'); end;"
REPLICATION_RESUME_SQL="begin dbms_ra.resume_replication_server(replication_server_name => '{server}'); end;"
# Incoming backups: active RMAN sessions on the appliance database, on all instances
# (idle sessions that are only connected are not counted).
ACTIVE_BACKUPS_SQL="select count(*) from gv\$session s where s.status = 'ACTIVE' and (lower(s.program) like '%rman%' or lower(s.module) like '%rman%');"
# The same sessions, one per line: shown in the precheck review and when the wait gives up.
ACTIVE_BACKUPS_LIST_SQL="select 'inst=' || s.inst_id || ' sid=' || s.sid || ',' || s.serial# || '  ' || s.program || '  machine=' || s.machine || '  event=' || s.event || '  wait=' || s.seconds_in_wait || 's' from gv\$session s where s.status = 'ACTIVE' and (lower(s.program) like '%rman%' or lower(s.module) like '%rman%') order by s.inst_id, s.sid;"
QUIESCE_POLL_SECONDS=60
QUIESCE_TIMEOUT_MINUTES=120     # give up waiting after this long
QUIESCE_WAIT_FOR_BACKUPS=1      # 0 = do not wait for incoming backups (same as --skip-backup-wait)
QUIESCE_ALLOW_UNCONFIGURED=0    # 1 = a real run may continue with these SQL settings empty

# verify phase: after patching, new backups (and replication, if this run paused it)
# must arrive. Each query prints one number; {since} becomes
# to_date('<time>', 'YYYY-MM-DD HH24:MI:SS'), the time the resume phase ran (or, without
# it, when verify started). An empty query is not checked (a warning).
# TODO(site): both queries are still to be filled in.
VERIFY_BACKUPS_SQL=""           # backups received since {since}
VERIFY_REPLICATION_SQL=""       # replication completed since {since}
VERIFY_POLL_SECONDS=300
VERIFY_TIMEOUT_MINUTES=210      # archivelog backups run every 3 hours; then a warning only

RUN_ID=""
RUN_DIR=""
LOG_FILE=""
LOCK_FILE="/tmp/zdlra_patch.lock"
LOCK_HELD=0
LOCK_HANDED_OFF=0
CURRENT_PHASE="setup"
BG_PHASES=()

# ---------------------------------------------------------------------------
# Logging and helpers
# ---------------------------------------------------------------------------
log()  { local lvl="$1"; shift; printf '%s [%-5s] %s\n' "$(date '+%F %T')" "$lvl" "$*" | tee -a "${LOG_FILE:-/dev/null}" >&2; }
info() { log INFO "$@"; }
warn() { log WARN "$@"; }
err()  { log ERROR "$@"; }
die()  { err "$@"; exit 1; }

# Print the comment block at the top of this file.
usage() { awk 'NR > 2 && /^#/ { sub(/^# ?/, ""); print; next } NR > 2 { exit }' "$0"; }

# Read-only commands run even in dry-run mode so prechecks give real answers.
run_ro() {
    info "[read] $*"
    "$@" 2>&1 | tee -a "$LOG_FILE"
    return "${PIPESTATUS[0]}"
}

confirm() {
    (( ASSUME_YES || DRY_RUN )) && return 0
    local reply=""
    read -r -p "$1 [type YES to continue]: " reply || true    # no input counts as "no"
    [[ "$reply" == "YES" ]] || die "Aborted by operator."
}

# Is this pid alive and one of ours? After a reboot, a saved pid may belong to something
# else. Where its command line can't be read, being alive has to do.
pid_is_ours() {
    local pid="$1" cmd
    [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null || return 1
    cmd="$(tr '\0' ' ' 2>/dev/null < "/proc/${pid}/cmdline" || true)"
    [[ -z "$cmd" ]] && return 0
    [[ "$cmd" == *"$SCRIPT_NAME"* || "$cmd" == *patchmgr* || "$cmd" == *racli* || "$cmd" == *precheck* ]]
}

# One-line state of the run in <run dir>/status, read by --status.
set_status() {
    [[ -n "$RUN_DIR" && -d "$RUN_DIR" ]] || return 0
    printf '%s  %s\n' "$(date '+%F %T')" "$*" > "${RUN_DIR}/status"
}

on_error() {
    err "Failed at line $1 (exit $2). Log: ${LOG_FILE:-none}"
}
trap 'on_error $LINENO $?' ERR

# Record the outcome in the run's status. A failure is recorded only when a phase had
# started: an invocation that stops during setup (e.g. the lock is held by a running
# job) or on a refused approval check must not overwrite the status of the run.
on_exit() {
    local rc=$?
    # A detached command (patchmgr, racli) still running: leave it, say so, hand it the lock.
    if (( ! STATUS_MODE && ! LOCK_HANDED_OFF )) && detached_leave_running; then
        return
    fi
    if (( ! STATUS_MODE && ! LOCK_HANDED_OFF )); then
        if (( rc == 0 )); then
            if [[ -n "$FINAL_STATUS" ]]; then set_status "$FINAL_STATUS"
            elif (( ! PRESERVE_STATUS )); then set_status "completed"; fi
        elif [[ "$CURRENT_PHASE" != setup ]] && (( ! PRESERVE_STATUS )); then
            set_status "failed in ${CURRENT_PHASE} (exit $rc)"
        fi
    fi
    if (( LOCK_HELD && ! LOCK_HANDED_OFF )); then rm -f "$LOCK_FILE"; fi
    # Refused before taking the lock: leave no empty run, which --status would show as latest.
    if (( RUN_NEW && ! LOCK_HELD )) && [[ -n "$RUN_DIR" ]]; then rm -rf -- "$RUN_DIR"; fi
}
trap on_exit EXIT
# Stopped by a signal: exit non-zero, or on_exit would record the run as completed.
script_signal_traps() {
    trap 'exit 130' INT
    trap 'exit 143' TERM
    trap 'exit 129' HUP
}
script_signal_traps

# Take the lock. A detached process takes it over from the process that started it:
# that process writes the detached pid into the lock before exiting, so the lock is
# never left looking stale in between. A lock whose process is gone is stale.
acquire_lock() {
    if [[ -e "$LOCK_FILE" ]]; then
        local owner
        owner="$(cat "$LOCK_FILE" 2>/dev/null || true)"
        if [[ -n "${ZDLRA_LOCK_FROM:-}" && ( "$owner" == "$ZDLRA_LOCK_FROM" || "$owner" == "$$" ) ]]; then
            info "Taking over the lock from pid $owner."
        elif pid_is_ours "$owner"; then
            die "Lock file $LOCK_FILE is held by running pid $owner. Is another run active?"
        else
            warn "Removing stale lock file $LOCK_FILE (pid ${owner:-?} is not running)."
        fi
    fi
    echo $$ > "$LOCK_FILE"
    LOCK_HELD=1
    [[ -z "$RUN_DIR" ]] || echo $$ > "${RUN_DIR}/owner.pid"
}

# Phases this run has finished (real runs only), one per line in <run dir>/phases_done,
# so --continue can skip them.
phase_done() { [[ -f "${RUN_DIR}/phases_done" ]] && grep -qxF "$1" "${RUN_DIR}/phases_done"; }
phase_mark_done() {
    (( DRY_RUN )) && return 0
    phase_done "$1" || echo "$1" >> "${RUN_DIR}/phases_done"
    # Done now, even if an earlier attempt skipped it.
    if grep -qxsF "$1" "${RUN_DIR}/phases_skipped"; then
        { grep -vxF "$1" "${RUN_DIR}/phases_skipped" || true; } > "${RUN_DIR}/phases_skipped.tmp"
        mv -f "${RUN_DIR}/phases_skipped.tmp" "${RUN_DIR}/phases_skipped"
    fi
}
# A phase that ran but did nothing, this time: not done, so --continue looks at it again.
phase_mark_skipped() {
    (( DRY_RUN )) && return 0
    grep -qxsF "$1" "${RUN_DIR}/phases_skipped" || echo "$1" >> "${RUN_DIR}/phases_skipped"
}

# Would this phase still do nothing, with the settings as they are now?
phase_still_skips() {
    case "$1" in
        admin_switches) (( ! ADMIN_SWITCH_ENABLED )) || [[ "$(switch_type || true)" == ib ]] ;;
        switches)       [[ "$(switch_type || true)" == ib ]] ;;
        *)              return 1 ;;
    esac
}

# The phases recorded as skipped that still would be, space-separated. One that wouldn't
# any more, such as admin_switches once enabled, is left out, so it counts as not done.
# $1 = run folder
phases_still_skipped() {
    local p out=""
    while IFS= read -r p; do
        [[ -n "$p" ]] && phase_still_skips "$p" && out+="$p "
    done < <(cat "${1}/phases_skipped" 2>/dev/null || true)
    echo "${out% }"
}
phase_undone() {
    phase_done "$1" || return 0
    sed -i "/^$1\$/d" "${RUN_DIR}/phases_done"
    info "$1 is marked as not done: it runs again."
}

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
phase_index() {
    local i
    for i in "${!ALL_PHASES[@]}"; do
        [[ "${ALL_PHASES[$i]}" == "$1" ]] && { echo "$i"; return 0; }
    done
    return 1
}

parse_args() {
    PHASES=()
    while (( $# )); do
        case "$1" in
            -c|--config)     CONFIG_FILE="$2"; shift 2 ;;
            -x|--execute)    DRY_RUN=0; shift ;;
            -y|--yes)        ASSUME_YES=1; shift ;;
            -b|--background) BACKGROUND=1; shift ;;
            -d|--detach)     DETACH=1; shift ;;
            -a|--approve)    APPROVE_MODE=1; shift ;;
            -r|--run-id)     RUN_ID="$2"; shift 2 ;;
            --skip-backup-wait) SKIP_BACKUP_WAIT=1; shift ;;
            --expect-compute) EXPECT_COMPUTE=1; shift ;;
            --continue)      CONTINUE=1; shift ;;
            -s|--status)     STATUS_MODE=1; shift ;;
            --report)        STATUS_MODE=1; REPORT_MODE=1; shift ;;
            --check-approval) STATUS_MODE=1; APPROVAL_CHECK_MODE=1; shift ;;
            --list-phases)   printf '%s\n' "${ALL_PHASES[@]}"; exit 0 ;;
            --bg-child)      BG_CHILD=1; ASSUME_YES=1; shift ;;
            -h|--help)       usage; exit 0 ;;
            all)             PHASES+=("${ALL_PHASES[@]}"); shift ;;
            -*)              die "Unknown option: $1" ;;
            *)               PHASES+=("$1"); shift ;;
        esac
    done
    (( STATUS_MODE )) && return 0
    if (( APPROVE_MODE )); then
        [[ -n "$RUN_ID" ]] || die "--approve needs --run-id ID"
        (( ${#PHASES[@]} == 0 )) || die "--approve takes no phases."
        return 0
    fi
    (( ${#PHASES[@]} )) || { usage; exit 1; }
    (( ! CONTINUE )) || [[ -n "$RUN_ID" ]] || die "--continue needs --run-id ID"
    if (( DETACH )); then
        [[ "${PHASES[*]}" == precheck ]] || die "--detach runs the precheck only: $SCRIPT_NAME --detach precheck"
        (( ! BACKGROUND )) || die "Use --detach or --background, not both."
    fi
    local p idx last=-1
    for p in "${PHASES[@]}"; do
        idx="$(phase_index "$p")" || die "Unknown phase: $p"
        (( idx > last )) || die "Phases must be listed once each, in this order: ${ALL_PHASES[*]}"
        last=$idx
    done
}

load_config() {
    if [[ -f "$CONFIG_FILE" ]]; then
        # shellcheck source=/dev/null
        source "$CONFIG_FILE"
        config_password_check
        [[ -z "${CELL_PREP_STEPS[*]+x}" ]] || warn "CELL_PREP_STEPS in $CONFIG_FILE is no longer used: see CELL_PREREQ_STEP and CELL_RECOVERY_STEPS."
        [[ -z "${PRECHECK_TIMEOUT+x}" ]] || warn "PRECHECK_TIMEOUT in $CONFIG_FILE is no longer used: the precheck is never stopped (PRECHECK_WARN_MINUTES only warns)."
    else
        warn "Config file $CONFIG_FILE not found; using built-in defaults."
    fi
    CONFIG_FILE="$(cd "$(dirname "$CONFIG_FILE")" && pwd)/$(basename "$CONFIG_FILE")"
}

# RA_SQL_CONNECT may hold a password (user/password): then only root should be able
# to read the config. Warn if group or others can read it.
config_password_check() {
    [[ "$RA_SQL_CONNECT" == [!/]*/?* ]] || return 0
    local mode
    mode="$(stat -c %a "$CONFIG_FILE" 2>/dev/null)" || return 0
    if (( (8#$mode & 8#077) != 0 )); then
        warn "$CONFIG_FILE holds a password (RA_SQL_CONNECT) but has mode $mode; run: chmod 600 $CONFIG_FILE"
    fi
}

init_run() {
    if [[ -n "$RUN_ID" ]]; then
        RUN_DIR="${WORK_DIR}/${RUN_ID}"
        [[ -d "$RUN_DIR" ]] || die "No run folder for --run-id $RUN_ID in $WORK_DIR"
    else
        RUN_ID="$(date +%Y%m%d_%H%M%S)"
        RUN_DIR="${WORK_DIR}/${RUN_ID}"
        mkdir -p "$RUN_DIR"
        RUN_NEW=1
    fi
    LOG_FILE="${RUN_DIR}/zdlra_patch.log"
    (( ! EXPECT_COMPUTE )) || touch "${RUN_DIR}/expect_compute"
    info "$SCRIPT_NAME $VERSION  run=$RUN_ID  dry_run=$DRY_RUN  background=$BACKGROUND  phases=${PHASES[*]-}"
    (( BG_CHILD )) && info "Running detached as pid $$."
    [[ "$(id -un)" == "$REQUIRED_USER" ]] || die "Run as $REQUIRED_USER (current: $(id -un))."
    [[ -x "$RACLI" ]] || die "racli not found at $RACLI"
}

# A status that means the run's process is still at work: "running ..." or
# "pre-precheck: ..." (the precheck phase has started, Oracle's precheck not yet).
status_is_live() { [[ "$1" == *running* || "$1" == *pre-precheck* ]]; }

# The run's status. One that says it is running, but whose script and command have
# both gone (killed, reboot, a refusal after detaching), reads as failed: nothing will
# ever update it, and whoever is watching must not wait for ever. $1 = run folder.
effective_status() {
    local dir="$1" status f pid
    status="$(cat "${dir}/status" 2>/dev/null || echo unknown)"
    status_is_live "$status" || { echo "$status"; return 0; }
    for f in owner.pid detached.pid; do
        pid="$(cat "${dir}/${f}" 2>/dev/null || true)"
        pid_is_ours "$pid" && { echo "$status"; return 0; }
    done
    # Read it again: the run writes its last status before it exits, so it may have
    # finished just now. With the process gone, this reading is final.
    status="$(cat "${dir}/status" 2>/dev/null || echo unknown)"
    if status_is_live "$status"; then
        echo "failed: the run's process is gone (last status: $status)"
    else
        echo "$status"
    fi
}

# --status: show the state, background process and recent log of a run.
show_status() {
    local dir
    if [[ -n "$RUN_ID" ]]; then
        dir="${WORK_DIR}/${RUN_ID}"
    else
        dir="$(ls -1d "${WORK_DIR}"/*/ 2>/dev/null | sort | tail -1 || true)"
        dir="${dir%/}"
    fi
    [[ -n "$dir" && -d "$dir" ]] || die "No such run in $WORK_DIR: ${RUN_ID:-none yet}"
    if (( REPORT_MODE )); then
        [[ -f "${dir}/report.txt" ]] || die "Run $(basename "$dir") has no report yet."
        cat "${dir}/report.txt"
        return 0
    fi
    echo "Run:     $(basename "$dir")"
    echo "Folder:  $dir"
    echo "Status:  $(effective_status "$dir")"
    [[ -s "${dir}/phases_done" ]] && echo "Done:    $(paste -sd' ' "${dir}/phases_done")"
    local skipped
    skipped="$(phases_still_skipped "$dir")"
    [[ -z "$skipped" ]] || echo "Skipped: $skipped"
    [[ ! -f "${dir}/resumed_at" ]] || echo "Resumed: $(cat "${dir}/resumed_at")"
    if [[ -f "${dir}/background.pid" ]]; then
        local pid
        pid="$(cat "${dir}/background.pid")"
        if kill -0 "$pid" 2>/dev/null; then echo "Process: pid $pid is running"; else echo "Process: pid $pid has finished"; fi
    fi
    if [[ -f "${dir}/precheck_approval.txt" ]]; then
        echo "Approval:"
        sed 's/^/  /' "${dir}/precheck_approval.txt"
    fi
    # A long step writes to a log of its own, which reaches the run's log when it ends.
    local log="${dir}/zdlra_patch.log" step_log
    step_log="$(cat "${dir}/detached.log" 2>/dev/null || true)"
    if [[ -f "$step_log" ]]; then
        log="$step_log"
        echo "Step log: $log"
        local session
        session="$(cat "${dir}/detached.screen" 2>/dev/null || true)"
        [[ -z "$session" ]] || echo "Screen:  screen -r $session   (leave with Ctrl-A then d)"
    fi
    echo "Last log lines:"
    tail -n 15 "$log" 2>/dev/null | sed 's/^/  /'
}

# ---------------------------------------------------------------------------
# External precheck
# ---------------------------------------------------------------------------
# Write the summary lines matching a pattern to <lines_file>, and the names alone
# (everything up to the tag removed) sorted to <names_file>.
# $1 = summary text, $2 = pattern, $3 = lines_file, $4 = names_file
extract_summary_items() {
    grep -E "$2" <<<"$1" > "$3" || true
    sed -E "s/.*${2}[[:space:]]*//; s/[[:space:]]+$//" "$3" | LC_ALL=C sort -u > "$4"
}

# Log what changed between the before and after name lists.
# $1 = before names file, $2 = after names file, $3 = "failure" or "warning"
log_item_changes() {
    [[ -f "$1" ]] || return 0
    local name
    LC_ALL=C comm -13 "$1" "$2" | while IFS= read -r name; do warn "  new $3 since before patching: $name"; done
    LC_ALL=C comm -23 "$1" "$2" | while IFS= read -r name; do info "  $3 resolved by patching: $name"; done
}

# Run the external precheck script, in dry-run mode too, so a dry run gives real
# answers. It is not read-only: it installs and rolls back an RPM and moves the gold
# images. So, like patchmgr and racli, it runs in a screen session of its own and is
# never stopped by this script (run_detached).
# Failures and warnings are read from the lines after PRECHECK_SUMMARY_HEADER, e.g.
#   FAILURE SUMMARY
#   ***********************************
#   <date> [FAIL] <failure name>
#   <date> [WARN] <warning name>
# The phase fails on any failure not listed in PRECHECK_WAIVERS (and on warnings too
# when PRECHECK_FAIL_ON_WARN=1), or a non-zero exit code with no summary.
# Files written to precheck_<label>/:
#   output.txt          full output
#   failures.txt        failure lines from the summary
#   failure_names.txt   failure names only (date and tag removed), sorted
#   warnings.txt        warning lines from the summary
#   warning_names.txt   warning names only, sorted
# $1 = label for the output folder (before/after)
run_external_precheck() {
    local label="$1"
    if [[ -z "$PRECHECK_SCRIPT" ]]; then
        (( PRECHECK_REQUIRED )) && die "PRECHECK_SCRIPT is not set in the config."
        warn "PRECHECK_SCRIPT is not set; skipping external precheck."
        if [[ "$label" == before ]]; then set_status "running precheck: no external precheck set; reviewing the plan"; fi
        return 0
    fi
    [[ -x "$PRECHECK_SCRIPT" ]] || die "Precheck script not found or not executable: $PRECHECK_SCRIPT"

    local out_dir="${RUN_DIR}/precheck_${label}"
    local out_file="${out_dir}/output.txt"
    mkdir -p "$out_dir"
    # {patch_conf} -> the conf file staging set up for this appliance;
    # {sr_number} -> SR_NUMBER= in that conf file.
    local args=() a conf sr=""
    conf="$(staged_value patch_conf)"
    if [[ " ${PRECHECK_ARGS[*]-} " == *"{sr_number}"* ]]; then
        [[ -n "$conf" ]] || die "PRECHECK_ARGS uses {sr_number}, but the staged record names no patch_conf."
        [[ -f "$conf" ]] || die "Conf file from the staged record not found: $conf"
        sr="$(conf_value SR_NUMBER || true)"
        [[ -n "$sr" ]] || die "No SR_NUMBER= in $conf."
        [[ "$sr" =~ ^[A-Za-z0-9-]+$ ]] || die "Unexpected SR_NUMBER in $conf: $sr"
    fi
    for a in ${PRECHECK_ARGS[@]+"${PRECHECK_ARGS[@]}"}; do
        if [[ "$a" == *"{patch_conf}"* ]]; then
            [[ -n "$conf" ]] || die "PRECHECK_ARGS uses {patch_conf}, but the staged record names no patch_conf."
            a="${a//\{patch_conf\}/$conf}"
        fi
        a="${a//\{sr_number\}/$sr}"
        args+=("$a")
    done
    # The actual patching event (--execute) checks everything again.
    if (( ! DRY_RUN )); then
        args+=(${PRECHECK_EVENT_ARGS[@]+"${PRECHECK_EVENT_ARGS[@]}"})
    fi
    local cwd="${PRECHECK_CWD:-$(dirname "$PRECHECK_SCRIPT")}" cmd="./$(basename "$PRECHECK_SCRIPT")"
    [[ -n "$PRECHECK_CWD" ]] && cmd="$PRECHECK_SCRIPT"
    info "Running precheck ($label): cd $cwd && $cmd ${args[*]-}"
    # The pre-precheck checks are over: from here the status says Oracle's precheck runs.
    if [[ "$label" == before ]]; then set_status "running precheck: Oracle's precheck has started (output: $out_file)"; fi

    # A new precheck run: never reuse the result of an earlier one.
    local rc=0
    DETACHED_QUIET=1 DETACHED_FRESH=1 run_detached "precheck ($label)" "$cwd" "$out_file" \
        "$PRECHECK_WARN_MINUTES" "$cmd" ${args[@]+"${args[@]}"}
    rc="$DETACHED_RC"
    info "Precheck output: $out_file (exit code $rc)"
    echo "$rc" > "${out_dir}/exit_code"
    (( rc < 128 )) || die "Precheck was killed by a signal (exit code $rc), so its results can't be trusted. See $out_file"

    # Use the last summary section (colour codes removed). If the header is
    # missing, fall back to searching the whole output.
    local plain summary have_summary=0
    plain="$(sed 's/\x1b\[[0-9;]*m//g' "$out_file")"
    if grep -qF "$PRECHECK_SUMMARY_HEADER" <<<"$plain"; then
        have_summary=1
        summary="$(awk -v h="$PRECHECK_SUMMARY_HEADER" 'index($0, h) { buf = ""; next } { buf = buf $0 "\n" } END { printf "%s", buf }' <<<"$plain")"
    else
        warn "No '$PRECHECK_SUMMARY_HEADER' section found; searching the whole output."
        summary="$plain"
    fi
    extract_summary_items "$summary" "$PRECHECK_FAIL_PATTERN" "${out_dir}/failures.txt" "${out_dir}/failure_names.txt"
    extract_summary_items "$summary" "$PRECHECK_WARN_PATTERN" "${out_dir}/warnings.txt" "${out_dir}/warning_names.txt"

    # Each entry is "<tag> <name>"; a warning blocks only when PRECHECK_FAIL_ON_WARN=1.
    local tag name waiver blocking=0 waived=0 warnings=0
    while read -r tag name; do
        if [[ "$tag" == WARN ]] && (( ! PRECHECK_FAIL_ON_WARN )); then
            warn "  [WARN] $name"
            warnings=$((warnings + 1))
            continue
        fi
        for waiver in ${PRECHECK_WAIVERS[@]+"${PRECHECK_WAIVERS[@]}"}; do
            if [[ "$name" == *"$waiver"* ]]; then
                warn "  [waived $tag] $name"
                waived=$((waived + 1))
                continue 2
            fi
        done
        err "  [$tag] $name"
        blocking=$((blocking + 1))
    done < <(sed 's/^/FAIL /' "${out_dir}/failure_names.txt"; sed 's/^/WARN /' "${out_dir}/warning_names.txt")
    info "Precheck ($label): $blocking blocking, $waived waived, $warnings warning(s). Lists: $out_dir"

    if [[ "$label" == after ]]; then
        log_item_changes "${RUN_DIR}/precheck_before/failure_names.txt" "${out_dir}/failure_names.txt" failure
        log_item_changes "${RUN_DIR}/precheck_before/warning_names.txt" "${out_dir}/warning_names.txt" warning
    fi

    (( blocking == 0 )) || die "Precheck ($label) found $blocking blocking item(s) that are not waived."
    # With a summary, the summary decides: the script may exit non-zero for warnings or waived failures.
    if (( rc != 0 )); then
        (( have_summary )) || die "Precheck exited with code $rc and printed no summary. See $out_file"
        warn "Precheck exited with code $rc; nothing in its summary is blocking."
    fi
    info "Precheck ($label) passed."
}

# ---------------------------------------------------------------------------
# Operator approval of the precheck
# ---------------------------------------------------------------------------
# Fingerprint of the before-patching results, so an approval only covers what was reviewed.
# It includes the staged archive, so re-staging a different bundle after approval is caught.
precheck_fingerprint() {
    { cat "${RUN_DIR}/precheck_before/failure_names.txt" "${RUN_DIR}/precheck_before/warning_names.txt" 2>/dev/null
      echo "staged=$(staged_value sha256)"; } \
        | sha256sum | cut -d' ' -f1
}

# A field from the staged record (archive, sha256, staged_at, ...), or empty.
staged_value() { { sed -n "s/^$1=//p" "$STAGED_RECORD" 2>/dev/null || true; } | head -1; }

# Ask the operator to accept the precheck results and record who did, and when.
# --yes does not skip this; it needs a terminal.
approve_precheck() {
    (( PRECHECK_REQUIRE_APPROVAL )) || return 0
    # A detached precheck has nobody to ask: record that it is waiting instead.
    if (( BG_CHILD )); then
        FINAL_STATUS="awaiting approval: precheck finished; approve with --approve --run-id $RUN_ID"
        info "Precheck finished. Approve it with: $SCRIPT_PATH -c $CONFIG_FILE --approve --run-id $RUN_ID"
        return 0
    fi
    [[ -t 0 ]] || die "Precheck approval needs an interactive terminal."
    local dir="${RUN_DIR}/precheck_before" fails=0 warns=0 name
    [[ -f "${dir}/failure_names.txt" ]] && fails=$(wc -l < "${dir}/failure_names.txt")
    [[ -f "${dir}/warning_names.txt" ]] && warns=$(wc -l < "${dir}/warning_names.txt")

    {
        echo
        echo "================ PRECHECK REVIEW ================"
        echo "Run:          $RUN_ID   (dry run: $DRY_RUN)"
        echo "Failures:     $fails (all waived, or the precheck would have stopped)"
        [[ -s "${dir}/failure_names.txt" ]] && while IFS= read -r name; do echo "  [FAIL] $name"; done < "${dir}/failure_names.txt"
        echo "Warnings:     $warns"
        [[ -s "${dir}/warning_names.txt" ]] && while IFS= read -r name; do echo "  [WARN] $name"; done < "${dir}/warning_names.txt"
        echo "Exit code:    $(cat "${dir}/exit_code" 2>/dev/null || echo unknown)"
        echo "Full output:  ${dir}/output.txt"
        echo "Staged:       $(staged_value archive) (staged $(staged_value staged_at))"
        echo "  SHA-256     $(staged_value sha256)"
        if (( ${#BG_PHASES[@]} )); then
            echo
            echo "After approval these phases run in the BACKGROUND with NO further prompts:"
            echo "  ${BG_PHASES[*]}"
        fi
        echo "================================================="
    } >&2

    local reply
    read -r -p "Review the precheck output, then type APPROVE to continue: " reply || true    # no input counts as "no"
    [[ "$reply" == "APPROVE" ]] || die "Precheck not approved."

    local approver="${SUDO_USER:-$(logname 2>/dev/null || id -un)}"
    {
        echo "approved_by=$approver"
        echo "approved_at=$(date '+%F %T %Z')"
        echo "approved_epoch=$(date +%s)"
        echo "precheck_dry_run=$(sed -n 's/^dry_run=//p' "${RUN_DIR}/precheck_passed" 2>/dev/null)"
        echo "host=$(hostname)"
        echo "failures=$fails"
        echo "warnings=$warns"
        echo "fingerprint=$(precheck_fingerprint)"
    } > "${RUN_DIR}/precheck_approval.txt"
    info "Precheck approved by $approver."
}

# Patch steps call this: the run must have an approved, recent, unchanged precheck.
require_approval() {
    (( PRECHECK_REQUIRE_APPROVAL )) || return 0
    # Refusing here changes nothing, so it must not mark the run as failed.
    PRESERVE_STATUS=1
    local f="${RUN_DIR}/precheck_approval.txt"
    [[ -f "$f" ]] || die "Run $RUN_ID has no approved precheck. Run precheck first, or pass --run-id of an approved run."
    local by epoch fp age max
    by="$(sed -n 's/^approved_by=//p' "$f")"
    epoch="$(sed -n 's/^approved_epoch=//p' "$f")"
    if (( ! DRY_RUN )) && [[ "$(sed -n 's/^precheck_dry_run=//p' "$f")" == 1 ]]; then
        die "The precheck of run $RUN_ID was a dry run, without PRECHECK_EVENT_ARGS. For a real run, run the precheck again with --execute and approve that."
    fi
    fp="$(sed -n 's/^fingerprint=//p' "$f")"
    age=$(( $(date +%s) - epoch ))
    max=$(( PRECHECK_APPROVAL_MAX_AGE_HOURS * 3600 ))
    (( age <= max )) || die "Precheck approval is $(( age / 3600 ))h old (limit ${PRECHECK_APPROVAL_MAX_AGE_HOURS}h). Run precheck again."
    [[ "$fp" == "$(precheck_fingerprint)" ]] || die "Precheck results or the staged archive changed after approval. Run precheck again."
    info "Precheck approved by $by, $(( age / 60 )) minute(s) ago."
    PRESERVE_STATUS=0
}

# ---------------------------------------------------------------------------
# SQL on the appliance (raAutomation)
# ---------------------------------------------------------------------------
sql_ready() { [[ -n "$RA_SQL_CONNECT" && "$RA_SQL_CONNECT" != *"<password>"* ]]; }

# Run SQL as raAutomation and print the result rows, trimmed. Fails on ORA-/SP2- errors.
# The connect string is passed on stdin, so it never shows in the process list.
# Set the Oracle environment for sqlplus, for this subshell. See RA_ORACLE_HOME. With
# no database process found here, whatever environment there is stays as it is.
sql_env_set() {
    local home="$RA_ORACLE_HOME" sid="$RA_ORACLE_SID" line exe
    if [[ -z "$home" || -z "$sid" ]]; then
        line="$(ps -eo pid=,args= 2>/dev/null | awk '$2 ~ /^ora_pmon_/ { print $1, $2; exit }' || true)"
        if [[ -n "$line" ]]; then
            [[ -n "$sid" ]] || sid="${line##*ora_pmon_}"
            if [[ -z "$home" ]]; then
                exe="$(readlink "/proc/${line%% *}/exe" 2>/dev/null || true)"
                [[ "$exe" != */bin/oracle ]] || home="${exe%/bin/oracle}"
            fi
        fi
    fi
    if [[ -n "$home" ]]; then
        export ORACLE_HOME="$home" PATH="${home}/bin:${PATH}" LD_LIBRARY_PATH="${home}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
    [[ -z "$sid" ]] || export ORACLE_SID="$sid"
    return 0
}

sql_rows() {
    local out
    out="$(sql_env_set; "$SQLPLUS" -S -L /nolog <<EOF
whenever sqlerror exit failure
connect $RA_SQL_CONNECT
set heading off feedback off pagesize 0 linesize 400 trimspool on verify off
$1
exit
EOF
)" || { err "SQL failed: $1"; printf '%s\n' "$out" | sed 's/^/  /' >&2; return 1; }
    if grep -qE '^(ORA|SP2)-[0-9]+' <<<"$out"; then
        err "SQL error: $1"; printf '%s\n' "$out" | sed 's/^/  /' >&2; return 1
    fi
    sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//; /^$/d' <<<"$out"
}

# A count query must print one whole number.
sql_count() {
    local n
    n="$(sql_rows "$1")" || return 1
    [[ "$n" =~ ^[0-9]+$ ]] || { err "Expected a number from: $1 (got: $n)"; return 1; }
    echo "$n"
}

# Statements that change something are only logged in a dry run.
sql_exec() {
    if (( DRY_RUN )); then
        info "[dry-run] SQL: $1"
        return 0
    fi
    info "[exec] SQL: $1"
    # SQL*Plus only runs a PL/SQL block on a "/" line. A plain statement ends with ";":
    # it must not get one, or it would run twice.
    local stmt="$1"
    if grep -qiE '^[[:space:]]*(begin|declare)([[:space:]]|$)' <<<"$stmt" && [[ "$stmt" != */ ]]; then
        stmt+=$'\n/'
    fi
    sql_rows "$stmt" >/dev/null
}

# Which SQL settings are still empty (TODO placeholders).
missing_sql_settings() {
    local v missing=()
    for v in RA_SQL_CONNECT REPLICATION_SERVERS_SQL REPLICATION_PAUSE_SQL REPLICATION_RESUME_SQL \
             ACTIVE_BACKUPS_SQL; do
        [[ -n "${!v}" ]] || missing+=("$v")
    done
    # The example's placeholder password counts as not filled in.
    [[ "$RA_SQL_CONNECT" != *"<password>"* ]] || missing+=("RA_SQL_CONNECT(password)")
    echo "${missing[*]-}"
}

# Read-only summary for the precheck review: what quiesce will pause and wait for.
report_activity() {
    local missing
    missing="$(missing_sql_settings)"
    if [[ -n "$missing" ]]; then
        warn "Replication/backup checks not set up yet (TODO in config: $missing)."
        return 0
    fi
    local servers n line
    if [[ -n "${REPLICATION_STATUS_SQL:-}" ]]; then
        servers="$(sql_rows "$REPLICATION_STATUS_SQL")" || die "Could not read the replication configuration."
        info "Replication pairs (ra_replication_pair):"
        while IFS= read -r line; do info "    $line"; done <<<"${servers:-(no replication servers)}"
    fi
    servers="$(sql_rows "$REPLICATION_SERVERS_SQL")" || die "Could not list replication servers."
    info "Replication servers to pause (running, upstream or paired): $(tr '\n' ' ' <<<"${servers:-none}")"
    n="$(sql_count "$ACTIVE_BACKUPS_SQL")" || die "Could not count incoming backups."
    info "Incoming backups running now: $n"
    (( n == 0 )) || show_rows "Incoming backup sessions:" "${ACTIVE_BACKUPS_LIST_SQL:-}"
}

# Print the rows of an optional listing query under a heading (read only; never fails).
show_rows() {
    local heading="$1" query="$2" rows line
    [[ -n "$query" ]] || return 0
    rows="$(sql_rows "$query")" || { warn "Could not list: $heading"; return 0; }
    info "$heading"
    while IFS= read -r line; do [[ -n "$line" ]] && info "    $line"; done <<<"$rows"
    return 0
}

# Poll a count query until it reaches 0 or the timeout passes.
# $1 = label, $2 = count query, $3 = optional listing query shown if the wait gives up
wait_for_zero() {
    local label="$1" query="$2" list="${3:-}" n waited=0 limit=$(( QUIESCE_TIMEOUT_MINUTES * 60 ))
    while :; do
        n="$(sql_count "$query")" || die "Could not count $label."
        if (( n == 0 )); then
            info "No $label running."
            return 0
        fi
        if (( waited >= limit )); then
            show_rows "Still running ($label):" "$list"
            die "$n $label still running after ${QUIESCE_TIMEOUT_MINUTES} min. Stopping before patching."
        fi
        info "Waiting: $n $label running (${waited}s of ${limit}s)"
        if (( DRY_RUN )); then
            info "[dry-run] would keep waiting for $label to finish"
            return 0
        fi
        sleep "$QUIESCE_POLL_SECONDS"
        waited=$(( waited + QUIESCE_POLL_SECONDS ))
    done
}

# ---------------------------------------------------------------------------
# Phases
# ---------------------------------------------------------------------------
phase_precheck() {
    info "== precheck =="
    # A new precheck replaces the last one: its pass and approval no longer count, so
    # patch steps refuse until this one passes and is approved.
    rm -f -- "${RUN_DIR}/precheck_passed" "${RUN_DIR}/precheck_approval.txt"
    phase_undone precheck
    # Every long command runs in screen: find out now, not in the window.
    screen_ready
    run_ro "$RACLI" version || warn "racli version failed"
    run_ro "$RACLI" status appliance || die "Appliance status check failed"

    # What is being patched: staging/zdlra_stage.sh leaves this record once the patches
    # and the precheck are in place. Oracle's precheck checks the files themselves.
    if [[ -n "$STAGED_RECORD" ]]; then
        [[ -f "$STAGED_RECORD" ]] || die "No staged record at $STAGED_RECORD. Stage the patches first (staging/zdlra_stage.sh)."
        info "Staged archive: $(staged_value archive), SHA-256 $(staged_value sha256), staged $(staged_value staged_at)"
    else
        warn "STAGED_RECORD is not set; not checking what was staged."
    fi

    # The precheck rolls back the RPM ra_preinstall installs, so preinstall must run
    # again, unless the upgrade has already finished (ra_update done).
    # A pre-install result left by an earlier attempt no longer counts either.
    if ! phase_done ra_update; then
        phase_undone ra_preinstall
        collect_result "${RUN_DIR}/ra_preinstall.log"
    fi

    # What takes seconds to find comes first: the precheck can take an hour.
    local free_gb
    free_gb=$(df -BG --output=avail "$WORK_DIR" | tail -1 | tr -dc '0-9')
    info "Free space for $WORK_DIR: ${free_gb}G (need ${MIN_FREE_GB}G)"
    (( free_gb >= MIN_FREE_GB )) || die "Not enough free space."
    if sql_ready; then
        sql_count "select count(*) from dual;" >/dev/null || die "Cannot run SQL as raAutomation (RA_SQL_CONNECT); see above."
    fi

    run_external_precheck before

    # Read-only look at what quiesce will deal with, so it is part of the review.
    report_activity
    report_ra_plan
    report_cell_plan
    report_switch_plan
    report_admin_switch_plan

    # TODO: confirm the patch is valid for the current version (compare racli version with patch README).

    # Marks the precheck as passed, so a detached precheck can be approved later with --approve.
    echo "dry_run=$DRY_RUN" > "${RUN_DIR}/precheck_passed"
    approve_precheck
}

# Pauses the running upstream/paired replication (REPLICATION_SERVERS_SQL), then waits
# for incoming backups (active RMAN sessions). It does not wait for replication already
# in progress: pausing is enough (decided by the site).
phase_quiesce() {
    info "== quiesce =="
    phase_undone resume
    # After a resume, everything has to be paused again. Otherwise what's paused stays paused.
    if (( ! DRY_RUN )) && [[ -f "${RUN_DIR}/resumed_at" ]]; then
        rm -f -- "${RUN_DIR}/resumed_at" "${RUN_DIR}/replication_pause_confirmed.txt"
    fi
    local missing
    missing="$(missing_sql_settings)"
    if [[ -n "$missing" ]]; then
        if (( DRY_RUN || QUIESCE_ALLOW_UNCONFIGURED )); then
            warn "Quiesce not set up yet (TODO in config: $missing); skipping."
            return 0
        fi
        die "Quiesce is not set up (TODO in config: $missing). Fill these in, or set QUIESCE_ALLOW_UNCONFIGURED=1 to patch without it."
    fi

    # Pause each active replication server, and record it so resume undoes only these.
    local servers server paused="${RUN_DIR}/replication_paused.txt" confirmed="${RUN_DIR}/replication_pause_confirmed.txt"
    local name_re='^[A-Za-z0-9_.$#-]+$'    # in a variable: inside [[ =~ ]] bash would expand $#
    servers="$(sql_rows "$REPLICATION_SERVERS_SQL")" || die "Could not list replication servers."
    touch "$paused"
    while IFS= read -r server; do
        [[ -n "$server" ]] || continue
        [[ "$server" =~ $name_re ]] || die "Unexpected replication server name: $server"
        if grep -qxsF "$server" "$confirmed"; then
            info "Replication server $server already paused by this run."
            continue
        fi
        # Listed first: a stop just after the pause must not leave it paused and forgotten.
        # It only counts as paused once the pause has worked, so a retry reissues it.
        if (( ! DRY_RUN )) && ! grep -qxF "$server" "$paused"; then echo "$server" >> "$paused"; fi
        if ! sql_exec "${REPLICATION_PAUSE_SQL//\{server\}/$server}"; then
            # It failed, so there's nothing to resume.
            { grep -vxF "$server" "$paused" || true; } > "${paused}.tmp" && mv -f "${paused}.tmp" "$paused"
            die "Could not pause replication server $server."
        fi
        (( DRY_RUN )) || echo "$server" >> "$confirmed"
        info "Paused replication server $server"
    done <<<"$servers"

    if (( SKIP_BACKUP_WAIT || ! QUIESCE_WAIT_FOR_BACKUPS )); then
        local n
        n="$(sql_count "$ACTIVE_BACKUPS_SQL")" || n="?"
        warn "Not waiting for incoming backups (override); $n running now."
    else
        wait_for_zero "incoming backups" "$ACTIVE_BACKUPS_SQL" "${ACTIVE_BACKUPS_LIST_SQL:-}"
    fi
}

phase_resume() {
    info "== resume =="
    local paused="${RUN_DIR}/replication_paused.txt" server
    # verify counts backups and replication from this time on.
    (( DRY_RUN )) || date '+%F %T' > "${RUN_DIR}/resumed_at"
    if [[ ! -s "$paused" ]]; then
        info "This run paused no replication servers; nothing to resume."
        return 0
    fi
    [[ -n "$REPLICATION_RESUME_SQL" ]] || die "REPLICATION_RESUME_SQL is not set; resume these by hand: $(tr '\n' ' ' < "$paused")"
    # Each one comes off the list as it resumes, so another attempt only retries the rest.
    local servers=()
    mapfile -t servers < "$paused"
    for server in "${servers[@]}"; do
        [[ -n "$server" ]] || continue
        sql_exec "${REPLICATION_RESUME_SQL//\{server\}/$server}" || die "Could not resume replication server $server."
        info "Resumed replication server $server"
        if (( ! DRY_RUN )); then
            echo "$server" >> "${paused%.txt}_resumed.txt"
            { grep -vxF "$server" "$paused" || true; } > "${paused}.tmp" && mv -f "${paused}.tmp" "$paused"
        fi
    done
}

phase_snapshot() {
    info "== snapshot =="
    local snap="${RUN_DIR}/snapshot_before"
    mkdir -p "$snap"
    "$RACLI" version          > "${snap}/racli_version.txt"  2>&1 || true
    "$RACLI" status appliance > "${snap}/racli_status.txt"   2>&1 || true
    # TODO: capture CRS resource state (crsctl stat res -t), listener status, DB parameters,
    #       storage locations, protection policies, and replication config.
    info "Snapshot saved to $snap"
}

# ---------------------------------------------------------------------------
# RA software upgrade
# ---------------------------------------------------------------------------
# The ZDLRA software zip (racli run preinstall) and the gold images, from the staged
# record. The gold images are named there where staging put them; the precheck moves
# them to RA_GOLD_IMAGES_PATH.
ra_release_file() { staged_value ra_release; }
ra_gold_image_names() { staged_value ra_gold_images | tr ',' '\n' | sed 's#.*/##' | sed '/^$/d'; }

# Gold images missing from RA_GOLD_IMAGES_PATH, one per line (empty = all there).
ra_gold_images_missing() {
    local name
    while IFS= read -r name; do
        [[ -f "${RA_GOLD_IMAGES_PATH%/}/$name" ]] || echo "$name"
    done < <(ra_gold_image_names)
}

# Fill in {ra_release} and {gold_images_path}; prints one argument per line.
ra_args() {
    local a rel
    rel="$(ra_release_file)"
    for a in "$@"; do
        a="${a//\{ra_release\}/$rel}"
        printf '%s\n' "${a//\{gold_images_path\}/$RA_GOLD_IMAGES_PATH}"
    done
}

# For the precheck review: what the RA steps will use. Read only; never fatal.
report_ra_plan() {
    local rel names missing
    rel="$(ra_release_file)"
    if [[ -z "$rel" ]]; then
        warn "RA upgrade:   the staged record names no ra_release (stage again with the current staging script)"
    elif [[ -f "$rel" ]]; then
        info "RA software:  $rel"
    else
        warn "RA software:  $rel not found"
    fi
    names="$(ra_gold_image_names | paste -sd' ')"
    missing="$(ra_gold_images_missing | paste -sd' ')"
    info "Gold images:  ${names:-<none in the staged record>} (in ${RA_GOLD_IMAGES_PATH})"
    [[ -z "$missing" ]] || warn "Gold images not in ${RA_GOLD_IMAGES_PATH}: $missing (the precheck should have moved them there)"
    info "RA target:    $(conf_value TARGET_RA_VERSION || true)"
}

# A setting from the conf file staging set up (patch_conf in the staged record).
conf_value() {
    local conf
    conf="$(staged_value patch_conf)"
    [[ -f "$conf" ]] || return 1
    sed -n "s/^$1=//p" "$conf" | head -1 | tr -d '\r' | sed -E "s/^[\"']//; s/[\"']$//; s/[[:space:]]+$//"
}

# Run one racli step, never cut short (run_detached), then check its log.
# $1 = step name (log ra_<name>.log), $2 = WARN minutes, $3 = success line, rest = racli arguments
run_racli_step() {
    local name="$1" warn_min="$2" success="$3"; shift 3
    local log="${RUN_DIR}/ra_${name}.log"
    run_detached "racli $name" "$RUN_DIR" "$log" "$warn_min" "$RACLI" "$@"
    if (( DETACHED_RC != 0 )); then
        collect_result "$log"
        die "racli $name exited with code $DETACHED_RC. Log: $log"
    fi
    if ! grep -qF "$success" "$log"; then
        collect_result "$log"
        die "racli $name did not report '$success'. Log: $log"
    fi
    info "racli $name: completed ('$success')."
}

phase_ra_preinstall() {
    info "== RA pre-install =="
    local rel args=()
    rel="$(ra_release_file)"
    [[ -n "$rel" ]] || die "The staged record has no ra_release (the ZDLRA software zip). Stage again with the current staging script."
    mapfile -t args < <(ra_args "${RA_PREINSTALL_ARGS[@]}")
    if (( DRY_RUN )); then
        [[ -f "$rel" ]] || warn "ZDLRA software zip not found: $rel"
        info "[dry-run] $RACLI ${args[*]}  (success: '$RA_PREINSTALL_SUCCESS', no lines matching '$RA_PREINSTALL_FAIL_RE')"
        return 0
    fi
    pending_result "${RUN_DIR}/ra_preinstall.log" || [[ -f "$rel" ]] || die "ZDLRA software zip not found: $rel"
    # With a result left by an earlier attempt, nothing runs: keep that attempt's marker.
    local marker="${RUN_DIR}/.ra_preinstall.start"
    if ! pending_result "${RUN_DIR}/ra_preinstall.log"; then
        confirm "Run '$RACLI ${args[*]}'?"
        touch "$marker"
    fi
    run_racli_step preinstall "$RA_PREINSTALL_WARN_MINUTES" "$RA_PREINSTALL_SUCCESS" "${args[@]}"
    local log="${RUN_DIR}/ra_preinstall.log" failed
    failed="$(grep -E "$RA_PREINSTALL_FAIL_RE" "$log" | head -20 || true)"
    if [[ -n "$failed" ]]; then
        while IFS= read -r line; do err "  $line"; done <<<"$failed"
        collect_result "$log"
        die "racli preinstall reported failed checks. Log: $log"
    fi
    if [[ -n "$RA_PREINSTALL_DONE_FILE" && ! "$RA_PREINSTALL_DONE_FILE" -nt "$marker" ]]; then
        collect_result "$log"
        die "racli preinstall did not write $RA_PREINSTALL_DONE_FILE. Log: $log"
    fi
    info "Pre-install passed all checks."
}

phase_ra_alter() {
    info "== RA alter appliance (new grid and DB homes) =="
    local args=() missing
    mapfile -t args < <(ra_args "${RA_ALTER_ARGS[@]}")
    missing="$(ra_gold_images_missing | paste -sd' ')"
    if (( DRY_RUN )); then
        [[ -z "$missing" ]] || warn "Gold images not in ${RA_GOLD_IMAGES_PATH}: $missing"
        info "[dry-run] $RACLI ${args[*]}  (success: '$RA_ALTER_SUCCESS')"
        return 0
    fi
    # With a result left by an earlier attempt, nothing runs, so its files don't matter.
    if ! pending_result "${RUN_DIR}/ra_alter.log"; then
        [[ -n "$(ra_gold_image_names)" ]] || die "The staged record names no gold images (ra_gold_images). Stage again with the current staging script."
        [[ -z "$missing" ]] || die "Gold images not in ${RA_GOLD_IMAGES_PATH}: $missing. The precheck moves them there; check its output."
        confirm "Run '$RACLI ${args[*]}'?"
    fi
    run_racli_step alter "$RA_ALTER_WARN_MINUTES" "$RA_ALTER_SUCCESS" "${args[@]}"
}

phase_ra_update() {
    info "== RA update appliance =="
    local args=() target ver
    mapfile -t args < <(ra_args "${RA_UPDATE_ARGS[@]}")
    target="$(conf_value TARGET_RA_VERSION || true)"
    if (( DRY_RUN )); then
        info "[dry-run] $RACLI ${args[*]}  (success: '$RA_UPDATE_SUCCESS'; target ${target:-not set})"
        return 0
    fi
    pending_result "${RUN_DIR}/ra_update.log" || confirm "Run '$RACLI ${args[*]}'? It stops the appliance services while it patches (about 2 hours)."
    run_racli_step update "$RA_UPDATE_WARN_MINUTES" "$RA_UPDATE_SUCCESS" "${args[@]}"
    ver="$("$RACLI" version 2>&1 || true)"
    printf '%s\n' "$ver" >> "$LOG_FILE"
    if [[ -n "$target" ]]; then
        if grep -qF "$target" <<<"$ver"; then
            info "racli version shows $target."
        else
            warn "racli version does not show TARGET_RA_VERSION $target; check: $RACLI version"
        fi
    fi
}

# ---------------------------------------------------------------------------
# Storage cells
# ---------------------------------------------------------------------------
# A patch zip that staging unpacked (from the staged record) and the folder it
# unzipped to. Prints "<zip> <folder>"; fails with a message if either cannot be found.
# $1 = FILES_ setting (FILES_CELL, FILES_SWITCH), $2 = folder with the zips, $3 = tmp folder
patch_location() {
    local var="$1" files_dir="$2" tmp_dir="$3" zip top
    zip="$(sed -n "s/^unpacked=${var}:\([^:]*\):.*/\1/p" "$STAGED_RECORD" 2>/dev/null | head -1)"
    [[ -n "$zip" ]] || { echo "the staged record names no unpacked $var file"; return 1; }
    zip="${files_dir}/${zip}"
    [[ -f "$zip" ]] || { echo "patch zip not found: $zip"; return 1; }
    top="$(unzip -Z1 "$zip" 2>/dev/null | sed 's#^\./##; s#/.*##' | grep -v '^$' | sort -u)"
    [[ -n "$top" && "$(wc -l <<<"$top")" -eq 1 ]] || { echo "cannot tell the patch folder from $zip (top entries: $(tr '\n' ' ' <<<"$top"))"; return 1; }
    [[ -x "${tmp_dir}/${top}/patchmgr" ]] || { echo "no patchmgr in ${tmp_dir}/${top}"; return 1; }
    echo "$zip ${tmp_dir}/${top}"
}

cell_patch_location()   { patch_location FILES_CELL "$CELL_PATCH_FILES_DIR" "$CELL_PATCH_TMP_DIR"; }
switch_patch_location() { patch_location FILES_SWITCH "$SWITCH_PATCH_FILES_DIR" "$SWITCH_PATCH_TMP_DIR"; }

# Current image version of every cell, as "cell: version" lines.
cell_versions() { "$DCLI" -g "$CELL_GROUP_FILE" -l root 'imageinfo -ver' 2>&1; }

# For the precheck review: what the cells phase will use. Read only; never fatal.
report_cell_plan() {
    local loc target
    if loc="$(cell_patch_location)"; then
        info "Cell patch:   ${loc#* } (from $(basename "${loc%% *}"))"
    else
        warn "Cell patch:   not ready ($loc)"
    fi
    target="$(conf_value TARGET_CELL_VERSION || true)"
    info "Cell target:  ${target:-<TARGET_CELL_VERSION not set in the conf file>}"
    if command -v "$DCLI" >/dev/null 2>&1 && [[ -s "$CELL_GROUP_FILE" ]]; then
        local line
        while IFS= read -r line; do info "    now $line"; done < <(cell_versions)
    fi
}

# ---------------------------------------------------------------------------
# Commands that must never be cut short (patchmgr, and the racli upgrade steps)
# ---------------------------------------------------------------------------
# run_detached starts the command in a detached screen session of its own, as Oracle
# recommends for patchmgr: the command has a terminal (the screen window) for anything
# that needs one, and nothing that happens to this script or the operator's ssh session
# can reach it. The command ignores Ctrl-C, Ctrl-\, Ctrl-Z and hangups, and writes
# straight to its log file, so even ending the screen session doesn't stop it. The
# session's second window follows the log, and is what "screen -r" shows. This script
# only waits, shows the log as it grows, and reads the exit status from a file. Nothing here ever stops the command:
# there is no time limit (past WARN minutes a warning is logged), and if this script
# itself stops, the run's status says the command is still running and the lock
# passes to it, so nothing can start over it.
DETACHED_PID=""
DETACHED_LOG=""
DETACHED_WHAT=""
DETACHED_SCREEN=""
DETACHED_RC=""
DETACHED_POLL_SECONDS=10
DETACHED_QUIET=0                # 1 = do not show the log as it grows, or add it to the run log
DETACHED_FRESH=0                # 1 = always run the command, ignoring a result left by an earlier attempt

detached_pidfile() { echo "${RUN_DIR}/detached.pid"; }

# Is screen here? Every long command needs it: there is no other way to start one.
screen_ready() {
    command -v "$SCREEN" >/dev/null 2>&1 \
        || die "screen not found ($SCREEN): the precheck, racli and patchmgr run only in a screen session. Install screen, or set SCREEN in $CONFIG_FILE."
}

# Does a screen session with exactly this name exist? $1 = name
screen_session_exists() { "$SCREEN" -ls 2>/dev/null | grep -q "[0-9]\.${1}[[:space:]]"; }

# What a session's first window runs: ignore Ctrl-C, Ctrl-\, Ctrl-Z and hangups (the
# command inherits that), record its pid, run the command with its output going straight
# to the log, record the exit status, then close the session.
# $0 = .rc file, $1 = pid file, $2 = folder, $3 = log, rest = the command.
# shellcheck disable=SC2016
DETACHED_WRAPPER='trap "" INT QUIT TSTP HUP; echo $$ > "$1"; cd "$2" || { echo 97 > "$0"; exit 97; }; l=$3; shift 3; "$@" >> "$l" 2>&1; echo $? > "$0"; "$ZDLRA_SCREEN" -S "$STY" -X quit >/dev/null 2>&1'

# The command this run started, if it is still running: prints "pid N".
detached_running() {
    local f pid
    f="$(detached_pidfile)"
    [[ -f "$f" ]] || return 1
    pid="$(cat "$f")"
    pid_is_ours "$pid" && { echo "pid $pid"; return 0; }
    return 1
}

# Called when this script stops (exit trap, or INT/TERM/HUP) while the command runs:
# leave it alone, say so in the status, and hand it the lock.
detached_leave_running() {
    # A signal just as it started: its own record of its pid may be all there is.
    [[ -z "$DETACHED_WHAT" || -n "$DETACHED_PID" ]] || DETACHED_PID="$(cat "$(detached_pidfile)" 2>/dev/null || true)"
    [[ -n "$DETACHED_PID" ]] && kill -0 "$DETACHED_PID" 2>/dev/null || return 1
    err "Stopping the script, NOT ${DETACHED_WHAT}: it keeps running (pid $DETACHED_PID${DETACHED_SCREEN:+, screen session $DETACHED_SCREEN}). Log: $DETACHED_LOG"
    err "Do not start it again until it has finished."
    set_status "${DETACHED_WHAT} still running (pid $DETACHED_PID), log $DETACHED_LOG; do not start it again until it finishes"
    echo "$DETACHED_PID" > "$LOCK_FILE"
    LOCK_HANDED_OFF=1
    return 0
}

detached_on_signal() {
    script_signal_traps
    detached_leave_running || true
    exit 1
}

# Did an earlier attempt leave this command's result, not yet acted on? That happens when
# this script stopped while the command ran on to the end, or just after it finished.
pending_result() { [[ -s "${1}.rc" ]]; }

# Mark a command's result as acted on: next time, the command runs again. The caller does
# this only once the result is safely recorded (step_mark_done, phase_mark_done) or has
# failed, so a stop at any moment before that can't lose it.
collect_result() { [[ ! -f "${1}.rc" ]] || mv -f -- "${1}.rc" "${1}.rc.collected"; }

# run_detached WHAT DIR LOG WARN_MINUTES COMMAND [ARGS...]
# Runs COMMAND in DIR, detached as above; sets DETACHED_RC to its exit status. If an
# earlier attempt left a result (pending_result), that is used and the command is NOT
# run again. The caller collects the result (collect_result).
run_detached() {
    local what="$1" dir="$2" log="$3" warn_min="$4"; shift 4
    local rcfile="${log}.rc" pidfile running
    pidfile="$(detached_pidfile)"
    if running="$(detached_running)"; then
        DETACHED_PID=""
        die "Not starting $what: this run's last command is still running ($running)."
    fi
    if (( ! DETACHED_FRESH )) && pending_result "$log"; then
        DETACHED_RC="$(tr -dc '0-9' < "$rcfile")"
        rm -f -- "$pidfile" "${RUN_DIR}/detached.log" "${RUN_DIR}/detached.screen"
        warn "$what already finished in an earlier attempt (exit $DETACHED_RC): using that result, not running it again. Log: $log"
        (( DETACHED_QUIET )) || cat "$log" >> "$LOG_FILE"
        if (( DETACHED_RC == 97 )); then
            collect_result "$log"
            die "$what: cannot enter $dir. Log: $log"
        fi
        return 0
    fi
    screen_ready
    rm -f -- "$rcfile" "$pidfile"
    echo "$log" > "${RUN_DIR}/detached.log"
    # Keep the log of an earlier attempt: it may be the only record of what happened.
    [[ ! -s "$log" ]] || mv -f -- "$log" "${log}.$(date +%Y%m%d_%H%M%S)"
    : > "$log"
    # Named after the run and the log, with the time, so no two attempts share a name.
    local session base
    base="${log#"${RUN_DIR}/"}"; base="${base%.log}"
    session="zdlra_${RUN_ID}_$(tr -c 'A-Za-z0-9_\n-' '_' <<<"$base")_$(date +%H%M%S)"
    echo "$session" > "${RUN_DIR}/detached.screen"
    info "[exec] cd $dir && $* (screen session $session; log: $log)"

    # Set first, so a signal at any moment from here leaves the command alone and hands
    # it the lock.
    DETACHED_LOG="$log"
    DETACHED_WHAT="$what"
    DETACHED_SCREEN="$session"
    trap detached_on_signal INT TERM HUP
    if ! ZDLRA_SCREEN="$SCREEN" "$SCREEN" -dmS "$session" bash -c "$DETACHED_WRAPPER" \
            "$rcfile" "$pidfile" "$dir" "$log" "$@" < /dev/null >> "$log" 2>&1; then
        DETACHED_PID=""
        script_signal_traps
        die "$what: could not start a screen session. Log: $log"
    fi
    # However slow the start, wait for its own record of its pid while the session is
    # there. A session that hasn't appeared after 10 seconds didn't start.
    local waited=0
    while [[ ! -s "$pidfile" && ! -s "$rcfile" ]]; do
        if ! screen_session_exists "$session" && (( waited >= 10 )); then break; fi
        sleep 1; waited=$((waited + 1))
    done
    if [[ -s "$pidfile" ]]; then
        DETACHED_PID="$(cat "$pidfile")"
    elif [[ ! -s "$rcfile" ]]; then
        DETACHED_PID=""
        script_signal_traps
        die "$what did not start in screen session $session. Log: $log"
    fi
    # The window "screen -r" shows: the log, so Ctrl-C there only stops tail.
    "$SCREEN" -S "$session" -X screen -t log tail -n +1 -F "$log" >/dev/null 2>&1 \
        || ! screen_session_exists "$session" \
        || warn "Could not add the log window to screen session $session; the log is $log"
    info "$what is running in screen session $session. Watch it with: screen -r $session"
    info "  (leave with Ctrl-A then d; Ctrl-C there only stops the log view, and the command ignores it)"

    # Show the log as it grows: print the lines added since the last look, and once
    # more at the end so nothing is missed.
    local shown=0 start warned=0
    show_new_lines() {
        (( ! DETACHED_QUIET )) || return 0
        local total
        total=$(wc -l < "$log")
        (( total > shown )) && sed -n "$(( shown + 1 )),${total}p" "$log" >&2
        shown=$total
    }
    start=$(date +%s)
    while [[ ! -s "$rcfile" ]]; do
        show_new_lines
        if ! kill -0 "$DETACHED_PID" 2>/dev/null; then
            sleep 2
            [[ -s "$rcfile" ]] && break
            show_new_lines
            DETACHED_PID=""
            script_signal_traps
            die "$what ended without an exit status (was it killed?). Log: $log"
        fi
        if (( ! warned && $(date +%s) - start > warn_min * 60 )); then
            warn "$what has run for over ${warn_min} min; still waiting (not stopping it). Log: $log"
            warned=1
        fi
        sleep "$DETACHED_POLL_SECONDS"
    done
    show_new_lines
    # The session closes right after the exit status is written. Wait for that: until it
    # has, ps still shows the command line, and the next step would see it as running.
    local closing=0
    while screen_session_exists "$session" && (( closing < 30 )); do sleep 1; closing=$((closing + 1)); done
    (( closing < 30 )) || warn "Screen session $session is still open after the command finished; close it with: $SCREEN -S $session -X quit"
    script_signal_traps
    DETACHED_RC="$(tr -dc '0-9' < "$rcfile")"
    DETACHED_PID=""
    rm -f -- "$pidfile" "${RUN_DIR}/detached.log" "${RUN_DIR}/detached.screen"
    (( DETACHED_QUIET )) || cat "$log" >> "$LOG_FILE"
    if (( DETACHED_RC == 97 )); then
        collect_result "$log"
        die "$what: cannot enter $dir. Log: $log"
    fi
}

# Reads "pid args" lines (ps -eo pid=,args=); prints the first that is a patchmgr run,
# a racli upgrade step or the Oracle precheck ($1 = its file name), however it was
# started: by full path, through bash, or in run_detached's wrapper.
find_long_command() {
    awk -v pc="$1" '{
        for (i = 2; i <= NF; i++) {
            if ($i ~ /(^|\/)patchmgr$/ && $0 ~ / (-cells|--roceswitches|-dbnodes) /) { print; exit }
            if ($i ~ /(^|\/)racli$/ && ($(i+1) " " $(i+2)) ~ /^(run preinstall|alter appliance|update appliance)/) { print; exit }
            if (pc != "" && substr($i, length($i) - length(pc)) == "/" pc) { print; exit }
        }
    }'
}

# A command this run started, or any such command on this node, still running: prints
# "pid N (command)".
long_command_running() {
    local line pc=""
    detached_running && return 0
    # The file name first: a basename run in the same pipeline as ps can show up in its
    # list ("basename .../precheck") and be taken for the precheck itself.
    [[ -z "${PRECHECK_SCRIPT:-}" ]] || pc="${PRECHECK_SCRIPT##*/}"
    line="$(ps -eo pid=,args= 2>/dev/null | find_long_command "$pc" || true)"
    [[ -n "$line" ]] && { echo "pid ${line# }"; return 0; }
    return 1
}

# Phases that change the appliance need an approved precheck.
phase_needs_approval() {
    case "$1" in ra_*|quiesce|cells|switches|admin_switches) return 0 ;; esac
    return 1
}

# Phases that start a long command (postcheck reruns the precheck) must not start over one.
phase_is_guarded() {
    case "$1" in precheck|postcheck|ra_*|cells|switches|admin_switches) return 0 ;; esac
    return 1
}

# resume has started, so replication may be running again: a patch phase must not run,
# unless quiesce runs first. Called before the phase is marked as running.
refuse_if_resumed() {
    phase_needs_approval "$1" && [[ "$1" != quiesce && -f "${RUN_DIR}/resumed_at" ]] || return 0
    PRESERVE_STATUS=1
    die "Run $RUN_ID's resume has already run, so replication isn't paused. Not running $1. Start a new run, or run quiesce again first."
}

# Called before such a phase is marked as running, so a refusal leaves the
# run's status as it is.
refuse_if_running() {
    local running
    if running="$(long_command_running)"; then
        PRESERVE_STATUS=1
        die "Still running: $running. Wait for it to finish before starting $1 again."
    fi
}

# The steps that must not run twice once they have worked (cells -patch, switches
# --upgrade), one per line in <run dir>/steps_done, so --continue skips them.
step_done() { [[ -f "${RUN_DIR}/steps_done" ]] && grep -qxF "$1" "${RUN_DIR}/steps_done"; }
step_mark_done() {
    step_done "$1" || echo "$1" >> "${RUN_DIR}/steps_done"
    collect_result "${RUN_DIR}/$1.log"
}

# Run one patchmgr command from the patch folder, never cut short (run_detached).
# Success: exit 0, "SUCCESS: Completed run of command", "Exit status:0", and no
# FAILED lines. Stops the run if it fails.
# $1 = cells | switches | admin_switches (log <prefix>_<name>.log), $2 = folder, $3 = log name, rest =
# patchmgr arguments.
run_patchmgr() {
    patchmgr_attempt "$@" || die "$PATCHMGR_PROBLEM"
}

# The same, but a failure returns 1 with the reason in PATCHMGR_PROBLEM.
PATCHMGR_PROBLEM=""
patchmgr_attempt() {
    local prefix="$1" dir="$2" name="$3"; shift 3
    local log="${RUN_DIR}/${prefix}_${name}.log" rc step="-$name" warn_min="$CELL_PATCH_WARN_MINUTES"
    [[ "$prefix" == *switches ]] && warn_min="$SWITCH_PATCH_WARN_MINUTES"
    run_detached "$prefix patchmgr $step" "$dir" "$log" "$warn_min" ./patchmgr "$@"
    rc="$DETACHED_RC"
    local failed
    failed="$(grep -E 'FAILED' "$log" | head -10 || true)"
    if [[ -n "$failed" ]]; then
        while IFS= read -r line; do err "  $line"; done <<<"$failed"
        PATCHMGR_PROBLEM="patchmgr $step reported failures. Log: $log"
        collect_result "$log"
        return 1
    fi
    if (( rc != 0 )); then
        PATCHMGR_PROBLEM="patchmgr $step exited with code $rc. Log: $log"
        collect_result "$log"
        return 1
    fi
    if ! { grep -q 'SUCCESS: Completed run of command' "$log" && grep -q 'Exit status:0' "$log"; }; then
        PATCHMGR_PROBLEM="patchmgr $step did not report a completed run (no 'SUCCESS: Completed run of command' / 'Exit status:0'). Log: $log"
        collect_result "$log"
        return 1
    fi
    # The steps recorded in steps_done keep their result until step_mark_done has run.
    [[ "$name" == patch || "$name" == upgrade ]] || collect_result "$log"
    info "patchmgr $step: completed."
}

# Every cell must be on the target version. $1 = text with "cell: version" lines.
check_cell_versions() {
    local text="$1" target="$2" line cell ver bad=0 seen=" "
    while IFS= read -r line; do
        [[ "$line" =~ ^[[:space:]]*([A-Za-z0-9._-]+):[[:space:]]*([0-9][0-9.]*)[[:space:]]*$ ]] || continue
        cell="${BASH_REMATCH[1]}"; ver="${BASH_REMATCH[2]}"; seen+="$cell "
        if [[ "$ver" == "$target" ]]; then
            info "    $cell: $ver"
        else
            err "    $cell: $ver (expected $target)"; bad=$((bad + 1))
        fi
    done <<<"$text"
    [[ "$seen" != " " ]] || die "No cell versions found to check."
    # Every cell in the group must have answered, not just some of them.
    while IFS= read -r cell; do
        [[ "$seen" == *" $cell "* ]] && continue
        err "    $cell: no version reported (expected $target)"; bad=$((bad + 1))
    done < <(sed -e 's/\r$//' -e 's/[[:space:]]*$//' -e '/^[[:space:]]*$/d' "$CELL_GROUP_FILE")
    (( bad == 0 )) || die "$bad cell(s) not on $target."
}

# Is every cell in CELL_GROUP_FILE on this version now? 0 = yes, 1 = no, 2 = one can't be read.
cells_on_target() {
    local text cell ver rc=0
    text="$(cell_versions || true)"
    while IFS= read -r cell; do
        [[ -n "$cell" ]] || continue
        ver="$(sed -nE "s/^[[:space:]]*${cell//./[.]}:[[:space:]]*([0-9][0-9.]*)[[:space:]]*$/\1/p" <<<"$text" | head -1 || true)"
        [[ -n "$ver" ]] || return 2
        [[ "$ver" == "$1" ]] || rc=1
    done < <(sed -e 's/\r$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' "$CELL_GROUP_FILE")
    return "$rc"
}

# Does this text show version $1 as a whole version? 10.2 isn't in 10.25(3).
text_has_version() {
    local esc
    esc="$(sed 's/[][\.*^$()+?{}|/]/\\&/g' <<<"$1")"
    grep -Eq "(^|[^0-9A-Za-z.])${esc}([^0-9A-Za-z.]|$)" <<<"$2"
}

# Is every switch in group file $2 on version $1 now? 0 = yes, 1 = no, 2 = one can't be read.
switches_on_target() {
    local sw text rc=0
    while IFS= read -r sw; do
        [[ -n "$sw" ]] || continue
        text="$(switch_version "$sw")" || return 2
        text_has_version "$1" "$text" || rc=1
    done < "$2"
    return "$rc"
}

# Before patching: 0 = already on target, so don't; 1 = go ahead. If a version can't be read
# and an earlier attempt left a log, stop: it may have worked, and it mustn't run twice.
# $1 = on-target result, $2 = the step's log, $3 = what
must_patch() {
    case "$1" in
        0) return 1 ;;
        2) if [[ -f "$2" ]]; then
               die "$3: a version can't be read, and an earlier attempt ran (log: $2). Not running it again until they can all be read."
           fi ;;
    esac
    return 0
}

# The prereq check before the patch. Only if it fails: the recovery steps, then the
# check again. A second failure stops the run for review.
cell_prereq() {
    local dir="$1" step name="${CELL_PREREQ_STEP#-}"
    # These always run for real. A result left over from an earlier attempt says nothing
    # about now, and using one would run the sequence out of order.
    if DETACHED_FRESH=1 patchmgr_attempt cells "$dir" "$name" -cells "$CELL_GROUP_FILE" "$CELL_PREREQ_STEP"; then
        return 0
    fi
    warn "$PATCHMGR_PROBLEM"
    warn "The prereq check failed: running ${CELL_RECOVERY_STEPS[*]}, then checking again."
    for step in "${CELL_RECOVERY_STEPS[@]}"; do
        DETACHED_FRESH=1 run_patchmgr cells "$dir" "${step#-}" -cells "$CELL_GROUP_FILE" "$step"
    done
    DETACHED_FRESH=1 patchmgr_attempt cells "$dir" "${name}2" -cells "$CELL_GROUP_FILE" "$CELL_PREREQ_STEP" \
        || die "The prereq check failed again after ${CELL_RECOVERY_STEPS[*]}: stopping for review. $PATCHMGR_PROBLEM"
    info "The prereq check passed after ${CELL_RECOVERY_STEPS[*]}."
}

phase_cells() {
    info "== cells =="
    local loc dir target
    loc="$(cell_patch_location)" || die "Cell patch: $loc"
    dir="${loc#* }"
    [[ -s "$CELL_GROUP_FILE" ]] || die "$CELL_GROUP_FILE is missing or empty."
    target="$(conf_value TARGET_CELL_VERSION || true)"
    [[ -n "$target" ]] || die "TARGET_CELL_VERSION is not set in $(staged_value patch_conf)."
    info "Cell patch folder: $dir; cells: $(paste -sd' ' "$CELL_GROUP_FILE"); target: $target"

    if (( DRY_RUN )); then
        info "[dry-run] cd $dir && ./patchmgr -cells $CELL_GROUP_FILE $CELL_PREREQ_STEP"
        info "[dry-run]   only if that fails: ${CELL_RECOVERY_STEPS[*]}, then $CELL_PREREQ_STEP again (a second failure stops)"
        info "[dry-run] cd $dir && ./patchmgr -cells $CELL_GROUP_FILE -patch ${CELL_PATCH_EXTRA_ARGS[*]-}"
        info "[dry-run] $DCLI -g $CELL_GROUP_FILE -l root 'imageinfo -ver'  (each cell must be $target)"
        return 0
    fi

    # A -patch that already worked, or that finished after this script stopped, must not
    # be repeated, and neither must the checks before it.
    local patch_log="${RUN_DIR}/cells_patch.log" on
    if step_done cells_patch; then
        info "patchmgr -patch already succeeded in this run; only checking the versions."
    elif ! pending_result "$patch_log" && { on=0; cells_on_target "$target" || on=$?; ! must_patch "$on" "$patch_log" "patchmgr -patch"; }; then
        # Never patch twice: a -patch that looked failed may still have worked.
        info "Every cell is already on $target: not running patchmgr -patch."
        step_mark_done cells_patch
    else
        if ! pending_result "$patch_log"; then
            cell_prereq "$dir"
            confirm "Patch the storage cells now (patchmgr -patch; the cells reboot)?"
        fi
        run_patchmgr cells "$dir" patch -cells "$CELL_GROUP_FILE" -patch ${CELL_PATCH_EXTRA_ARGS[@]+"${CELL_PATCH_EXTRA_ARGS[@]}"}
        step_mark_done cells_patch
    fi

    # What patchmgr printed is only for the log: imageinfo decides.
    info "Image version reported by patchmgr:"
    sed -n '/Current image version on cell(s) is:/,/For details/p' "${RUN_DIR}/cells_patch.log" | sed -E 's/^.*:INFO *: *//' \
        | grep -E '^[[:space:]]*[A-Za-z0-9._-]+:[[:space:]]*[0-9]' | sed 's/^/    /' >&2 \
        || warn "    none found in cells_patch.log; imageinfo decides."
    info "Image version from imageinfo:"
    check_cell_versions "$(cell_versions)" "$target"
    info "All cells are on $target."
}

# ---------------------------------------------------------------------------
# RoCE switches
# ---------------------------------------------------------------------------
# SWITCH_TYPE from the conf file staging set up: roce, or IB on older racks.
switch_type() { conf_value SWITCH_TYPE | tr '[:upper:]' '[:lower:]'; }

# For the precheck review: what the switches phase will use. Read only; never fatal.
report_switch_plan() {
    local type loc
    type="$(switch_type || true)"
    if [[ "$type" == ib ]]; then
        warn "Switches:     SWITCH_TYPE is IB: only RoCE switches are patched here; the switches phase will skip them"
        return 0
    elif [[ "$type" != roce ]]; then
        warn "Switches:     SWITCH_TYPE is '${type:-not set}', not roce or ib: the switches phase will stop"
        return 0
    fi
    if loc="$(switch_patch_location)"; then
        info "Switch patch: ${loc#* } (from $(basename "${loc%% *}"))"
    else
        warn "Switch patch: not ready ($loc)"
    fi
    if [[ -s "$SWITCH_GROUP_FILE" ]]; then
        info "Switches:     $(paste -sd' ' "$SWITCH_GROUP_FILE") (from $SWITCH_GROUP_FILE)"
        info "Switch target: $(conf_value TARGET_SWITCH_VERSION || true)"
        local sw out
        while IFS= read -r sw; do
            [[ -n "$sw" ]] || continue
            if out="$(switch_version "$sw")"; then
                info "    now $sw: $(switch_version_line "$out")"
            else
                warn "    now $sw: could not read its version"
            fi
        done < "$SWITCH_GROUP_FILE"
    else
        warn "Switches:     $SWITCH_GROUP_FILE is missing or empty"
    fi
}

# Run SWITCH_VERSION_CMD for one switch; prints its output.
switch_version() {
    local a cmd=()
    for a in "${SWITCH_VERSION_CMD[@]}"; do cmd+=("${a//\{switch\}/$1}"); done
    "${cmd[@]}" 2>&1 < /dev/null
}

# The line worth showing from a version output: the NXOS/version line, else the first.
switch_version_line() {
    local line
    line="$(grep -iE 'nxos|version' <<<"$1" | head -1 || true)"
    [[ -n "$line" ]] || line="$(head -1 <<<"$1")"
    sed -E 's/^[[:space:]]+//' <<<"$line"
}

# Every switch in the group file ($2, default SWITCH_GROUP_FILE) must report the version $1.
check_switch_versions() {
    local target="$1" group="${2:-$SWITCH_GROUP_FILE}" sw out bad=0 unread=0
    while IFS= read -r sw; do
        [[ -n "$sw" ]] || continue
        if ! out="$(switch_version "$sw")"; then
            warn "    $sw: could not read its version: $(head -1 <<<"$out")"
            unread=$((unread + 1))
        elif text_has_version "$target" "$out"; then
            info "    $sw: $target"
        else
            err "    $sw: $(switch_version_line "$out") (expected $target)"
            bad=$((bad + 1))
        fi
    done < "$group"
    (( bad == 0 )) || die "$bad switch(es) not on $target."
    (( unread == 0 )) || warn "$unread switch(es) could not be checked; check them by hand (patchmgr reported success)."
}

phase_switches() {
    info "== switches (RoCE) =="
    local type loc dir
    type="$(switch_type || true)"
    if [[ "$type" == ib ]]; then
        warn "SWITCH_TYPE is IB: only RoCE switches are patched by this script. Switches NOT patched."
        PHASE_SKIPPED=1
        return 0
    fi
    [[ "$type" == roce ]] || die "SWITCH_TYPE is '${type:-not set}' in $(staged_value patch_conf), not roce or ib: cannot tell what to do with the switches."
    loc="$(switch_patch_location)" || die "Switch patch: $loc"
    dir="${loc#* }"
    [[ -s "$SWITCH_GROUP_FILE" ]] || die "$SWITCH_GROUP_FILE is missing or empty."
    local target
    target="$(conf_value TARGET_SWITCH_VERSION || true)"
    [[ -n "$target" ]] || die "TARGET_SWITCH_VERSION is not set in $(staged_value patch_conf)."
    info "Switch patch folder: $dir; switches: $(paste -sd' ' "$SWITCH_GROUP_FILE"); target: $target"
    local on
    if (( DRY_RUN )); then
        info "[dry-run] cd $dir && ./patchmgr --roceswitches $SWITCH_GROUP_FILE ${SWITCH_PRECHECK_ARGS[*]}"
        info "[dry-run] cd $dir && ./patchmgr --roceswitches $SWITCH_GROUP_FILE ${SWITCH_UPGRADE_ARGS[*]}"
        info "[dry-run] ${SWITCH_VERSION_CMD[*]}  (on each switch; must show $target)"
        return 0
    fi
    # An --upgrade that already worked, or that finished after this script stopped, must
    # not be repeated, and neither must the check before it.
    if step_done switches_upgrade; then
        info "patchmgr --upgrade already succeeded in this run; only checking the versions."
    elif ! pending_result "${RUN_DIR}/switches_upgrade.log" && { on=0; switches_on_target "$target" "$SWITCH_GROUP_FILE" || on=$?; ! must_patch "$on" "${RUN_DIR}/switches_upgrade.log" "patchmgr --upgrade"; }; then
        info "Every switch is already on $target: not running patchmgr --upgrade."
        step_mark_done switches_upgrade
    else
        if ! pending_result "${RUN_DIR}/switches_upgrade.log"; then
            DETACHED_FRESH=1 run_patchmgr switches "$dir" precheck --roceswitches "$SWITCH_GROUP_FILE" "${SWITCH_PRECHECK_ARGS[@]}"
            confirm "Upgrade the RoCE switches now (patchmgr --upgrade)?"
        fi
        run_patchmgr switches "$dir" upgrade --roceswitches "$SWITCH_GROUP_FILE" "${SWITCH_UPGRADE_ARGS[@]}"
        step_mark_done switches_upgrade
    fi
    info "Switch versions:"
    check_switch_versions "$target"
    info "RoCE switches are on $target."
}

# ---------------------------------------------------------------------------
# Admin switches. TODO(site): a copy of the RoCE phase, until the real commands are in
# ---------------------------------------------------------------------------
# The admin switch command arguments, with {group} filled in; one per line.
admin_switch_args() {
    local a
    for a in "$@"; do printf '%s\n' "${a//\{group\}/$ADMIN_SWITCH_GROUP_FILE}"; done
}

# For the precheck review. Read only; never fatal.
report_admin_switch_plan() {
    if (( ! ADMIN_SWITCH_ENABLED )); then
        warn "Admin switch: ADMIN_SWITCH_ENABLED=0: this run will NOT patch it; the commands are still placeholders"
    elif [[ -s "$ADMIN_SWITCH_GROUP_FILE" ]]; then
        info "Admin switch: $(paste -sd' ' "$ADMIN_SWITCH_GROUP_FILE") (from $ADMIN_SWITCH_GROUP_FILE), target $(conf_value TARGET_ADMIN_SWITCH_VERSION || true)"
    else
        warn "Admin switch: $ADMIN_SWITCH_GROUP_FILE is missing or empty"
    fi
}

phase_admin_switches() {
    info "== admin switches =="
    local type loc dir target precheck_args=() upgrade_args=()
    mapfile -t precheck_args < <(admin_switch_args "${ADMIN_SWITCH_PRECHECK_ARGS[@]}")
    mapfile -t upgrade_args < <(admin_switch_args "${ADMIN_SWITCH_UPGRADE_ARGS[@]}")
    if (( DRY_RUN && ! ADMIN_SWITCH_ENABLED )); then
        warn "ADMIN_SWITCH_ENABLED=0: a real run skips this phase. The commands, still placeholders:"
        info "[dry-run] ./patchmgr ${precheck_args[*]}"
        info "[dry-run] ./patchmgr ${upgrade_args[*]}"
        return 0
    fi
    if (( ! ADMIN_SWITCH_ENABLED )); then
        warn "ADMIN_SWITCH_ENABLED=0: the admin switch commands are still placeholders. Admin switches NOT patched."
        PHASE_SKIPPED=1
        return 0
    fi
    type="$(switch_type || true)"
    if [[ "$type" == ib ]]; then
        warn "SWITCH_TYPE is IB: the admin switch on these racks needs manual changes. Admin switches NOT patched."
        PHASE_SKIPPED=1
        return 0
    fi
    [[ "$type" == roce ]] || die "SWITCH_TYPE is '${type:-not set}' in $(staged_value patch_conf), not roce or ib: cannot tell what to do with the admin switches."
    loc="$(switch_patch_location)" || die "Switch patch: $loc"
    dir="${loc#* }"
    [[ -s "$ADMIN_SWITCH_GROUP_FILE" ]] || die "$ADMIN_SWITCH_GROUP_FILE is missing or empty."
    target="$(conf_value TARGET_ADMIN_SWITCH_VERSION || true)"
    [[ -n "$target" ]] || die "TARGET_ADMIN_SWITCH_VERSION is not set in $(staged_value patch_conf)."
    info "Switch patch folder: $dir; admin switches: $(paste -sd' ' "$ADMIN_SWITCH_GROUP_FILE"); target: $target"
    local on
    if (( DRY_RUN )); then
        info "[dry-run] cd $dir && ./patchmgr ${precheck_args[*]}"
        info "[dry-run] cd $dir && ./patchmgr ${upgrade_args[*]}"
        info "[dry-run] ${SWITCH_VERSION_CMD[*]}  (on each admin switch; must show $target)"
        return 0
    fi
    # An upgrade that already worked, or that finished after this script stopped, must not
    # be repeated, and neither must the check before it.
    if step_done admin_switches_upgrade; then
        info "The admin switch upgrade already succeeded in this run; only checking the versions."
    elif ! pending_result "${RUN_DIR}/admin_switches_upgrade.log" && { on=0; switches_on_target "$target" "$ADMIN_SWITCH_GROUP_FILE" || on=$?; ! must_patch "$on" "${RUN_DIR}/admin_switches_upgrade.log" "The admin switch upgrade"; }; then
        info "Every admin switch is already on $target: not running the upgrade."
        step_mark_done admin_switches_upgrade
    else
        if ! pending_result "${RUN_DIR}/admin_switches_upgrade.log"; then
            DETACHED_FRESH=1 run_patchmgr admin_switches "$dir" precheck "${precheck_args[@]}"
            confirm "Upgrade the admin switches now?"
        fi
        run_patchmgr admin_switches "$dir" upgrade "${upgrade_args[@]}"
        step_mark_done admin_switches_upgrade
    fi
    info "Admin switch versions:"
    check_switch_versions "$target" "$ADMIN_SWITCH_GROUP_FILE"
    info "Admin switches are on $target."
}

phase_postcheck() {
    info "== postcheck =="
    local snap="${RUN_DIR}/snapshot_after"
    mkdir -p "$snap"
    "$RACLI" version          > "${snap}/racli_version.txt" 2>&1 || true
    "$RACLI" status appliance > "${snap}/racli_status.txt"  2>&1 || true
    if [[ -d "${RUN_DIR}/snapshot_before" ]]; then
        diff -ru "${RUN_DIR}/snapshot_before" "$snap" > "${RUN_DIR}/snapshot.diff" || true
        info "Before/after diff: ${RUN_DIR}/snapshot.diff"
    fi
    if (( POSTCHECK_RERUN_PRECHECK )); then
        run_external_precheck after
    fi
    version_summary
}

# ---------------------------------------------------------------------------
# Version table (postcheck)
# ---------------------------------------------------------------------------
VERSION_ROWS=()
VERSION_BAD=0
VERSION_SOFT=0
VERSION_UNREAD=0

# One row of the table. $1 component, $2 name, $3 version now (empty = could not be
# read), $4 target, $5 1 = on target, $6 "soft" = a mismatch is a warning only.
version_row() {
    local result
    if [[ -z "$3" ]]; then
        result="UNREAD"; VERSION_UNREAD=$((VERSION_UNREAD + 1))
    elif [[ -z "$4" ]]; then
        result="NO TARGET"; VERSION_UNREAD=$((VERSION_UNREAD + 1))
    elif (( $5 )); then
        result="OK"
    elif [[ "${6:-}" == soft ]]; then
        result="CHECK"; VERSION_SOFT=$((VERSION_SOFT + 1))
    else
        result="MISMATCH"; VERSION_BAD=$((VERSION_BAD + 1))
    fi
    VERSION_ROWS+=("$(printf '%-9s %-20s %-34s %-24s %s' "$1" "$2" "${3:-?}" "${4:-<not set>}" "$result")")
}

# Rows from "name: version" lines (dcli ... imageinfo -ver), one per expected name.
# $1 component, $2 target, $3 dcli output, $4 "soft" or empty (see version_row), rest = names
image_rows() {
    local comp="$1" target="$2" text="$3" mode="$4" name ver; shift 4
    for name in "$@"; do
        ver="$(sed -nE "s/^[[:space:]]*${name//./[.]}:[[:space:]]*([0-9][0-9.]*)[[:space:]]*$/\1/p" <<<"$text" | head -1 || true)"
        version_row "$comp" "$name" "$ver" "$target" "$([[ -n "$ver" && "$ver" == "$target" ]] && echo 1 || echo 0)" "$mode"
    done
}

# Every component's version against its target, shown and saved to versions.txt.
# A component this run patched and that is on another version fails: cells, switches and
# admin switches once their phase is done, compute nodes with --expect-compute. Anything
# else is marked CHECK, as is the RA line, like after ra_update. Dry run: a warning.
version_summary() {
    info "Versions after patching:"
    VERSION_ROWS=(); VERSION_BAD=0; VERSION_SOFT=0; VERSION_UNREAD=0
    local target text line names=() sw mode

    target="$(conf_value TARGET_RA_VERSION || true)"
    text="$("$RACLI" version 2>&1 || true)"
    line="$(grep -F -- "${target:-@@none@@}" <<<"$text" | head -1 || true)"
    [[ -n "$line" ]] || line="$(grep -iE 'version' <<<"$text" | head -1 || true)"
    line="$(sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//' <<<"$line")"
    version_row RA "$(hostname -s 2>/dev/null || hostname)" "$line" "$target" "$([[ -n "$target" ]] && grep -qF -- "$target" <<<"$text" && echo 1 || echo 0)" soft

    target="$(conf_value TARGET_COMPUTE_VERSION || true)"
    IFS=',' read -r -a names <<<"$(staged_value component_COMPUTE_NODE | tr -d ' ')"
    if (( ${#names[@]} )); then
        text="$("$DCLI" -l root -c "$(IFS=,; echo "${names[*]}")" 'imageinfo -ver' 2>&1 || true)"
        mode=soft
        [[ ! -f "${RUN_DIR}/expect_compute" ]] || mode=""
        image_rows compute "$target" "$text" "$mode" "${names[@]}"
    else
        version_row compute "-" "" "$target" 0
    fi

    # Only what this run patched has to be on target; anything else is marked CHECK.
    target="$(conf_value TARGET_CELL_VERSION || true)"
    mode=soft
    ! phase_done cells || mode=""
    mapfile -t names < <(sed '/^[[:space:]]*$/d' "$CELL_GROUP_FILE" 2>/dev/null)
    if (( ${#names[@]} )); then
        text="$(cell_versions || true)"
        image_rows cell "$target" "$text" "$mode" "${names[@]}"
    else
        version_row cell "-" "" "$target" 0
    fi

    target="$(conf_value TARGET_SWITCH_VERSION || true)"
    local type
    type="$(switch_type || true)"
    if [[ "$type" == ib ]]; then
        VERSION_ROWS+=("$(printf '%-9s %-20s %-34s %-24s %s' switch "-" "(InfiniBand: not patched here)" "${target:-<not set>}" "SKIPPED")")
    elif [[ "$type" == roce && -s "$SWITCH_GROUP_FILE" ]]; then
        mode=soft
        ! phase_done switches || mode=""
        while IFS= read -r sw; do
            [[ -n "$sw" ]] || continue
            if text="$(switch_version "$sw")"; then
                version_row switch "$sw" "$(switch_version_line "$text")" "$target" "$([[ -n "$target" ]] && text_has_version "$target" "$text" && echo 1 || echo 0)" "$mode"
            else
                version_row switch "$sw" "" "$target" 0
            fi
        done < "$SWITCH_GROUP_FILE"
    else
        version_row switch "-" "" "$target" 0
    fi

    if (( ADMIN_SWITCH_ENABLED )) && [[ "$type" != ib ]]; then
        target="$(conf_value TARGET_ADMIN_SWITCH_VERSION || true)"
        if [[ -s "$ADMIN_SWITCH_GROUP_FILE" ]]; then
            mode=soft
            ! phase_done admin_switches || mode=""
            while IFS= read -r sw; do
                [[ -n "$sw" ]] || continue
                if text="$(switch_version "$sw")"; then
                    version_row adminsw "$sw" "$(switch_version_line "$text")" "$target" "$([[ -n "$target" ]] && text_has_version "$target" "$text" && echo 1 || echo 0)" "$mode"
                else
                    version_row adminsw "$sw" "" "$target" 0
                fi
            done < "$ADMIN_SWITCH_GROUP_FILE"
        else
            version_row adminsw "-" "" "$target" 0
        fi
    fi

    {
        printf '%-9s %-20s %-34s %-24s %s\n' COMPONENT NAME "VERSION NOW" TARGET RESULT
        printf '%s\n' "${VERSION_ROWS[@]}"
    } > "${RUN_DIR}/versions.txt"
    while IFS= read -r line; do info "  $line"; done < "${RUN_DIR}/versions.txt"

    (( VERSION_UNREAD == 0 )) || warn "$VERSION_UNREAD version(s) could not be read or have no target; check them by hand."
    (( VERSION_SOFT == 0 )) || warn "$VERSION_SOFT component(s) marked CHECK are off target or unconfirmed: racli version not showing TARGET_RA_VERSION, or components this run didn't patch."
    if (( VERSION_BAD )); then
        if (( DRY_RUN )); then
            warn "[dry-run] $VERSION_BAD component(s) not on target yet (nothing was patched)."
        else
            die "$VERSION_BAD component(s) not on their target version (see the table above, saved to ${RUN_DIR}/versions.txt)."
        fi
    else
        info "Version table saved to ${RUN_DIR}/versions.txt"
    fi
}

# ---------------------------------------------------------------------------
# verify: backups and replication arrive again after patching
# ---------------------------------------------------------------------------
# Did this run pause any replication (resumed or not)?
run_paused_replication() {
    grep -qs . "${RUN_DIR}"/replication_paused*.txt
}

# One line of the verify results.
verify_note() { echo "  $*" >> "${RUN_DIR}/verify.txt"; }

phase_verify() {
    info "== verify (backups and replication after patching) =="
    local out="${RUN_DIR}/verify.txt" since since_sql checks=() line
    since="$(cat "${RUN_DIR}/resumed_at" 2>/dev/null || date '+%F %T')"
    since_sql="to_date('${since}', 'YYYY-MM-DD HH24:MI:SS')"
    echo "Since $since (up to ${VERIFY_TIMEOUT_MINUTES} min):" > "$out"

    if ! sql_ready; then
        warn "RA_SQL_CONNECT is not set up; backups and replication not checked."
        verify_note "not checked: RA_SQL_CONNECT is not set up"
    else
        if [[ -n "$VERIFY_BACKUPS_SQL" ]]; then
            checks+=(backups)
        else
            warn "VERIFY_BACKUPS_SQL is not set (TODO in config); backups not checked."
            verify_note "backups: not checked (VERIFY_BACKUPS_SQL not set)"
        fi
        if ! run_paused_replication; then
            info "This run paused no replication; replication not checked."
            verify_note "replication: not checked (this run paused none)"
        elif [[ -n "$VERIFY_REPLICATION_SQL" ]]; then
            checks+=(replication)
        else
            warn "VERIFY_REPLICATION_SQL is not set (TODO in config); replication not checked."
            verify_note "replication: not checked (VERIFY_REPLICATION_SQL not set)"
        fi
    fi

    local pending=(${checks[@]+"${checks[@]}"}) left c q n waited=0 limit=$(( VERIFY_TIMEOUT_MINUTES * 60 ))
    while (( ${#pending[@]} )); do
        left=()
        for c in "${pending[@]}"; do
            if [[ "$c" == backups ]]; then q="$VERIFY_BACKUPS_SQL"; else q="$VERIFY_REPLICATION_SQL"; fi
            if n="$(sql_count "${q//\{since\}/$since_sql}")"; then
                if (( n > 0 )); then
                    info "$c: $n since $since - OK"
                    verify_note "$c: OK ($n since $since, after $(( waited / 60 )) min)"
                    continue
                fi
            else
                warn "Could not count $c; trying again."
            fi
            left+=("$c")
        done
        pending=(${left[@]+"${left[@]}"})
        (( ${#pending[@]} )) || break
        if (( DRY_RUN )); then
            info "[dry-run] would wait up to ${VERIFY_TIMEOUT_MINUTES} min for: ${pending[*]}"
            for c in "${pending[@]}"; do verify_note "$c: none yet (dry run, no wait)"; done
            break
        fi
        if (( waited >= limit )); then
            for c in "${pending[@]}"; do
                warn "No $c since $since after ${VERIFY_TIMEOUT_MINUTES} min. Check them by hand."
                verify_note "$c: WARNING - none since $since within ${VERIFY_TIMEOUT_MINUTES} min"
            done
            break
        fi
        info "Waiting for ${pending[*]} since $since ($(( waited / 60 )) of ${VERIFY_TIMEOUT_MINUTES} min)"
        set_status "running verify: waiting for ${pending[*]} ($(( waited / 60 )) of ${VERIFY_TIMEOUT_MINUTES} min)"
        sleep "$VERIFY_POLL_SECONDS"
        waited=$(( waited + VERIFY_POLL_SECONDS ))
    done

    local report="${RUN_DIR}/report.txt"
    if [[ -f "$report" ]]; then
        { echo; echo "Backups and replication after patching:"; cat "$out"; } >> "$report"
    fi
    while IFS= read -r line; do info "$line"; done < "$out"
}

phase_report() {
    info "== report =="
    local report="${RUN_DIR}/report.txt" approval="${RUN_DIR}/precheck_approval.txt"
    {
        echo "ZDLRA patch run $RUN_ID"
        echo "Host:      $(hostname)"
        echo "Done:      $(paste -sd' ' "${RUN_DIR}/phases_done" 2>/dev/null || true)"
        local skipped
        skipped="$(phases_still_skipped "$RUN_DIR")"
        [[ -z "$skipped" ]] || echo "SKIPPED:   $skipped (nothing was done in these)"
        echo "Staged:    $(staged_value archive) (SHA-256 $(staged_value sha256))"
        echo "Dry run:   $DRY_RUN"
        echo "Phases:    ${PHASES[*]}"
        if [[ -f "$approval" ]]; then
            echo "Approved:  $(sed -n 's/^approved_by=//p' "$approval") at $(sed -n 's/^approved_at=//p' "$approval")"
        fi
        local paused
        paused="$(cat "${RUN_DIR}"/replication_paused*.txt 2>/dev/null | sort -u | paste -sd' ' || true)"
        echo "Paused:    ${paused:-no replication servers}"
        echo "Log:       $LOG_FILE"
        if [[ -f "${RUN_DIR}/versions.txt" ]]; then
            echo
            echo "Versions after patching:"
            sed 's/^/  /' "${RUN_DIR}/versions.txt"
        fi
    } > "$report"
    # TODO: optional email/webhook notification (useful when the run is in the background).
    info "Report written to $report"
}

# ---------------------------------------------------------------------------
# Start the remaining phases as a detached process that survives logout. It continues
# this run (same folder and approval), takes over the lock, and never prompts.
start_background() {
    local args=(-c "$CONFIG_FILE" --run-id "$RUN_ID" --bg-child)
    (( DRY_RUN )) || args+=(--execute)
    (( SKIP_BACKUP_WAIT )) && args+=(--skip-backup-wait)
    args+=("${BG_PHASES[@]}")

    # Before it starts: afterwards, this could overwrite a short run's final status.
    # A detached precheck has not started yet: say so, rather than "running".
    if [[ "${BG_PHASES[0]}" == precheck ]]; then
        set_status "pre-precheck: starting in the background; Oracle's precheck has not started yet"
    else
        set_status "running in background: ${BG_PHASES[*]}"
    fi
    local launcher=(nohup)
    command -v setsid >/dev/null 2>&1 && launcher=(setsid nohup)
    ZDLRA_LOCK_FROM=$$ "${launcher[@]}" "$SCRIPT_PATH" "${args[@]}" \
        > "${RUN_DIR}/background.out" 2>&1 < /dev/null &
    local pid=$!
    echo "$pid" > "${RUN_DIR}/background.pid"
    echo "$pid" > "$LOCK_FILE"
    echo "$pid" > "${RUN_DIR}/owner.pid"
    LOCK_HANDED_OFF=1
    info "Remaining phases started in the background as pid $pid: ${BG_PHASES[*]}"
    info "Follow it with:  tail -f $LOG_FILE  (a long step has a log of its own: --status names it)"
    info "Check it with:   $SCRIPT_PATH -c $CONFIG_FILE --status --run-id $RUN_ID"
}

main() {
    parse_args "$@"
    load_config
    if (( APPROVAL_CHECK_MODE )); then
        [[ -n "$RUN_ID" ]] || die "--check-approval needs --run-id ID"
        RUN_DIR="${WORK_DIR}/${RUN_ID}"
        require_approval
        exit 0
    fi
    if (( STATUS_MODE )); then
        show_status
        exit 0
    fi
    init_run
    acquire_lock

    # --approve: review the saved results of a detached precheck.
    # A declined or impossible approval leaves the run's status as it was, so it can be retried.
    if (( APPROVE_MODE )); then
        CURRENT_PHASE="approve"
        PRESERVE_STATUS=1
        [[ -f "${RUN_DIR}/precheck_passed" ]] || die "Run $RUN_ID has no passed precheck to approve."
        if [[ -f "${RUN_DIR}/precheck_approval.txt" ]]; then
            info "Run $RUN_ID is already approved by $(sed -n 's/^approved_by=//p' "${RUN_DIR}/precheck_approval.txt")."
            return 0
        fi
        approve_precheck
        FINAL_STATUS="precheck approved"
        return 0
    fi

    # --continue: leave out the phases this run already finished.
    if (( CONTINUE )); then
        local keep=() q
        for q in "${PHASES[@]}"; do
            if phase_done "$q"; then info "Already done in run $RUN_ID: $q"; else keep+=("$q"); fi
        done
        PHASES=(${keep[@]+"${keep[@]}"})
        if (( ! ${#PHASES[@]} )); then
            info "Every listed phase is already done in run $RUN_ID."
            return 0
        fi
        info "Continuing run $RUN_ID with: ${PHASES[*]}"
    fi

    # With --background, phases up to and including precheck run here, the rest detached.
    # With --detach, the precheck itself runs detached.
    local fg_phases=("${PHASES[@]}") p
    if (( DETACH && ! BG_CHILD )); then
        fg_phases=()
        BG_PHASES=("${PHASES[@]}")
    elif (( BACKGROUND && ! BG_CHILD )); then
        fg_phases=()
        BG_PHASES=()
        local split=0
        [[ " ${PHASES[*]} " == *" precheck "* ]] || split=1
        for p in "${PHASES[@]}"; do
            if (( split )); then BG_PHASES+=("$p"); else fg_phases+=("$p"); fi
            [[ "$p" == precheck ]] && split=1
        done
        # Without precheck in this run, check the existing approval now, not after detaching.
        if (( ! ${#fg_phases[@]} )); then
            for p in "${BG_PHASES[@]}"; do
                if phase_needs_approval "$p" && ! phase_still_skips "$p"; then require_approval; break; fi
            done
        fi
    fi

    for p in ${fg_phases[@]+"${fg_phases[@]}"}; do
        # Check approval before marking a changing step as running, so a refusal leaves
        # the run's status as it was.
        # A phase that would only say it's skipped changes nothing, so it needs none of this.
        if ! phase_still_skips "$p"; then
            phase_needs_approval "$p" && require_approval
            refuse_if_resumed "$p"
            phase_is_guarded "$p" && refuse_if_running "$p"
        fi
        CURRENT_PHASE="$p"
        if [[ "$p" == precheck ]]; then
            # Quick checks first (appliance, staging, space, SQL); run_external_precheck
            # sets "running precheck" when Oracle's precheck itself starts.
            set_status "pre-precheck: checking the appliance, staged patches, free space and SQL; Oracle's precheck has not started yet"
        else
            set_status "running $p"
        fi
        PHASE_SKIPPED=0
        "phase_${p}"
        if (( PHASE_SKIPPED )); then
            phase_mark_skipped "$p"
        else
            phase_mark_done "$p"
            # Recorded as done, so its result has been used. (Other steps collect theirs.)
            [[ "$p" != ra_* ]] || collect_result "${RUN_DIR}/${p}.log"
        fi
    done

    if (( ${#BG_PHASES[@]} )); then
        # Refuse here, while there is someone to tell, not after detaching.
        for p in "${BG_PHASES[@]}"; do
            phase_still_skips "$p" || refuse_if_resumed "$p"
        done
        for p in "${BG_PHASES[@]}"; do
            if phase_is_guarded "$p"; then
                refuse_if_running "$p"
                break
            fi
        done
        start_background
        return 0
    fi
    CURRENT_PHASE="done"
    info "Done. Run directory: $RUN_DIR"
}

main "$@"
