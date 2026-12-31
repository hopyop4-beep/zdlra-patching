#!/usr/bin/env bash
#
# zdlra_patch_run.sh - patch a ZDLRA from the jump server (OMS)
#
# Runs zdlra_patch.sh on the appliance's compute node over ssh, and handles the OEM
# blackout around it:
#
#   1. preflight   ssh to the node, patch script present, emcli logged in, blackout settings
#   2. precheck    starts on the node, detached: it keeps running if this terminal or
#                  the jump server connection drops; status is checked every POLL_SECONDS
#   3. approve     when the precheck finishes, you review it here and type APPROVE
#   4. blackout    created after approval, before anything changes
#   5. OEM jobs    your OEM_JOBS_SUSPEND_CMD suspends the OEM backup jobs
#   6. patch       the phases before "compute" start on the node in the background,
#                  and are watched until they finish
#   7. compute     the compute nodes are upgraded from here (see below)
#   8. patch       the phases after "compute" run on the node, and are watched
#   9. finish      when the run completes: OEM jobs resumed, then the blackout ended.
#                  When it fails, both are left as they are while you investigate.
#  10. verify      ("verify" in the phase list) the node waits for new backups, and
#                  replication if it paused it, to arrive (a warning if none do in
#                  time); then the run's report is shown here, with the version table
#
# Compute nodes ("compute" in the phase list): patchmgr runs on one compute node and
# upgrades another, which reboots. First the first node upgrades each of the others,
# one at a time; then the second node upgrades the first. Each patchmgr runs in a
# screen session on its node (log and exit-status file there), so nothing can cut it
# short; this script only starts it over ssh and polls it, through the reboots. For
# each pass, a db_nodes file listing only the node being patched is written for this
# run. "screen -r" on that node shows the log, as Oracle recommends for patchmgr.
# Each pass: patchmgr -precheck (-nomodify_at_prereq), then -upgrade, then
# imageinfo on the patched node must show TARGET_COMPUTE_VERSION.
#
# Ctrl-C while watching stops watching only; the work on the node continues.
#
# Usage:
#   ./zdlra_patch_run.sh -z ZDLRA [-x] [-p "phase phase ..."]
#   ./zdlra_patch_run.sh -z ZDLRA --resume RUN_ID [-x]   continue from step 2/3 for a precheck run
#   ./zdlra_patch_run.sh -z ZDLRA --watch RUN_ID [-x]    pick up watching a run from step 6
#   ./zdlra_patch_run.sh -z ZDLRA --continue RUN_ID [-x] after a failure is fixed: carry on
#
# Options:
#   -z, --zdlra NAME        appliance (required)
#   -x, --execute           real run: patch for real and create/end the blackout
#                           (default is dry run on the node and no blackout)
#   -p, --phases LIST       phases after precheck (default: all of them); "compute"
#                           marks where the compute nodes are upgraded from here,
#                           and must come before postcheck, resume and report
#   -r, --resume RUN_ID     pick up a run whose precheck is running, finished or approved
#   -w, --watch RUN_ID      watch a run whose patch phases are already going
#       --continue RUN_ID   like --watch, for a run that failed: once the problem is
#                           fixed, the node phases start again with --continue, so the
#                           finished ones are skipped and the failed one runs again
#                           (racli update carries on where it stopped). The blackout and
#                           the suspended OEM jobs from the first attempt are kept. A
#                           failed compute pass is picked up the same way as --watch.
#       --keep-blackout     do not end the blackout or resume OEM jobs when the run completes
#       --accept-warnings   with --watch: accept the warnings a compute patchmgr stopped on
#                           (COMPUTE_PAUSE_ON_WARNINGS=1), once they are reviewed
#       --skip-backup-wait  quiesce on the node does not wait for incoming backups to finish
#   -c, --config FILE       config file (default: zdlra_jump.conf next to this script)
#   -h, --help              show this help

set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_FILE="${SCRIPT_DIR}/zdlra_jump.conf"
INVENTORY="${SCRIPT_DIR}/../staging/appliances.conf"
ZDLRA=""
DRY_RUN=1
PHASES="quiesce snapshot ra_preinstall ra_alter ra_update cells compute switches admin_switches postcheck resume report verify"
SKIP_BACKUP_WAIT=0
RESUME_RUN_ID=""
WATCH_RUN_ID=""
CONTINUE_RUN_ID=""
KEEP_BLACKOUT=0
PHASES_GIVEN=0
ACCEPT_WARNINGS=0
JOBS_RESUME_PROBLEM=""

SSH_USER="root"
REMOTE_SCRIPT="/root/zdlra-patching/zdlra_patch.sh"
REMOTE_CONFIG="/root/zdlra-patching/zdlra_patch.conf"
POLL_SECONDS=60
declare -A PATCH_NODE=()
declare -A BLACKOUT_TARGETS=()   # not used here; lets the shared config load
OEM_JOBS_SUSPEND_CMD=()
OEM_JOBS_RESUME_CMD=()
OEM_JOBS_DIR=""                  # folder the OEM job commands run in (empty = current folder)
declare -A OEM_JOBS_DB=()        # per appliance: the name the OEM jobs script uses ({jobs_db})
# Output lines that mean the OEM jobs command failed, even if it exits 0: the error
# and usage text sr_jobs_new.ksh prints for a wrong zdlra db value. Empty = exit status only.
OEM_JOBS_FAIL_RE='zdlra db values must be|ksh -z <zdlra db>'
# The script sr_jobs_new.ksh writes, which is then run here ({action} = suspend or
# resume, {jobs_db} as above). Empty = only run the command itself.
OEM_JOBS_GENERATED='{jobs_db}_{action}_job_*.ksh'
SSH_OPTS=(-n -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30)   # -n: never read this terminal
# Command that prints the root password for a node (e.g. the CyberArk script), {node}
# and {zdlra} filled in. Empty = ssh with keys, as before. See ssh_master.
SSH_PASSWORD_CMD=""
SSH_MUX_DIR=""        # set by ssh_password_setup: where the open connections' sockets are
SSH_MUX_OPTS=()       # ssh options that go through those open connections
RUN_LOCK=""

# Compute nodes (the "compute" phase, run from here). Paths are on the compute nodes.
NODE_STAGED_RECORD="/radump/patches/ZDLRA_STAGED.txt"
COMPUTE_TMP_DIR="/radump/patches/tmp"          # where staging unzipped the db_server_patch
COMPUTE_FILES_DIR="/radump/patches/patches"    # the computepatch (iso repo) is here
COMPUTE_WORK_DIR="/radump/zdlra_compute"       # per run: db_nodes files, logs, exit status
NODE_DCLI="dcli"
NODE_SCREEN="screen"           # on the compute nodes: every patchmgr runs in a screen session
COMPUTE_WARN_MINUTES=240        # past this, a warning only; patchmgr is never stopped
COMPUTE_POLL_SECONDS=60
COMPUTE_VERSION_WAIT_MINUTES=60 # a patched node not answering after this long stops the run (patchmgr has ended)
# After each pass this must succeed on the node that rebooted, before anything else takes a
# node down or starts: its database is back up, not just ssh. Past NODE_READY_MINUTES the
# run stops. It's also checked on the patch node, before the next phases start there.
NODE_READY_CMD="ps -eo args= | grep -q '[o]ra_pmon_'"
NODE_READY_MINUTES=30
# "SUCCESS WITH WARNING(S)" from patchmgr: 0 = carry on (the warnings are listed),
# 1 = stop for review before going on. Decided for now: carry on, because the
# prechecks have already been reviewed. To revisit.
COMPUTE_PAUSE_ON_WARNINGS=0
STATE_DIR="${HOME}/zdlra_jump_state"
LOG_DIR="${HOME}/zdlra_jump_logs"

NODE=""
RUN_ID=""
# Where this script is, for Ctrl-C and die: setup (nothing started on the node yet),
# precheck_start, precheck, jobs, patch, compute or verify.
WATCHING="setup"
BLACKOUT_ACTIVE=0
JOBS_SUSPENDED=0

log()  { local lvl="$1"; shift; printf '%s [%-5s] %s\n' "$(date '+%F %T')" "$lvl" "$*" >&2; }
info() { log INFO "$@"; }
warn() { log WARN "$@"; }
err()  { log ERROR "$@"; }
die()  {
    err "$@"
    # During compute, say how to pick up again and what is still on.
    if [[ "${WATCHING:-}" == compute ]]; then
        err "Fix the problem, then pick up again: $0 -z $ZDLRA --watch $RUN_ID$(xflag)"
        err "(a failed patchmgr step is started again; finished passes are skipped)"
        print_undo
    fi
    exit 1
}

usage() { awk 'NR > 2 && /^#/ { sub(/^# ?/, ""); print; next } NR > 2 { exit }' "$0"; }

