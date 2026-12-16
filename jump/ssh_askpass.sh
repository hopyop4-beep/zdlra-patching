#!/usr/bin/env bash
#
# ssh_askpass.sh - gives ssh the root password, for zdlra_patch_run.sh
#
# Not run by hand. When SSH_PASSWORD_CMD is set in zdlra_jump.conf, zdlra_patch_run.sh
# points ssh at this file (SSH_ASKPASS). When ssh needs the password, it runs this,
# which runs the command in ZDLRA_SSH_PASSWORD_CMD (SSH_PASSWORD_CMD with {node} and
# {zdlra} filled in) and prints the first line of its output for ssh to read.
# The password is never on a command line or written to a file.
#
# $1 is ssh's prompt. Only a password prompt is answered: a host key question
# ("Are you sure you want to continue connecting") or a key passphrase gets no answer,
# so ssh stops there.

prompt="${1:-}"
case "${prompt,,}" in
    *password*) ;;
    *) echo "ssh_askpass.sh: not a password prompt, not answered: $prompt" >&2; exit 1 ;;
esac
[[ -n "${ZDLRA_SSH_PASSWORD_CMD:-}" ]] || { echo "ssh_askpass.sh: ZDLRA_SSH_PASSWORD_CMD is not set" >&2; exit 1; }

# The command's own messages (stderr) go to ssh's error output, for the run to show.
pw="$(bash -c "$ZDLRA_SSH_PASSWORD_CMD" </dev/null)" \
    || { echo "ssh_askpass.sh: SSH_PASSWORD_CMD failed (exit $?)" >&2; exit 1; }
pw="${pw%%$'\n'*}"
pw="${pw%$'\r'}"
[[ -n "$pw" ]] || { echo "ssh_askpass.sh: SSH_PASSWORD_CMD printed nothing" >&2; exit 1; }
printf '%s\n' "$pw"
