#!/bin/bash
# Mirror Claude Code's session transcripts to the NAS, so session history
# survives losing the box entirely.
#
# Deliberately not part of the git repo: transcripts are append-only JSONL
# that grow steadily, and committing them every cycle would store a fresh
# full blob of a growing file each time. Nobody wants their history either -
# only the latest copy matters.

JOB=transcripts
# shellcheck source-path=SCRIPTDIR source=lib.sh
. /opt/aiwr/lib.sh

SRC="/claude-home"

# This is an ALLOWLIST, and the terminal --exclude='*' is what makes it one.
# An exclude list would be correct only for the files that exist today and
# would silently start copying anything a future Claude Code release adds to
# ~/.claude - including new credential material.
#
# These paths are hardcoded on purpose. No environment variable widens this
# set, so a .env edit cannot put secrets on the NAS.
FILTER=(
  --include='projects/'            --include='projects/**'
  --include='todos/'               --include='todos/**'
  --include='file-history/'        --include='file-history/**'
  --include='history.jsonl'
  --include='plugins/'
  --include='plugins/known_marketplaces.json'
  --include='plugins/installed_plugins.json'
  --exclude='*'
)

# Never copied, and there is no flag to turn any of them on:
#   .credentials.json  OAuth refresh tokens
#   .claude.json       holds oauthAccount and machineID (and lives outside
#                      SRC anyway, so it is doubly out of scope)
#   settings.json      can carry an env block with API keys
# Everything else falls to the terminal exclude above.
FORBIDDEN_BASENAMES='^(\.credentials\.json|\.claude\.json|settings\.json|settings\.local\.json|\.netrc|\.npmrc|id_rsa|id_ed25519|id_ecdsa)$|\.(pem|key|p12|pfx)$'

# A filter is one typo away from being wrong, so check what rsync actually
# intends to send before sending any of it.
#
# guard and mirror_role are called under `if !` by run, so errexit and the ERR
# trap are suspended inside them: every step that can fail ends in an explicit
# `|| return 1`, or a failed rsync would be followed by "mirrored".
guard() {
  local src="$1" guard_dest="$2" role="$3" listing offenders
  mkdir -p "${guard_dest}" || return 1
  # Capture the status. `|| true` here would mean a failed dry run yields an
  # empty listing, finds no offenders, and lets the real transfer run
  # unchecked. This is the guard standing between a filter typo and
  # credentials on another disk.
  if ! listing="$(rsync -a --dry-run --out-format='%n' --prune-empty-dirs \
                    "${FILTER[@]}" "${src}/" "${guard_dest}/" 2>/dev/null)"; then
    log error guard_dry_run_failed "role=${role} cannot tell what would be sent; refusing to transfer"
    return 1
  fi

  offenders="$(printf '%s\n' "${listing}" \
    | sed 's:/*$::' \
    | awk -F/ 'NF {print $NF}' \
    | grep -E "${FORBIDDEN_BASENAMES}" || true)"

  if [ -n "${offenders}" ]; then
    log error guard_tripped "role=${role} the filter would send credential-bearing files; nothing was transferred"
    printf '%s\n' "${offenders}" | sed "s/^/  role=${role} offender=/"
    return 1
  fi
}

mirror_role() {
  local role="$1" dest="${DEST}/claude-home/$1"
  mkdir -p "${dest}" || return 1

  # No --delete. If Claude prunes an old session locally the copy is still
  # wanted, which is precisely the catastrophic-failure case this covers.
  # The archive grows, so watch it.
  #
  # A live session's .jsonl is being appended while rsync reads it, so a copy
  # can end mid-line. JSONL tolerates that - the partial record is discarded
  # on read and the next run picks up the complete file.
  # Output to a file, not a pipe: `rsync | grep || true` would discard the
  # exit status and report a failed transfer as a success.
  rsync -a --prune-empty-dirs --stats \
    "${FILTER[@]}" \
    "${SRC}/${role}/" "${dest}/" > "/tmp/transcripts.${role}.out" || {
      log error rsync_failed "role=${role} dest=${dest}"
      return 1
    }
  grep -E '^(Number of regular files transferred|Total transferred)' \
    "/tmp/transcripts.${role}.out" | sed "s/^/role=${role} /" || true

  info mirrored "role=${role} dest=${dest}"
}

# Each role has its own home, so each is guarded and mirrored on its own and
# one role failing does not hide the others.
#
# A mirror at the top level of claude-home/ from before roles existed is left
# where it is: it is history, and nothing here deletes it.
run() {
  [ -d "${SRC}" ] || { log error missing_source "path=${SRC}"; return 1; }
  require_dest

  local dir role failed=()
  for dir in "${SRC}"/*/; do
    [ -d "${dir}" ] || continue
    role="$(basename "${dir}")"
    if ! { guard "${SRC}/${role}" "/tmp/guard-dest/${role}" "${role}" \
           && mirror_role "${role}"; }; then
      failed+=("${role}")
    fi
  done

  if [ "${#failed[@]}" -gt 0 ]; then
    warn_set "The transcripts job failed for some roles" \
      "Not mirrored: ${failed[*]}. Nothing was sent for those roles." \
      "./aiwr logs ${STACK_NAME:-<stack>} backup"
    exit 1
  fi
  warn_clear
}

run