parse_args() {
    local extra
    while (( $# )); do
        case "$1" in
            -z|--zdlra)      ZDLRA="$2"; shift 2 ;;
            -x|--execute)    DRY_RUN=0; shift ;;
            -p|--phases)
                PHASES="$2"; PHASES_GIVEN=1; shift 2
                # Loose words right after the value are most likely phases, typed without quotes.
                extra=""
                while (( $# )) && [[ "$1" != -* ]]; do extra+=" $1"; shift; done
                [[ -z "$extra" ]] || die "Forgot the quotes around the phases? Use: -p \"$PHASES$extra\""
                ;;
            -r|--resume)     RESUME_RUN_ID="$2"; shift 2 ;;
            -w|--watch)      WATCH_RUN_ID="$2"; shift 2 ;;
            --continue)      CONTINUE_RUN_ID="$2"; shift 2 ;;
            --keep-blackout) KEEP_BLACKOUT=1; shift ;;
            --accept-warnings) ACCEPT_WARNINGS=1; shift ;;
            --skip-backup-wait) SKIP_BACKUP_WAIT=1; shift ;;
            -c|--config)     CONFIG_FILE="$2"; shift 2 ;;
            -h|--help)       usage; exit 0 ;;
            *)               die "Unknown argument: $1 (see --help)" ;;
        esac
    done
    [[ -n "$ZDLRA" ]] || { usage; exit 1; }
    [[ "$ZDLRA" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die "Bad appliance name: $ZDLRA"
    [[ "$PHASES" =~ ^[a-z0-9_\ ]+$ ]] || die "Bad phase list: $PHASES"
    [[ " $PHASES " != *" precheck "* ]] || die "Leave precheck out of --phases; it always runs first."
    [[ "$(grep -o '\bcompute\b' <<<"$PHASES" | wc -l)" -le 1 ]] || die "compute can appear only once in --phases."
    [[ " $PHASES " != *" verify "* || "$(xargs <<<"$PHASES")" == *verify ]] || die "verify must be the last phase in --phases."
    local id
    for id in "$RESUME_RUN_ID" "$WATCH_RUN_ID" "$CONTINUE_RUN_ID"; do
        [[ -z "$id" || "$id" =~ ^[0-9_]+$ ]] || die "Bad run id: $id"
    done
    (( (${#RESUME_RUN_ID} > 0) + (${#WATCH_RUN_ID} > 0) + (${#CONTINUE_RUN_ID} > 0) <= 1 )) \
        || die "Use only one of --resume, --watch and --continue."
}

load_config() {
    [[ -f "$CONFIG_FILE" ]] || die "Config file not found: $CONFIG_FILE (copy zdlra_jump.conf.example)"
    # shellcheck source=/dev/null
    source "$CONFIG_FILE"
}

# Node that runs the patch: PATCH_NODE in the config, else the first node in the
# staging inventory. The appliance name is never used as a host: it is not a node.
pick_node() {
    NODE="${PATCH_NODE[$ZDLRA]:-}"
    if [[ -z "$NODE" && -f "$INVENTORY" ]]; then
        NODE="$(awk -v z="$ZDLRA" '$1 == z { print $2; exit }' "$INVENTORY")"
    fi
    [[ -n "$NODE" ]] || die "No node for $ZDLRA: set PATCH_NODE[$ZDLRA] in $CONFIG_FILE or add $ZDLRA to $INVENTORY."
    [[ "$NODE" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die "Bad node name: $NODE"
}

on_node() { on "$NODE" "$@"; }

remote_cmd() {
    local cmd="$REMOTE_SCRIPT -c $REMOTE_CONFIG $*"
    (( DRY_RUN )) || cmd+=" --execute"
    echo "$cmd"
}

blackout() { "${SCRIPT_DIR}/oem_blackout.sh" "$1" -z "$ZDLRA" -c "$CONFIG_FILE" $( (( DRY_RUN )) || echo -x ); }

# Field from the patch script's --status output, e.g. "Status" or "Run".
status_field() { awk -v k="$1:" '$1 == k && !done { $1 = ""; sub(/^ +/, ""); print; done = 1 }'; }   # reads all input: an early exit breaks the pipe

run_status() { on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --status --run-id $RUN_ID" 2>/dev/null | status_field Status; }

xflag() { (( DRY_RUN )) || echo " -x"; }

# The name the OEM jobs script uses for this appliance ({jobs_db}): OEM_JOBS_DB, or
# the appliance name itself when it is not listed.
jobs_db() { echo "${OEM_JOBS_DB[$ZDLRA]:-$ZDLRA}"; }

# Fill in {zdlra} and {jobs_db} in a command; prints one argument per line.
jobs_cmd_fill() {
    local a db; db="$(jobs_db)"
    for a in "$@"; do a="${a//\{zdlra\}/$ZDLRA}"; printf '%s\n' "${a//\{jobs_db\}/$db}"; done
}

# Run one of the OEM job commands from the config, in OEM_JOBS_DIR, with {zdlra} and
# {jobs_db} filled in. $1 = label for messages, rest = the command and its arguments.
run_jobs_cmd() {
    local label="$1"; shift
    if (( $# == 0 )); then
        warn "No OEM job command set for '$label' in $CONFIG_FILE; skipping."
        return 0
    fi
    local cmd=()
    mapfile -t cmd < <(jobs_cmd_fill "$@")
    if (( DRY_RUN )); then
        info "[dry-run] $label OEM jobs: ${OEM_JOBS_DIR:+cd $OEM_JOBS_DIR && }${cmd[*]}"
        [[ -z "$OEM_JOBS_GENERATED" ]] \
            || info "[dry-run] then run the script it writes ($(jobs_cmd_fill "${OEM_JOBS_GENERATED//\{action\}/$label}")) and check its log"
        return 0
    fi
    # A window takes hours and the session can expire. Without one, every emcli command
    # in the generated script would fail.
    if ! "${SCRIPT_DIR}/oem_blackout.sh" login -z "$ZDLRA" -c "$CONFIG_FILE"; then
        err "$label OEM jobs: no emcli session."
        return 1
    fi
    info "[exec] $label OEM jobs: ${OEM_JOBS_DIR:+cd $OEM_JOBS_DIR && }${cmd[*]}"
    # The output is shown as it comes and also checked: a nonzero exit or a line
    # matching OEM_JOBS_FAIL_RE (the script's error and usage text) counts as failed.
    local out rc marker=""
    out="$(mktemp)"
    # Files newer than the marker were made by this call. It goes in the folder they appear
    # in, so both timestamps come from the same clock even on a shared mount. The pause is
    # for a filesystem that only keeps whole seconds: "newer" must not depend on the second.
    if [[ -n "$OEM_JOBS_GENERATED" ]]; then
        marker="$(mktemp "${OEM_JOBS_DIR:-.}/.zdlra_marker.XXXXXX")" || {
            err "$label OEM jobs: cannot write in ${OEM_JOBS_DIR:-the current folder}."
            rm -f "$out"
            return 1
        }
        sleep 1
    fi
    ( if [[ -n "$OEM_JOBS_DIR" ]]; then cd "$OEM_JOBS_DIR" || exit 1; fi; "${cmd[@]}" ) 2>&1 | tee "$out"
    rc=${PIPESTATUS[0]}
    if (( rc == 0 )) && [[ -n "$OEM_JOBS_FAIL_RE" ]] && grep -qE "$OEM_JOBS_FAIL_RE" "$out"; then
        err "$label OEM jobs: the output shows an error (matches OEM_JOBS_FAIL_RE), although the exit status was 0."
        rc=1
    fi
    rm -f "$out"
    if (( rc == 0 )) && [[ -n "$OEM_JOBS_GENERATED" ]]; then
        run_generated_jobs_script "$label" "$marker" || rc=1
    fi
    [[ -z "$marker" ]] || rm -f "$marker"
    return "$rc"
}

# sr_jobs_new.ksh only writes a script (<jobs_db>_<suspend|resume>_job_<stamp>.ksh) with
# one emcli command per job; this runs it. Exactly one such file must be newer than the
# marker, so an older one is never run. Its output goes to <same name>.log (as when run
# by hand) and to the screen; then each job is checked for its success line (see below).
# $1 = suspend | resume, $2 = marker file made before sr_jobs_new.ksh ran
run_generated_jobs_script() {
    local label="$1" marker="$2" dir="${OEM_JOBS_DIR:-.}" pattern found=() f log rc n
    pattern="$(jobs_cmd_fill "$OEM_JOBS_GENERATED")"
    pattern="${pattern//\{action\}/$label}"
    mapfile -t found < <(find "$dir" -maxdepth 1 -type f -name "$pattern" -newer "$marker" 2>/dev/null)
    if (( ${#found[@]} != 1 )); then
        err "$label OEM jobs: expected one new $pattern in $dir; found ${#found[@]}${found[*]:+: ${found[*]##*/}}"
        return 1
    fi
    f="${found[0]##*/}"; log="${f%.ksh}.log"
    info "[exec] $label OEM jobs: cd $dir && ./$f > $log 2>&1 ($(grep -c 'emcli' "$dir/$f") emcli lines; about 30 min is normal)"
    ( cd "$dir" || exit 1; if [[ -x "$f" ]]; then "./$f"; else ksh "./$f"; fi ) 2>&1 | tee "$dir/$log"
    rc=${PIPESTATUS[0]}
    # The script runs every emcli command even if some fail, so its exit status says
    # little. Instead, every job it names (-name="...") must have a line
    # Job "<name>" <suspended|resumed> successfully in the log. If none has, this fails.
    # If only some have not, they are listed as warnings and the run carries on; jobs
    # that are still running are caught by the wait for incoming backups before patching.
    local jobs=() missing=() j total
    mapfile -t jobs < <(sed -n 's/.*-name="\([^"]*\)".*/\1/p' "$dir/$f")
    total=${#jobs[@]}
    for j in ${jobs[@]+"${jobs[@]}"}; do
        grep -F "Job \"$j\" " "$dir/$log" | grep -q 'successfully' \
            || missing+=("$j")
    done
    if (( ${#missing[@]} )); then
        warn "$label OEM jobs: ${#missing[@]} of $total job(s) not reported 'successfully' in $dir/$log (carrying on):"
        printf '  %s\n' "${missing[@]:0:20}" >&2
        (( ${#missing[@]} <= 20 )) || warn "  ... and $(( ${#missing[@]} - 20 )) more (see the log)"
    fi
    (( rc == 0 )) || warn "$label OEM jobs: $f exited with status $rc (see $dir/$log)."
    if (( total == 0 )); then
        err "$label OEM jobs: $f names no jobs (no -name=\"...\" lines)."
        return 1
    fi
    if (( ${#missing[@]} == total )); then
        err "$label OEM jobs: none of the $total job(s) reported 'successfully' (see $dir/$log)."
        return 1
    fi
    [[ "$label" != resume ]] || (( ${#missing[@]} == 0 )) \
        || JOBS_RESUME_PROBLEM="${#missing[@]} of $total job(s) not resumed; see $dir/$log"
    info "$label OEM jobs: $f finished, $(( total - ${#missing[@]} )) of $total job(s) ${label%e}ed successfully; log $dir/$log"
}

# How to resume the OEM jobs by hand. sr_jobs_new.ksh only writes the script that does it.
jobs_resume_text() {
    local c=(); mapfile -t c < <(jobs_cmd_fill ${OEM_JOBS_RESUME_CMD[@]+"${OEM_JOBS_RESUME_CMD[@]}"})
    local text="${OEM_JOBS_DIR:+cd $OEM_JOBS_DIR && }${c[*]-}"
    if [[ -n "$OEM_JOBS_GENERATED" ]]; then
        local pattern
        pattern="$(jobs_cmd_fill "$OEM_JOBS_GENERATED")"
        text+=" && ksh ./<the newest ${pattern//\{action\}/resume}, which that writes>"
    fi
    echo "$text"
}

# What to undo by hand after a failure or interruption, once the work has started.
print_undo() {
    [[ "$WATCHING" == jobs ]] || (( ! JOBS_SUSPENDED && ! BLACKOUT_ACTIVE )) \
        || err "Only to abandon this run (then start a new one: a pickup will refuse):"
    # The node records which replication servers this run paused; its resume phase undoes only those.
    [[ "$WATCHING" == patch || "$WATCHING" == compute ]] && err "Resume replication (if quiesce paused it): ssh ${SSH_USER}@${NODE} $(remote_cmd --run-id "$RUN_ID" resume)"
    (( JOBS_SUSPENDED )) && err "Resume OEM jobs: $(jobs_resume_text)"
    (( BLACKOUT_ACTIVE )) && err "End blackout:    ${SCRIPT_DIR}/oem_blackout.sh stop -z $ZDLRA -x"
    return 0
}

# The node phases before and after "compute" in PHASES ("verify" runs on its own,
# after the OEM jobs are resumed).
no_verify()     { awk '{ for (i = 1; i <= NF; i++) if ($i != "verify") printf "%s ", $i }' | xargs; }
phases_before() { sed -E 's/(^| )compute( |$).*//' <<<"$PHASES" | no_verify; }
phases_after()  { [[ " $PHASES " == *" compute "* ]] && sed -E 's/.*(^| )compute( |$)//' <<<"$PHASES" | no_verify || true; }
has_compute()   { [[ " $PHASES " == *" compute "* ]]; }
has_verify()    { [[ " $PHASES " == *" verify "* ]]; }

# Where this run is, on the jump server, so --resume, --watch and --continue can pick
# it up: stage=precheck|before|compute|after|verify|done, started=0 from just before the
# stage's node phases are started until that has worked, and during compute the pass
# being worked on. The way the run was started (phases, keep_blackout, skip_backup_wait,
# dry_run) is saved once and kept when the stage changes.
state_file() { echo "${STATE_DIR}/${ZDLRA}_${RUN_ID}.state"; }
state_get()  { { sed -n "s/^$1=//p" "$(state_file)" 2>/dev/null || true; } | head -1; }
state_set()  {
    mkdir -p "$STATE_DIR"
    local f k v keep=()
    f="$(state_file)"
    for k in phases keep_blackout skip_backup_wait dry_run compute_nodes resume_problem jobs_resumed blackout_ended blackout_name; do
        [[ " $* " == *" $k="* ]] && continue
        v="$(state_get "$k")"
        [[ -n "$v" ]] && keep+=("$k=$v")
    done
    printf '%s\n' "$@" ${keep[@]+"${keep[@]}"} > "$f.tmp" && mv "$f.tmp" "$f"
}

# Set one key in the state file, leaving the others as they are.
state_put() {
    local f
    f="$(state_file)"
    mkdir -p "$STATE_DIR"
    { grep -v "^${1%%=*}=" "$f" 2>/dev/null || true; echo "$1"; } > "$f.tmp" && mv "$f.tmp" "$f"
}

# Only one zdlra_patch_run.sh at a time for a run: two would both resume the jobs.
take_run_lock() {
    local f="${STATE_DIR}/${ZDLRA}_${RUN_ID}.lock" pid
    mkdir -p "$STATE_DIR"
    pid="$(cat "$f" 2>/dev/null || true)"
    if [[ -n "$pid" && "$pid" != "$$" ]] && kill -0 "$pid" 2>/dev/null; then
        die "Another zdlra_patch_run.sh (pid $pid) is already handling run $RUN_ID. If you can't reach it, stop it first."
    fi
    echo $$ > "$f"
    RUN_LOCK="$f"     # removed by on_exit
}

on_exit() {
    [[ -z "$RUN_LOCK" ]] || rm -f "$RUN_LOCK"
    ssh_close_all
}

# Save how this run was started, for picking it up later.
save_run_settings() {
    state_set stage=precheck "phases=$PHASES" "keep_blackout=$KEEP_BLACKOUT" "skip_backup_wait=$SKIP_BACKUP_WAIT" "dry_run=$DRY_RUN" "compute_nodes=$(IFS=,; echo "${C_NODES[*]-}")"
}

# Picking up a run: use how it was started, not this command's defaults, so phases the
# operator left out stay left out. --keep-blackout and --skip-backup-wait can be added.
load_run_settings() {
    local saved dry
    saved="$(state_get phases)"
    if [[ -z "$saved" ]]; then
        (( PHASES_GIVEN )) || die "No saved phase list for run $RUN_ID in $(state_file). Pass the phases this run should carry on with: -p \"...\""
    else
        if (( PHASES_GIVEN )) && [[ "$PHASES" != "$saved" ]]; then
            warn "Ignoring -p: run $RUN_ID was started with its own phase list."
        fi
        PHASES="$saved"
    fi
    info "Phases of run $RUN_ID: $PHASES"
    # Either way round: saved here and added now both stay for later pickups.
    [[ "$(state_get keep_blackout)" != 1 ]] || KEEP_BLACKOUT=1
    [[ "$(state_get skip_backup_wait)" != 1 ]] || SKIP_BACKUP_WAIT=1
    (( ! KEEP_BLACKOUT )) || state_put keep_blackout=1
    (( ! SKIP_BACKUP_WAIT )) || state_put skip_backup_wait=1
    JOBS_RESUME_PROBLEM="$(state_get resume_problem)"
    dry="$(state_get dry_run)"
    if [[ -n "$dry" && "$dry" != "$DRY_RUN" ]]; then
        if (( dry )); then
            die "Run $RUN_ID was started as a dry run; this command has -x. Start a new run to patch for real."
        fi
        die "Run $RUN_ID is a real run: add -x. Without it, nothing would be resumed, and the run would be marked done."
    fi
}

run_log_dir() { local d="${LOG_DIR}/${ZDLRA}_${RUN_ID}"; mkdir -p "$d"; echo "$d"; }

# ssh to a named compute node (not just the patch node).
on() { local n="$1"; shift; ssh_master "$n" || return 255; ssh "${SSH_OPTS[@]}" "${SSH_USER}@${n}" "$@"; }
# The same, but feeding a script on stdin (so without -n, which would discard it).
on_script() { local n="$1"; shift; ssh_master "$n" || return 255; ssh "${SSH_OPTS[@]/#-n/-T}" "${SSH_USER}@${n}" "$@"; }

# --- ssh with a password from SSH_PASSWORD_CMD -----------------------------------
# With SSH_PASSWORD_CMD empty, nothing here does anything: ssh uses keys, as before.
# Otherwise the password never appears on a command line, in a file or in a log:
#  - ssh_master opens one connection per node and keeps it open (ControlMaster). When
#    ssh asks for the password, it runs ssh_askpass.sh (SSH_ASKPASS), which runs
#    SSH_PASSWORD_CMD and gives ssh the first line it prints. Nothing stores it.
#  - Every other ssh to that node goes through the open connection, so it needs no
#    password, and SSH_PASSWORD_CMD runs once per node, and again only after a reboot
#    has closed the connection.
#  - The connections are closed when this script ends (on_exit), or by themselves
#    after 10 minutes unused if it is killed.
ssh_password_setup() {
    [[ -n "$SSH_PASSWORD_CMD" ]] || return 0
    [[ -x "${SCRIPT_DIR}/ssh_askpass.sh" ]] || die "SSH_PASSWORD_CMD is set, but ${SCRIPT_DIR}/ssh_askpass.sh is missing or not executable (chmod +x it)."
    command -v setsid >/dev/null 2>&1 || die "SSH_PASSWORD_CMD is set, but setsid is not installed here."
    # Only this user can reach the sockets (mktemp -d makes the folder mode 700).
    SSH_MUX_DIR="$(mktemp -d "${TMPDIR:-/tmp}/zdlra_ssh.XXXXXX")"
    SSH_MUX_OPTS=(-o ControlMaster=no -o "ControlPath=${SSH_MUX_DIR}/%C" -o BatchMode=yes)
    SSH_OPTS+=("${SSH_MUX_OPTS[@]}")
}

# Make sure a connection to node $1 is open (does nothing without SSH_PASSWORD_CMD).
# Returns non-zero if it can't be opened; ssh_error says why.
ssh_master() {
    [[ -n "$SSH_MUX_DIR" ]] || return 0
    local n="$1" cmd
    [[ "$n" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || { echo "bad node name: $n" > "${SSH_MUX_DIR}/last.err"; return 1; }
    ssh "${SSH_MUX_OPTS[@]}" -O check "${SSH_USER}@${n}" 2>/dev/null && return 0
    cmd="${SSH_PASSWORD_CMD//\{node\}/$n}"; cmd="${cmd//\{zdlra\}/$ZDLRA}"
    # setsid: without a terminal, older ssh versions also use SSH_ASKPASS
    # (SSH_ASKPASS_REQUIRE=force does the same from OpenSSH 8.4 on). From a script,
    # setsid runs ssh in its own place, so its exit status is ssh's.
    # The connection runs "true", then stays open in the background (ControlPersist).
    # Its messages go to a file, never to a pipe this script reads.
    SSH_ASKPASS="${SCRIPT_DIR}/ssh_askpass.sh" SSH_ASKPASS_REQUIRE=force DISPLAY="${DISPLAY:-:0}" \
    ZDLRA_SSH_PASSWORD_CMD="$cmd" setsid ssh \
        -o ControlMaster=yes -o "ControlPath=${SSH_MUX_DIR}/%C" -o ControlPersist=10m \
        -o BatchMode=no -o NumberOfPasswordPrompts=1 -o ForwardX11=no \
        -o ConnectTimeout=15 -o ServerAliveInterval=30 \
        "${SSH_USER}@${n}" true </dev/null >/dev/null 2>"${SSH_MUX_DIR}/last.err"
}

# Why the last connection could not be opened (empty without SSH_PASSWORD_CMD).
ssh_error() {
    [[ -n "$SSH_MUX_DIR" && -s "${SSH_MUX_DIR}/last.err" ]] || return 0
    grep -v '^Warning: Permanently added' "${SSH_MUX_DIR}/last.err" | tail -3 | tr '\n' ' '
}

# Close the open connections.
ssh_close_all() {
    [[ -n "$SSH_MUX_DIR" && -d "$SSH_MUX_DIR" ]] || return 0
    local s
    for s in "$SSH_MUX_DIR"/*; do
        [[ -S "$s" ]] && ssh -o "ControlPath=$s" -O exit "${SSH_USER}@node" >/dev/null 2>&1
    done
    rm -rf "$SSH_MUX_DIR"
    return 0
}

# ---------------------------------------------------------------------------
# Compute nodes
# ---------------------------------------------------------------------------
# What the compute passes need, read on the first node from the staged record and
# the conf file staging set up. Sets C_NODES (in order), C_TARGET, C_ISO, C_DIR.
C_NODES=(); C_TARGET=""; C_ISO=""; C_DIR=""
compute_gather() {
    local out="" host hosts=("$NODE") saved=()
    # During a pass, the first node may be rebooting: any node has its own copy.
    IFS=',' read -r -a saved <<<"$( [[ -z "$RUN_ID" ]] || state_get compute_nodes )"
    for host in ${saved[@]+"${saved[@]}"}; do [[ "$host" == "$NODE" ]] || hosts+=("$host"); done
    for host in "${hosts[@]}"; do
        if out="$(compute_read_details "$host" 2>&1)"; then break; fi
        warn "Could not read the compute patch details on $host; trying the next node."
    done
    [[ "$out" == *"NODES="* ]] || die "Could not read the compute patch details on ${hosts[*]}: $out"
    compute_parse_details "$out"
    [[ -z "$RUN_ID" ]] || state_put "compute_nodes=$(IFS=,; echo "${C_NODES[*]}")"
}

# Prints the compute details from one node's staged record. $1 = node
compute_read_details() {
    on_script "$1" "bash -s -- '$NODE_STAGED_RECORD' '$COMPUTE_FILES_DIR' '$COMPUTE_TMP_DIR'" <<'REMOTE'
rec=$1 files=$2 tmp=$3
val() { sed -n "s/^$1=//p" "$2" 2>/dev/null | head -1 | tr -d '\r' | sed -E "s/^[\"']//; s/[\"']$//; s/[[:space:]]+$//"; }
[ -f "$rec" ] || { echo "ERROR no staged record at $rec"; exit 1; }
conf=$(val patch_conf "$rec"); [ -f "$conf" ] || { echo "ERROR conf file not found: $conf"; exit 1; }
echo "NODES=$(val component_COMPUTE_NODE "$rec")"
echo "TARGET=$(val TARGET_COMPUTE_VERSION "$conf")"
yum=$(val FILES_YUM "$conf")
iso=$(echo "$yum" | cut -d, -f1 | xargs); dbs=$(echo "$yum" | cut -d, -f2 | xargs)
echo "ISO=$iso"
[ -f "$files/$iso" ] || echo "ERROR computepatch not found: $files/$iso"
top=$(unzip -Z1 "$files/$dbs" 2>/dev/null | sed 's#^\./##; s#/.*##' | grep -v '^$' | sort -u)
[ "$(echo "$top" | grep -c .)" = 1 ] || echo "ERROR cannot tell the db_server_patch folder from $files/$dbs"
echo "DIR=$top"
[ -x "$tmp/$top/patchmgr" ] || echo "ERROR no patchmgr in $tmp/$top"
REMOTE
}

# Sets C_NODES and the rest from compute_read_details's output, or stops. $1 = that output
compute_parse_details() {
    local out="$1"
    if grep -q '^ERROR' <<<"$out"; then
        grep '^ERROR' <<<"$out" | sed 's/^ERROR /  /' | while IFS= read -r l; do err "$l"; done
        die "Compute patch details are not ready on $NODE (see above)."
    fi
    IFS=',' read -r -a C_NODES <<<"$(sed -n 's/^NODES=//p' <<<"$out")"
    C_TARGET="$(sed -n 's/^TARGET=//p' <<<"$out")"
    # Names only: each node has its own copy under the same paths.
    C_ISO="${COMPUTE_FILES_DIR}/$(sed -n 's/^ISO=//p' <<<"$out")"
    C_DIR="${COMPUTE_TMP_DIR}/$(sed -n 's/^DIR=//p' <<<"$out")"
    (( ${#C_NODES[@]} >= 2 )) || die "The staged record lists fewer than 2 compute nodes: ${C_NODES[*]-}"
    [[ -n "$C_TARGET" ]] || die "TARGET_COMPUTE_VERSION is not set in the conf file."
    local n
    for n in "${C_NODES[@]}"; do [[ "$n" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || die "Bad compute node name: $n"; done
    [[ "$C_TARGET" =~ ^[0-9][0-9.]*$ ]] || die "Unexpected TARGET_COMPUTE_VERSION: $C_TARGET"
    [[ "$C_ISO" =~ ^/[A-Za-z0-9._/-]+$ && "$C_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "Unexpected compute patch paths: $C_ISO, $C_DIR"
}

# The passes, as "runner target": the first node upgrades each of the others, then
# the second node upgrades the first.
compute_passes() {
    local i
    for (( i = 1; i < ${#C_NODES[@]}; i++ )); do echo "${C_NODES[0]} ${C_NODES[i]}"; done
    echo "${C_NODES[1]} ${C_NODES[0]}"
}

# Start patchmgr in a screen session on a node, as Oracle recommends. Fails if one is
# already running there. The command ignores Ctrl-C, Ctrl-\, Ctrl-Z and hangups and
# writes straight to its log, so neither ssh nor ending the session can stop it; the
# session's second window follows the log, and is what "screen -r" shows.
# $1 = runner, $2 = job name (log/rc/pid file prefix), rest = patchmgr arguments.
start_remote_patchmgr() {
    local runner="$1" job="$2"; shift 2
    local work="${COMPUTE_WORK_DIR}/${RUN_ID}" a args="" session
    session="zdlra_${RUN_ID}_${job}_$(date +%H%M%S)"
    for a in "$@"; do args+=" '$a'"; done
    on_script "$runner" "bash -s -- '$NODE_SCREEN' '$session' '$C_DIR' '$work' '$job' $args" <<'REMOTE'
scr=$1 session=$2 dir=$3 work=$4 job=$5; shift 5
log=$work/$job.log rc=$work/$job.rc pidf=$work/$job.pid
command -v "$scr" >/dev/null 2>&1 || { echo "ERROR screen not found on $(hostname) ($scr): patchmgr runs only in a screen session"; exit 1; }
if ps -eo args= 2>/dev/null | grep -Eq '[p]atchmgr .*(-dbnodes|-cells|--roceswitches)'; then
    echo "ERROR a patchmgr is already running on $(hostname)"; exit 3
fi
mkdir -p "$work" || { echo "ERROR cannot create $work"; exit 1; }
# Keep the log of an earlier attempt: it may be the only record of what happened.
[ ! -s "$log" ] || mv -f "$log" "$log.$(date +%Y%m%d_%H%M%S)"
: > "$log"; rm -f "$rc" "$pidf"
w='trap "" INT QUIT TSTP HUP; echo $$ > "$1"; cp "$1" "$(dirname "$1")/running.pid"; cd "$2" || { echo 97 > "$0"; exit 97; }; l=$3; shift 3; ./patchmgr "$@" >> "$l" 2>&1; echo $? > "$0"; "$ZDLRA_SCREEN" -S "$STY" -X quit >/dev/null 2>&1'
ZDLRA_SCREEN="$scr" "$scr" -dmS "$session" bash -c "$w" "$rc" "$pidf" "$dir" "$log" "$@" < /dev/null >> "$log" 2>&1 \
    || { echo "ERROR could not start a screen session on $(hostname)"; exit 1; }
# However slow the start, wait for its own record of its pid while the session is there.
n=0
while [ ! -s "$pidf" ] && [ ! -s "$rc" ]; do
    if ! "$scr" -ls 2>/dev/null | grep -q "[0-9]\.$session[[:space:]]" && [ "$n" -ge 10 ]; then break; fi
    sleep 1; n=$((n + 1))
done
[ -s "$pidf" ] || [ -s "$rc" ] || { echo "ERROR patchmgr did not start in screen session $session"; exit 1; }
"$scr" -S "$session" -X screen -t log tail -n +1 -F "$log" >/dev/null 2>&1 || true
echo "STARTED pid $(cat "$pidf" 2>/dev/null) in screen session $session"
REMOTE
}

# Poll a detached patchmgr on a node until its exit status is written, showing its
# log as it grows. A failed ssh (e.g. a reboot) only means "try again". If the node
# answers, and neither the wrapper nor any patchmgr is running, with no exit status, it
# was killed: that is recorded on the node as exit 99, so picking up starts the step
# again. A patchmgr still running after its wrapper died is waited for, never restarted.
# Copies the full log here; prints "<exit status> <local path>". If the log can't be copied,
# this stops with nothing recorded: a log that couldn't be read says nothing about the
# result, and picking up simply reads it again. $1 = runner, $2 = job.
wait_remote_patchmgr() {
    local runner="$1" job="$2" work="${COMPUTE_WORK_DIR}/${RUN_ID}"
    local local_log
    local_log="$(run_log_dir)/compute_${runner}_${job}.log"
    local shown=0 total rc="" start warned=0 out gone=0
    start=$(date +%s)
    while :; do
        if out="$(on "$runner" "echo RC=\$(cat '$work/$job.rc' 2>/dev/null); echo TOTAL=\$(wc -l < '$work/$job.log'); { kill -0 \"\$(cat '$work/$job.pid' 2>/dev/null)\" 2>/dev/null || ps -eo args= 2>/dev/null | grep -q '[p]atchmgr .*-dbnodes'; } && echo ALIVE=1 || echo ALIVE=0" 2>/dev/null)"; then
            rc="$(sed -n 's/^RC=//p' <<<"$out" | tr -dc '0-9')"
            total="$(sed -n 's/^TOTAL=//p' <<<"$out" | tr -dc '0-9')"
            if [[ -n "$total" ]] && (( total > shown )); then
                on "$runner" "sed -n '$(( shown + 1 )),${total}p' '$work/$job.log'" 2>/dev/null | sed "s|^|  ${runner}: |" >&2 || true
                shown=$total
            fi
            [[ -n "$rc" ]] && break
            # Twice in a row, in case it finished between reading the status and the process.
            if grep -qx 'ALIVE=0' <<<"$out"; then gone=$((gone + 1)); else gone=0; fi
            if (( gone >= 2 )); then
                err "patchmgr $job on $runner ended without an exit status (was it killed?)."
                on "$runner" "echo 99 > '$work/$job.rc'" 2>/dev/null || true
                rc=99
                break
            fi
        else
            gone=0
            warn "Could not reach $runner; patchmgr keeps running there. Trying again."
        fi
        if (( ! warned && $(date +%s) - start > COMPUTE_WARN_MINUTES * 60 )); then
            warn "patchmgr $job on $runner has run for over ${COMPUTE_WARN_MINUTES} min; still waiting (not stopping it)."
            warned=1
        fi
        sleep "$COMPUTE_POLL_SECONDS"
    done
    # The screen session closes right after the exit status is written. Until it has, ps
    # there still shows the patchmgr command line, and the next start would refuse.
    on "$runner" "for i in \$(seq 30); do $NODE_SCREEN -ls 2>/dev/null | grep -q '[0-9]\.zdlra_${RUN_ID}_${job}_[0-9]*[[:space:]]' || exit 0; sleep 1; done; exit 1" 2>/dev/null \
        || warn "The screen session of $job on $runner is still open (or $runner isn't answering); carrying on."
    [[ ! -s "$local_log" ]] || mv -f "$local_log" "${local_log}.$(date +%Y%m%d_%H%M%S)"
    local tries=0
    until on "$runner" "cat '$work/$job.log'" > "$local_log" 2>/dev/null; do
        tries=$((tries + 1))
        (( tries < 5 )) || die "patchmgr $job on $runner finished (exit $rc), but its log can't be read from here. Nothing is lost."
        warn "Could not read the log of $job from $runner; trying again."
        sleep "$COMPUTE_POLL_SECONDS"
    done
    on "$runner" "rm -f '$work/running.pid'" 2>/dev/null || true
    echo "$rc $local_log"
}

# Check a finished patchmgr run. $1 = exit status, $2 = local log, $3 = what.
check_patchmgr_log() {
    local rc="$1" log="$2" what="$3" failed warnings
    failed="$(grep -E 'FAILED' "$log" | head -10 || true)"
    if [[ -n "$failed" ]]; then
        while IFS= read -r l; do err "  $l"; done <<<"$failed"
        die "$what reported failures. Log: $log"
    fi
    (( rc != 97 )) || die "$what: cannot enter $C_DIR. Log: $log"
    (( rc == 0 )) || die "$what exited with code $rc. Log: $log"
    grep -q 'SUCCESS: Completed run of command' "$log" && grep -q 'Exit status:0' "$log" \
        || die "$what did not report a completed run. Log: $log"
    if grep -qE 'has state: ' "$log" && grep -E 'has state: ' "$log" | grep -vqE 'has state: SUCCESS'; then
        die "$what: a node did not reach state SUCCESS. Log: $log"
    fi
    warnings="$(grep -E '^[A-Za-z0-9._-]+: WARNING:' "$log" || true)"
    if [[ -n "$warnings" ]]; then
        warn "$what: SUCCESS WITH WARNING(S):"
        while IFS= read -r l; do warn "  $(cut -c1-200 <<<"$l")"; done <<<"$warnings"
        if (( COMPUTE_PAUSE_ON_WARNINGS && ! ACCEPT_WARNINGS )); then
            err "$what has warnings and COMPUTE_PAUSE_ON_WARNINGS=1. Once reviewed, accept them: $0 -z $ZDLRA --watch $RUN_ID --accept-warnings$(xflag)"
            print_undo
            exit 3
        fi
    fi
    info "$what: completed."
}

# check_patchmgr_log for a job on a node. A step that ended badly with exit 0 (FAILED
# lines, no success line) is recorded on the node as exit 98, so picking up starts it
# again; stopping on warnings is not, as the step itself worked.
# $1 = runner, $2 = job, $3 = "<exit status> <local log>", $4 = what.
check_compute_job() {
    local rc=0
    ( check_patchmgr_log "${3%% *}" "${3#* }" "$4" ) || rc=$?
    (( rc != 0 )) || return 0
    if (( rc != 3 )) && [[ "${3%% *}" == 0 ]]; then
        on "$1" "echo 98 > '${COMPUTE_WORK_DIR}/${RUN_ID}/$2.rc'" 2>/dev/null || true
    fi
    exit 1
}

# The patched node's image version, from the runner (the patched node may still be
# coming up, so this retries, for up to COMPUTE_VERSION_WAIT_MINUTES).
check_compute_version() {
    local runner="$1" target="$2" work="${COMPUTE_WORK_DIR}/${RUN_ID}" out ver start
    start=$(date +%s)
    while :; do
        if out="$(on "$runner" "$NODE_DCLI -g '$work/db_nodes_${target}' -l root 'imageinfo -ver'" 2>/dev/null)" && [[ -n "$out" ]]; then
            ver="$(sed -n "s/^${target}:[[:space:]]*//p" <<<"$out" | head -1 | tr -d '[:space:]')"
            [[ -n "$ver" ]] && break
        fi
        if (( $(date +%s) - start > COMPUTE_VERSION_WAIT_MINUTES * 60 )); then
            err "Last answer from $NODE_DCLI on $runner: $(head -3 <<<"${out:-nothing}" | tr '\n' ' ')"
            die "No image version from $target after ${COMPUTE_VERSION_WAIT_MINUTES} min. patchmgr itself has finished: check $target."
        fi
        warn "No image version from $target yet (checked from $runner); trying again."
        sleep "$COMPUTE_POLL_SECONDS"
    done
    [[ "$ver" == "$C_TARGET" ]] || die "$target is on $ver, expected $C_TARGET."
    info "$target is on $C_TARGET."
}

# Where a job stands on a node: "rc <N>", "started" or "none". A node that doesn't answer
# must never read as "not started", so this retries, then returns 1.
# $1 = runner, $2 = job
job_state() {
    local work="${COMPUTE_WORK_DIR}/${RUN_ID}" out i
    for (( i = 0; i < 5; i++ )); do
        if out="$(on "$1" "if [ -s '$work/$2.rc' ]; then echo rc \$(tr -dc 0-9 < '$work/$2.rc'); elif [ -f '$work/$2.pid' ]; then echo started; else echo none; fi" 2>/dev/null)" && [[ -n "$out" ]]; then
            echo "$out"
            return 0
        fi
        warn "Could not reach $1 to check $2; trying again."
        sleep "$COMPUTE_POLL_SECONDS"
    done
    return 1
}

# A node's image version now, read once from the runner; empty if it can't be read.
# $1 = runner, $2 = node
node_version() {
    local out
    out="$(on "$1" "$NODE_DCLI -g '${COMPUTE_WORK_DIR}/${RUN_ID}/db_nodes_$2' -l root 'imageinfo -ver'" 2>/dev/null || true)"
    sed -n "s/^$2:[[:space:]]*//p" <<<"$out" | head -1 | tr -d '[:space:]'
}

# One pass: on runner, upgrade target. $3 = step to start from (precheck, precheck_wait,
# upgrade, verify), so --watch can pick up a pass where it was.
compute_pass() {
    local runner="$1" target="$2" from="${3:-precheck}" work="${COMPUTE_WORK_DIR}/${RUN_ID}"
    local common=(-dbnodes "$work/db_nodes_${target}" -log_dir auto -target_version "$C_TARGET" -iso_repo "$C_ISO")
    local st out res
    info "-- pass: $runner upgrades $target (to $C_TARGET) --"
    # Picking up a precheck: if it never started or it failed, start it again.
    if [[ "$from" == precheck_wait ]]; then
        st="$(job_state "$runner" "precheck_${target}")" || die "$runner is not answering; can't tell how its patchmgr -precheck went."
        case "$st" in
            none)     info "$runner: patchmgr -precheck for $target never started; starting it"; from=precheck ;;
            "rc 0"|started) ;;
            *)        info "$runner: the previous patchmgr -precheck for $target failed ($st); starting it again"; from=precheck ;;
        esac
    fi
    if [[ "$from" == precheck ]]; then
        state_set stage=compute "runner=$runner" "target=$target" step=precheck
        on "$runner" "[ -f '$C_ISO' ] && [ -x '$C_DIR/patchmgr' ]" \
            || die "$runner: the ISO repo $C_ISO or $C_DIR/patchmgr is missing on this node."
        on "$runner" "mkdir -p '$work' && echo '$target' > '$work/db_nodes_${target}'" \
            || die "$runner: could not write $work/db_nodes_${target}"
        if [[ "$(node_version "$runner" "$target")" == "$C_TARGET" ]]; then
            info "$target is already on $C_TARGET: not running patchmgr."
            from=verify
        else
            # Unzipping over a running patchmgr would change its files underneath it.
            on "$runner" "if ps -eo args= 2>/dev/null | grep -Eq '[p]atchmgr .*(-dbnodes|-cells|--roceswitches)'; then exit 3; fi; cd '$C_DIR' && { [ ! -f dbnodeupdate.zip ] || unzip -q -o dbnodeupdate.zip; }" \
                || die "$runner: a patchmgr is running there, or dbnodeupdate.zip could not be unzipped in $C_DIR"
            out="$(start_remote_patchmgr "$runner" "precheck_${target}" "${common[@]}" -precheck -nomodify_at_prereq)" || die "$runner: $out"
            info "$runner: patchmgr -precheck ${out#STARTED }"
            info "  Watch it: ssh -t ${SSH_USER}@${runner} $NODE_SCREEN -r ${out##* }   (leave with Ctrl-A then d)"
        fi
    fi
    if [[ "$from" == precheck || "$from" == precheck_wait ]]; then
        res="$(wait_remote_patchmgr "$runner" "precheck_${target}")" || exit 1
        check_compute_job "$runner" "precheck_${target}" "$res" "patchmgr -precheck on $runner for $target"
        from=upgrade
    fi
    if [[ "$from" == upgrade ]]; then
        state_set stage=compute "runner=$runner" "target=$target" step=upgrade
        st="$(job_state "$runner" "upgrade_${target}")" || die "$runner is not answering; can't tell how its patchmgr -upgrade went."
        case "$st" in
            started|"rc 0")
                info "$runner: patchmgr -upgrade for $target was already started; waiting for it" ;;
            *)
                # Never upgrade a node twice: look before starting, or starting again.
                local ver
                ver="$(node_version "$runner" "$target")"
                if [[ "$ver" == "$C_TARGET" ]]; then
                    info "$target is already on $C_TARGET: not running patchmgr -upgrade."
                    from=verify
                elif [[ "$st" != none && -z "$ver" ]]; then
                    die "The last patchmgr -upgrade for $target failed ($st), and its version can't be read now. Check $target before picking up."
                else
                    [[ "$st" == none ]] || info "$runner: the previous patchmgr -upgrade for $target failed ($st); starting it again"
                    [[ -n "$ver" ]] || warn "Could not read the version of $target before starting."
                    out="$(start_remote_patchmgr "$runner" "upgrade_${target}" "${common[@]}" -upgrade)" || die "$runner: $out"
                    info "$runner: patchmgr -upgrade ${out#STARTED } ($target reboots)"
                    info "  Watch it: ssh -t ${SSH_USER}@${runner} $NODE_SCREEN -r ${out##* }   (leave with Ctrl-A then d)"
                fi ;;
        esac
    fi
    if [[ "$from" == upgrade ]]; then
        res="$(wait_remote_patchmgr "$runner" "upgrade_${target}")" || exit 1
        check_compute_job "$runner" "upgrade_${target}" "$res" "patchmgr -upgrade on $runner for $target"
    fi
    state_set stage=compute "runner=$runner" "target=$target" step=verify
    check_compute_version "$runner" "$target"
    # Before the next pass takes another node down, and before going on.
    wait_node_ready "$target"
}

# Wait until a node is back up, database included (NODE_READY_CMD). $1 = node
wait_node_ready() {
    local start
    start=$(date +%s)
    until on "$1" "$NODE_READY_CMD" 2>/dev/null; do
        if (( $(date +%s) - start > NODE_READY_MINUTES * 60 )); then
            die "$1 isn't ready: after ${NODE_READY_MINUTES} min, this still fails there: $NODE_READY_CMD"
        fi
        warn "$1 isn't ready yet; trying again."
        sleep "$COMPUTE_POLL_SECONDS"
    done
    info "$1 is ready."
}

step_compute() {
    info "== compute (from the jump server) =="
    WATCHING="compute"
    compute_gather
    info "Compute nodes: ${C_NODES[*]}; target $C_TARGET"
    info "ISO repo: $C_ISO"
    info "db_server_patch: $C_DIR"
    local runner target
    if (( DRY_RUN )); then
        while read -r runner target; do
            info "[dry-run] on $runner: db_nodes file with only $target; cd $C_DIR; unzip -q dbnodeupdate.zip"
            info "[dry-run] on $runner: ./patchmgr -dbnodes <db_nodes $target> -precheck -log_dir auto -target_version $C_TARGET -iso_repo $C_ISO -nomodify_at_prereq"
            info "[dry-run] on $runner: ./patchmgr -dbnodes <db_nodes $target> -upgrade -log_dir auto -target_version $C_TARGET -iso_repo $C_ISO"
            info "[dry-run] on $runner: $NODE_DCLI -g <db_nodes $target> -l root 'imageinfo -ver'  ($target must be $C_TARGET)"
        done < <(compute_passes)
        return 0
    fi
    # Pick up where a previous watch left off (--watch), else start at the first pass.
    local resume_runner resume_target resume_step skipping=0
    resume_runner="$(state_get runner)"; resume_target="$(state_get target)"; resume_step="$(state_get step)"
    [[ "$(state_get stage)" == compute && -n "$resume_runner" ]] && skipping=1
    while read -r runner target; do
        if (( skipping )); then
            if [[ "$runner $target" != "$resume_runner $resume_target" ]]; then
                info "Pass $runner -> $target already done."
                continue
            fi
            skipping=0
            local step="$resume_step"; [[ "$step" == precheck ]] && step=precheck_wait
            compute_pass "$runner" "$target" "$step"
        else
            compute_pass "$runner" "$target"
        fi
    done < <(compute_passes)
    wait_node_ready "$NODE"
    info "All compute nodes are on $C_TARGET."
}

# ---------------------------------------------------------------------------
step_preflight() {
    info "== preflight =="
    info "Appliance $ZDLRA, patch node $NODE, dry run: $DRY_RUN"
    if [[ -n "$SSH_PASSWORD_CMD" ]]; then
        on_node true || die "Cannot ssh to ${SSH_USER}@${NODE} with the password from SSH_PASSWORD_CMD: $(ssh_error)"
    else
        on_node true || die "Cannot ssh to ${SSH_USER}@${NODE} without a password."
    fi
    on_node "[ -x '$REMOTE_SCRIPT' ] && [ -f '$REMOTE_CONFIG' ]" \
        || die "${NODE}: $REMOTE_SCRIPT or $REMOTE_CONFIG not found."
    on_node "command -v '$NODE_SCREEN' >/dev/null 2>&1" \
        || die "${NODE}: screen not found ($NODE_SCREEN). The precheck, racli and patchmgr run only in screen sessions."
    # A dry-run blackout start checks the emcli login, reason and targets without creating anything.
    local saved=$DRY_RUN
    DRY_RUN=1; blackout start || { DRY_RUN=$saved; die "Blackout settings are not ready (see above)."; }
    DRY_RUN=$saved
    local c
    [[ -z "$OEM_JOBS_DIR" || -d "$OEM_JOBS_DIR" ]] || die "OEM_JOBS_DIR not found: $OEM_JOBS_DIR"
    for c in ${OEM_JOBS_SUSPEND_CMD[0]-} ${OEM_JOBS_RESUME_CMD[0]-}; do
        # Test the file from OEM_JOBS_DIR, as it is run: a relative or a full path both work.
        ( if [[ -n "$OEM_JOBS_DIR" ]]; then cd "$OEM_JOBS_DIR" || exit 1; fi; [[ -x "$c" ]] ) \
            || die "OEM job command not found or not executable${OEM_JOBS_DIR:+ in $OEM_JOBS_DIR}: $c"
    done
    if [[ "${OEM_JOBS_SUSPEND_CMD[*]-} ${OEM_JOBS_RESUME_CMD[*]-}" == *"{jobs_db}"* ]]; then
        [[ -n "${OEM_JOBS_DB[$ZDLRA]:-}" ]]             || die "OEM_JOBS_DB[$ZDLRA] is not set in $CONFIG_FILE: the name the OEM jobs script uses for $ZDLRA (for example RA1GF2)."
        info "OEM jobs name for $ZDLRA: $(jobs_db)"
    fi
    (( ${#OEM_JOBS_SUSPEND_CMD[@]} )) || warn "OEM_JOBS_SUSPEND_CMD is not set; OEM backup jobs will not be suspended."
}

# Check the phase list against the node's, before anything has started: a typo must not
# wait until after the blackout and the OEM job suspend. "compute" runs from here.
check_phase_list() {
    local known p last=-1 i found node_phases=0 compute_seen=0
    known="$(on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --list-phases" 2>/dev/null)" \
        || die "${NODE}: could not read the phase list from $REMOTE_SCRIPT."
    local names=()
    mapfile -t names <<<"$known"
    [[ -n "$(xargs <<<"$PHASES")" ]] || die "The phase list is empty."
    for p in $PHASES; do
        [[ "$p" != compute ]] || { compute_seen=1; continue; }
        found=-1
        for i in "${!names[@]}"; do [[ "${names[$i]}" != "$p" ]] || found=$i; done
        (( found >= 0 )) || die "Unknown phase in the list: $p. Phases: compute ${names[*]}"
        (( found > last )) || die "Phases must be listed once each, in this order: ${names[*]} (and compute before postcheck, resume and report). Got: $PHASES"
        # postcheck expects upgraded compute nodes, and the replication that resume turns
        # back on must not meet their reboots.
        if [[ "$p" == postcheck || "$p" == resume || "$p" == report ]] && has_compute && (( ! compute_seen )); then
            die "compute must come before $p in the phase list. Got: $PHASES"
        fi
        last=$found
        node_phases=1
    done
    (( node_phases )) || has_compute || die "The phase list has nothing to run: $PHASES"
    info "Phases: $PHASES"
    # Not hours into the window: is what compute needs there?
    if has_compute; then
        compute_gather
        compute_check_nodes
        info "Compute: ${C_NODES[*]}, to $C_TARGET"
    fi
}

# Every compute node needs its own copy of the patch, from the same archive. Found out mid-
# window, a node would already have been rebooted.
compute_check_nodes() {
    local n out sha first=""
    for n in "${C_NODES[@]}"; do
        out="$(on "$n" "[ -f '$C_ISO' ] || echo 'MISSING $C_ISO'; [ -x '$C_DIR/patchmgr' ] || echo 'MISSING $C_DIR/patchmgr'; command -v '$NODE_SCREEN' >/dev/null 2>&1 || echo 'MISSING screen ($NODE_SCREEN)'; echo \"SHA \$(sed -n 's/^sha256=//p' '$NODE_STAGED_RECORD' 2>/dev/null)\"" 2>/dev/null)" \
            || die "$n isn't answering, so can't check its compute patch."
        ! grep -q '^MISSING' <<<"$out" || die "$n: $(grep '^MISSING' <<<"$out" | tr '\n' ' ')"
        sha="$(sed -n 's/^SHA //p' <<<"$out")"
        [[ -n "$sha" ]] || die "$n: no staged record at $NODE_STAGED_RECORD. Is it staged?"
        [[ -n "$first" ]] || first="$sha"
        [[ "$sha" == "$first" ]] || die "$n is staged with a different archive from ${C_NODES[0]} (${sha:0:12}... and ${first:0:12}...). Stage it again."
    done
}

step_precheck_start() {
    info "== precheck (on $NODE, detached) =="
    WATCHING="precheck_start"
    on_node "$(remote_cmd --detach precheck)" || die "Could not start the precheck on $NODE."
    RUN_ID="$(on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --status" | status_field Run)"
    [[ "$RUN_ID" =~ ^[0-9_]+$ ]] || die "Could not read the run id from $NODE."
    take_run_lock
    save_run_settings
    WATCHING="precheck"
    info "Precheck started in run $RUN_ID. Status reads \"pre-precheck\" during the quick checks, then \"running precheck\" once Oracle's precheck starts."
}

on_interrupt() {
    echo >&2
    if [[ "$WATCHING" == compute ]]; then
        warn "Stopped watching. patchmgr keeps running on its compute node; nothing is stopped."
        warn "Watch again:     $0 -z $ZDLRA --watch $RUN_ID$(xflag)"
        warn "Watching again picks up the compute pass where it was, then carries on."
        print_undo
    elif [[ "$WATCHING" == verify ]]; then
        warn "Stopped watching. verify keeps running on $NODE; the patching is finished, OEM jobs are resumed and the blackout ended."
        warn "Watch again:     $0 -z $ZDLRA --watch $RUN_ID$(xflag)"
    elif [[ "$WATCHING" == jobs ]]; then
        warn "Stopped during the blackout start or the OEM job suspend, so patching has not started. Both may be partly done."
        warn "Undo them with the commands below, then continue later: $0 -z $ZDLRA --resume $RUN_ID$(xflag)"
        print_undo
    elif [[ "$WATCHING" == setup ]]; then
        if [[ -n "$RESUME_RUN_ID" ]]; then
            warn "Stopped before picking up run $RESUME_RUN_ID. Nothing new was started; whatever that run is doing on $NODE carries on."
            warn "Continue later:  $0 -z $ZDLRA --resume $RESUME_RUN_ID$(xflag)"
        else
            warn "Stopped before the precheck was started. Nothing was started on ${NODE:-the node} and nothing has changed."
        fi
    elif [[ "$WATCHING" == precheck_start ]]; then
        warn "Stopped while the precheck was being started on $NODE, so it may or may not have started. Nothing has changed."
        warn "See if it did:   ssh ${SSH_USER}@${NODE} $REMOTE_SCRIPT -c $REMOTE_CONFIG --status"
        warn "If that shows a new run, continue it with: $0 -z $ZDLRA --resume <run id>$(xflag)"
    elif [[ "$WATCHING" == precheck ]]; then
        # Say where the precheck really is: it may not have started yet, or be finished.
        local st
        st="$(run_status || true)"
        case "$st" in
            *failed*)
                warn "Stopped watching. The precheck on $NODE has failed ($st). Nothing has changed."
                warn "Once the problem is fixed, start a new run: $0 -z $ZDLRA$(xflag)"
                exit 130 ;;
            *awaiting\ approval*|*precheck\ approved*|*completed*)
                warn "Stopped. The precheck on $NODE has finished and is waiting for approval. Nothing has changed." ;;
            *pre-precheck*)
                warn "Stopped watching. Oracle's precheck has not started yet on $NODE: the quick checks before it are still running, and it starts on its own after them. Nothing has changed." ;;
            *running*)
                warn "Stopped watching. The precheck keeps running on $NODE; nothing has changed yet." ;;
            *)
                warn "Stopped watching. Could not read where the precheck is on $NODE${st:+ ($st)}; whatever it is doing carries on. Nothing has changed." ;;
        esac
        warn "Continue later:  $0 -z $ZDLRA --resume $RUN_ID$(xflag)"
    else
        warn "Stopped watching. The patch keeps running on $NODE."
        warn "Watch again:     $0 -z $ZDLRA --watch $RUN_ID$(xflag)"
        warn "Watching again resumes OEM jobs and ends the blackout when the run completes. To do it by hand:"
        print_undo
    fi
    exit 130
}

# Where the node stands with the phases in $1. The one place this is decided. Sets NODE_STATE:
#   running     something is running there, so nothing else may start
#   finished    nothing is running and every phase is done, whatever the status says
#   failed      the status says failed, and phases are left
#   unfinished  nothing is running, no failure, and phases are left
# and NODE_STATUS and NODE_LEFT. Returns 1 if the node doesn't answer, 2 if the run isn't
# there. phases_done is what
# counts, not the status: any by-hand command that works writes "completed". A dry run
# records nothing, so there the status has to do.
NODE_STATE=""
NODE_STATUS=""
NODE_LEFT=""
node_state() {
    local out finished p rc=0
    out="$(on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --status --run-id $RUN_ID" 2>/dev/null)" || rc=$?
    # The script itself said no: the run isn't there. (ssh's own failures are 255.)
    (( rc != 1 )) || return 2
    (( rc == 0 )) || return 1
    NODE_STATUS="$(status_field Status <<<"$out")"
    [[ -n "$NODE_STATUS" ]] || return 1
    NODE_LEFT=""
    if [[ -z "$(xargs <<<"$1")" ]]; then
        NODE_STATE=finished
        return 0
    fi
    if (( DRY_RUN )); then
        case "$NODE_STATUS" in
            *failed*)    NODE_STATE=failed ;;
            *running*)   NODE_STATE=running ;;
            *completed*) NODE_STATE=finished ;;
            *)           NODE_STATE=unfinished ;;
        esac
        return 0
    fi
    finished=" $(status_field Done <<<"$out") $(status_field Skipped <<<"$out") "
    for p in $1; do
        [[ "$finished" == *" $p "* ]] || NODE_LEFT+="$p "
    done
    if [[ "$NODE_STATUS" != *failed* && "$NODE_STATUS" == *running* ]]; then NODE_STATE=running
    elif [[ -z "$NODE_LEFT" ]]; then NODE_STATE=finished
    elif [[ "$NODE_STATUS" == *failed* ]]; then NODE_STATE=failed
    else NODE_STATE=unfinished
    fi
}

# Poll the run until it reaches an end state for the current stage. Prints the final status;
# returns 0 for a good end state, 1 for a failure. Runs in a subshell when its output is
# captured, so the Ctrl-C trap is set in main.
#   precheck: "awaiting approval", "precheck approved" or "completed" are good; until
#             then it reads "pre-precheck: ..." (quick checks, Oracle's precheck not
#             started yet) and then "running precheck: ..."
#   others:   node_state for the phases in WATCH_PHASES
WATCH_PHASES=""
watch_until_done() {
    info "== watch $WATCHING (every ${POLL_SECONDS}s; Ctrl-C stops watching only) =="
    local status last="" misses=0
    while :; do
        if [[ "$WATCHING" != precheck ]]; then
            local rc=0
            node_state "$WATCH_PHASES" || rc=$?
            if (( rc == 2 )); then
                err "There's no run $RUN_ID on $NODE."
                echo "no such run"
                return 1
            fi
            if (( rc == 0 )); then
                misses=0
                if [[ "$NODE_STATUS" != "$last" ]]; then
                    info "$NODE: $NODE_STATUS"
                    last="$NODE_STATUS"
                fi
                case "$NODE_STATE" in
                    finished)   echo "$NODE_STATUS"; return 0 ;;
                    failed)     echo "$NODE_STATUS"; return 1 ;;
                    unfinished)
                        err "Nothing is running on $NODE, but these phases aren't finished: $NODE_LEFT"
                        echo "$NODE_STATUS"
                        return 1 ;;
                esac
            else
                misses=$((misses + 1))
                warn "Could not read status from $NODE (attempt $misses); the work continues there."
            fi
            sleep "$POLL_SECONDS"
            continue
        fi
        status="$(run_status || true)"
        if [[ -n "$status" ]]; then
            misses=0
            if [[ "$status" != "$last" ]]; then
                info "$NODE: $status"
                last="$status"
            fi
            case "$status" in
                *failed*)  echo "$status"; return 1 ;;
                *awaiting\ approval*|*precheck\ approved*|*completed*)
                           echo "$status"; return 0 ;;
            esac
        else
            misses=$((misses + 1))
            warn "Could not read status from $NODE (attempt $misses); the work continues there."
        fi
        sleep "$POLL_SECONDS"
    done
}

# Review and approve a finished precheck, unless it is already approved or the
# node's config does not ask for approval ($1 = status from the node).
step_approve() {
    case "$1" in
        *precheck\ approved*) info "Precheck in run $RUN_ID is already approved."; return 0 ;;
        *completed*)          info "Precheck finished; the node's config does not ask for approval."; return 0 ;;
    esac
    info "== approve (on $NODE) =="
    # -t gives the remote script a terminal for the review and the APPROVE prompt.
    # With SSH_PASSWORD_CMD, this goes through the node's open connection.
    ssh_master "$NODE" || die "Cannot ssh to ${SSH_USER}@${NODE}: $(ssh_error) Continue later: $0 -z $ZDLRA --resume $RUN_ID$(xflag)"
    ssh -t -o ConnectTimeout=15 ${SSH_MUX_OPTS[@]+"${SSH_MUX_OPTS[@]}"} "${SSH_USER}@${NODE}" "$(remote_cmd --approve --run-id "$RUN_ID")" \
        || die "Precheck not approved. Nothing was changed and no blackout was created. Continue later: $0 -z $ZDLRA --resume $RUN_ID$(xflag)"
    info "Precheck approved in run $RUN_ID"
}

step_blackout_start() {
    info "== blackout =="
    blackout start || die "Blackout was not created; patching not started. Continue later: $0 -z $ZDLRA --resume $RUN_ID$(xflag)"
    if (( ! DRY_RUN )); then
        BLACKOUT_ACTIVE=1
        state_put "blackout_name=$(cat "${STATE_DIR}/${ZDLRA}.blackout" 2>/dev/null || true)"
    fi
}

step_jobs_suspend() {
    info "== suspend OEM backup jobs =="
    (( DRY_RUN || ${#OEM_JOBS_SUSPEND_CMD[@]} == 0 )) || JOBS_SUSPENDED=1
    if ! run_jobs_cmd suspend ${OEM_JOBS_SUSPEND_CMD[@]+"${OEM_JOBS_SUSPEND_CMD[@]}"}; then
        err "Suspending OEM jobs failed; patching not started. Some jobs may already be suspended."
        JOBS_SUSPENDED=1
        print_undo
        exit 1
    fi
}

# Start node phases ($1, space-separated) in the background on the patch node.
# $2 = "continue": skip the phases the node already finished in this run.
step_patch() {
    local phases="$1"
    info "== patch (on $NODE, background): $phases =="
    local opts="--run-id $RUN_ID --background"
    [[ "${2:-}" == continue ]] && opts+=" --continue"
    (( SKIP_BACKUP_WAIT )) && opts+=" --skip-backup-wait"
    has_compute && opts+=" --expect-compute"
    if ! on_node "$(remote_cmd $opts $phases)"; then
        err "Could not start the patch phases on $NODE."
        err "Once fixed:      $0 -z $ZDLRA --continue $RUN_ID$(xflag)"
        print_undo
        exit 1
    fi
    WATCHING="patch"
}

# Start a stage's node phases. started=0 is recorded first, so if the start fails, the
# node's status from the stage before ("completed") is not taken for this stage's.
# $1 = stage, $2 = phases, $3 = "continue" (see step_patch)
start_stage() {
    state_set "stage=$1" started=0
    step_patch "$2" "${3:-}"
    state_set "stage=$1" started=1
}

# The node phases of a stage.
stage_phases() {
    case "$1" in
        before) phases_before ;;
        after)  xargs <<<"$(phases_before) $(phases_after)" ;;
        verify) echo verify ;;
    esac
}

# Picking up a stage whose start was not confirmed (started=0): find out if it started.
step_pickup_unstarted() {
    local stage="$1"
    node_state "$(stage_phases "$stage")" || die "Could not read run $RUN_ID from $NODE, so cannot tell if the $stage phases started. Try again."
    # A dry run has no phases_done: the 'completed' it sees is the stage before's.
    (( ! DRY_RUN )) || [[ "$NODE_STATE" != finished ]] || NODE_STATE=unfinished
    case "$NODE_STATE" in
        unfinished)
            info "The $stage phases never started (status: $NODE_STATUS). Starting them now."
            start_stage "$stage" "$(stage_phases "$stage")" continue ;;
        *)
            info "The $stage phases did start ($NODE_STATE; status: $NODE_STATUS)."
            state_set "stage=$stage" started=1 ;;
    esac
}

step_jobs_resume() {
    if (( KEEP_BLACKOUT )); then
        info "OEM jobs left suspended (--keep-blackout). Resume them with: $(jobs_resume_text)"
        return 0
    fi
    # Picking up after this already ran: not again. A failed one does run again.
    if [[ "$(state_get jobs_resumed)" == 1 ]]; then
        info "OEM backup jobs were already resumed for this run."
        return 0
    fi
    info "== resume OEM backup jobs =="
    JOBS_RESUME_PROBLEM=""
    if run_jobs_cmd resume ${OEM_JOBS_RESUME_CMD[@]+"${OEM_JOBS_RESUME_CMD[@]}"}; then
        (( DRY_RUN )) || state_put jobs_resumed=1
    else
        JOBS_RESUME_PROBLEM="resuming them failed. Resume them with: $(jobs_resume_text)"
    fi
    state_put "resume_problem=$JOBS_RESUME_PROBLEM"
    [[ -z "$JOBS_RESUME_PROBLEM" ]] || err "OEM backup jobs: $JOBS_RESUME_PROBLEM"
}

# The last thing anyone sees, whichever way the run ends.
report_resume_problem() {
    [[ -z "$JOBS_RESUME_PROBLEM" ]] || err "NOT ALL BACKUPS ARE BACK ON. OEM backup jobs: $JOBS_RESUME_PROBLEM"
}

step_blackout_stop() {
    if (( KEEP_BLACKOUT )); then
        info "Blackout left on (--keep-blackout). End it with: ${SCRIPT_DIR}/oem_blackout.sh stop -z $ZDLRA -x"
        return 0
    fi
    if [[ "$(state_get blackout_ended)" == 1 ]]; then
        info "The blackout was already ended for this run."
        return 0
    fi
    info "== end blackout =="
    if (( DRY_RUN )); then
        info "[dry-run] would end the blackout for $ZDLRA (none was created)"
        return 0
    fi
    if blackout stop; then
        state_put blackout_ended=1
    else
        warn "Could not end the blackout. End it with: ${SCRIPT_DIR}/oem_blackout.sh stop -z $ZDLRA -x"
    fi
}

main() {
    parse_args "$@"
    load_config
    pick_node
    trap on_interrupt INT
    trap on_exit EXIT
    ssh_password_setup

    local stage="before"
    if [[ -n "$WATCH_RUN_ID" || -n "$CONTINUE_RUN_ID" ]]; then
        RUN_ID="${WATCH_RUN_ID:-$CONTINUE_RUN_ID}"
        WATCHING="patch"
        take_run_lock
        load_run_settings
        stage="$(state_get stage)"; stage="${stage:-before}"
        info "Picking up run $RUN_ID at: $stage"
        [[ "$stage" != done ]] || die "Run $RUN_ID is already done. Report: ssh ${SSH_USER}@${NODE} $REMOTE_SCRIPT -c $REMOTE_CONFIG --report --run-id $RUN_ID"
        [[ "$stage" != precheck ]] || die "Run $RUN_ID has not got past its precheck: $0 -z $ZDLRA --resume $RUN_ID$(xflag)"
        if (( ! DRY_RUN )) && [[ "$stage" != verify ]]; then
            [[ "$(state_get blackout_ended)" == 1 ]] || BLACKOUT_ACTIVE=1
            (( ${#OEM_JOBS_SUSPEND_CMD[@]} == 0 )) || [[ "$(state_get jobs_resumed)" == 1 ]] || JOBS_SUSPENDED=1
        fi
        refuse_if_abandoned "$stage"
        [[ "$(state_get started)" != 0 ]] || step_pickup_unstarted "$stage"
        [[ -z "$CONTINUE_RUN_ID" ]] || step_continue "$stage"
    else
        step_preflight
        if [[ -n "$RESUME_RUN_ID" ]]; then
            RUN_ID="$RESUME_RUN_ID"
            take_run_lock
            local saved_stage
            saved_stage="$(state_get stage)"
            [[ -z "$saved_stage" || "$saved_stage" == precheck ]] \
                || die "Run $RUN_ID is past its precheck (at: $saved_stage). Use: $0 -z $ZDLRA --continue $RUN_ID$(xflag)"
            on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --status --run-id $RUN_ID" >/dev/null 2>&1 \
                || die "No run $RUN_ID on $NODE (or it isn't answering)."
            if [[ -n "$(state_get phases)" ]]; then load_run_settings; else save_run_settings; fi
            check_phase_list
            WATCHING="precheck"
            info "Resuming run $RUN_ID (status: $(run_status || echo unknown))"
        else
            check_phase_list
            step_precheck_start
        fi
        local status
        status="$(watch_until_done)" || die "Precheck failed in run $RUN_ID ($status). Nothing was changed and no blackout was created."
        step_approve "$status"
        # Still good? Refuse now, not after the blackout and 30 minutes of job suspend.
        on_node "$(remote_cmd --check-approval --run-id "$RUN_ID")" \
            || die "Run $RUN_ID's approval isn't good any more (see above). Nothing was changed and no blackout was created. Run the precheck again."
        WATCHING="jobs"
        step_blackout_start
        step_jobs_suspend
        if [[ -n "$(phases_before)" ]]; then
            start_stage before "$(phases_before)"
        else
            state_set stage=before started=1
        fi
    fi

    # The node phases before compute, then compute from here, then the rest.
    if [[ "$stage" == before ]]; then
        WATCH_PHASES="$(phases_before)"
        [[ -z "$WATCH_PHASES" ]] || watch_until_done >/dev/null || patch_failed
        if has_compute; then
            state_set stage=compute
            step_compute
            stage=after
            if [[ -n "$(phases_after)" ]]; then
                WATCHING="patch"
                start_stage after "$(phases_after)"
            else
                state_set stage=after started=1
            fi
        fi
    elif [[ "$stage" == compute ]]; then
        step_compute
        WATCHING="patch"
        if [[ -n "$(phases_after)" ]]; then
            start_stage after "$(phases_after)"
        else
            state_set stage=after started=1
        fi
    fi

    if [[ "$stage" != verify ]]; then
        # With only compute in the list, there is nothing on the node to wait for.
        WATCH_PHASES="$(phases_before) $(phases_after)"
        [[ -z "$(xargs <<<"$WATCH_PHASES")" ]] || watch_until_done >/dev/null || patch_failed
        info "Run $RUN_ID completed on $NODE."
        step_jobs_resume
        step_blackout_stop
        JOBS_SUSPENDED=0; BLACKOUT_ACTIVE=0
        if has_verify; then
            if [[ -n "$JOBS_RESUME_PROBLEM" ]]; then
                warn "verify not run: with the OEM jobs not all resumed, it can't tell you anything. Once they are: ssh ${SSH_USER}@${NODE} $(remote_cmd --run-id "$RUN_ID" verify)"
            elif (( KEEP_BLACKOUT )); then
                warn "verify not run: the OEM jobs are still suspended (--keep-blackout). Once they are resumed: ssh ${SSH_USER}@${NODE} $(remote_cmd --run-id "$RUN_ID" verify)"
            else
                start_stage verify verify
                stage=verify
            fi
        fi
    fi
    if [[ "$stage" == verify ]]; then
        WATCHING="verify"
        WATCH_PHASES="verify"
        watch_until_done >/dev/null || {
            err "verify failed on $NODE. The patching itself completed; OEM jobs are resumed and the blackout ended."
            err "Details:         ssh ${SSH_USER}@${NODE} $REMOTE_SCRIPT -c $REMOTE_CONFIG --status --run-id $RUN_ID"
            err "Run it again:    $0 -z $ZDLRA --continue $RUN_ID$(xflag)"
            report_resume_problem
            exit 1
        }
    fi
    # A job resume that failed outright can still be retried by picking the run up.
    if (( ! DRY_RUN )) && [[ -n "$JOBS_RESUME_PROBLEM" && "$(state_get jobs_resumed)" != 1 ]]; then
        err "To try the job resume again: $0 -z $ZDLRA --continue $RUN_ID$(xflag)"
    else
        state_set stage=done
    fi
    step_show_report
    info "Done. Report on $NODE: $REMOTE_SCRIPT -c $REMOTE_CONFIG --report --run-id $RUN_ID"
    report_resume_problem
}

# The run's report from the node: summary, version table, backup/replication check.
step_show_report() {
    local report
    report="$(on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --report --run-id $RUN_ID" 2>/dev/null)" \
        || { warn "Could not read the report from $NODE."; return 0; }
    info "== report (run $RUN_ID on $NODE) =="
    printf '%s\n' "$report"
}

# A pickup must not carry on patching after someone undid things by hand: the printed undo
# commands are for abandoning a run. $1 = stage
refuse_if_abandoned() {
    (( ! DRY_RUN )) || return 0
    local stage="$1" record="${STATE_DIR}/${ZDLRA}.blackout" name out
    [[ "$stage" != verify && "$(state_get blackout_ended)" != 1 ]] || return 0
    [[ -f "$record" ]] \
        || die "No blackout is recorded for $ZDLRA, so run $RUN_ID looks abandoned. Not continuing it: start a new run."
    name="$(state_get blackout_name)"
    [[ -z "$name" || "$(cat "$record")" == "$name" ]] \
        || die "The blackout recorded for $ZDLRA is $(cat "$record"), not this run's ($name). Not continuing run $RUN_ID: it would end that one."
    # Replication running again matters until the patching is over. A run with no compute has
    # resume in its 'before' stage, so there it's just that stage's own work.
    if [[ "$stage" == compute || ( "$stage" == before && " $(stage_phases before) " != *" resume "* ) ]]; then
        out="$(on_node "$REMOTE_SCRIPT -c $REMOTE_CONFIG --status --run-id $RUN_ID" 2>/dev/null || true)"
        if [[ -n "$(status_field Resumed <<<"$out")" ]]; then
            die "Run $RUN_ID's resume has already run, so replication isn't paused, and patching is not finished. Not continuing it: start a new run."
        fi
    fi
}

patch_failed() {
    err "Run $RUN_ID failed on $NODE. OEM jobs and the blackout are left as they are while you investigate."
    err "Details:         ssh ${SSH_USER}@${NODE} $REMOTE_SCRIPT -c $REMOTE_CONFIG --status --run-id $RUN_ID"
    err "Once fixed:      $0 -z $ZDLRA --continue $RUN_ID$(xflag)   (finished phases are skipped)"
    print_undo
    exit 1
}

# --continue: if nothing is running on the node and this stage's phases aren't all finished,
# start them again; the node skips the finished ones. A run that is still going is only
# watched. Compute passes pick up by themselves (a failed patchmgr step is started again).
step_continue() {
    local stage="$1"
    if [[ "$stage" == compute ]]; then
        info "Continuing the compute passes."
        return 0
    fi
    node_state "$(stage_phases "$stage")" || die "Could not read run $RUN_ID from $NODE. Try again."
    info "Status on $NODE: $NODE_STATUS"
    case "$NODE_STATE" in
        running)  info "The run is still going; watching it." ;;
        finished) info "Every phase of this stage is finished." ;;
        *)
            info "Not finished on the node: ${NODE_LEFT:-see its log}. Continuing."
            start_stage "$stage" "$(stage_phases "$stage")" continue ;;
    esac
}

main "$@"
