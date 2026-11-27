#!/bin/sh
set -eu

log() { printf 'level=%s event=%s %s\n' "$1" "$2" "${3:-}" >&2; }
die() { log error "$1" "${2:-}"; exit 1; }

PASSWORD_FILE=/run/secrets/smb_password
[ -s "${PASSWORD_FILE}" ] || die missing_password \
  "${PASSWORD_FILE} is empty or absent. Run: ./aiwr init"

[ -n "${SMB_USER:-}" ] || die missing_user "SMB_USER is not set"
[ -n "${AIWR_SHARES:-}" ] || die missing_shares "AIWR_SHARES is not set"

# The login's own uid does not matter: every share forces its own user, which
# takes effect after authentication.
if ! getent passwd "${SMB_USER}" >/dev/null 2>&1; then
  useradd -M -N -s /usr/sbin/nologin "${SMB_USER}"
fi

# AIWR_SHARES is "name:uid:gid ..." and smb.conf forces aiwr-<name> on each
# share, so each of those users must exist. -o permits a duplicate id, which
# is what happens when a gid collides with, say, `users`.
share_names=""
# Word splitting is the point: entries are space-separated.
# shellcheck disable=SC2086
for entry in ${AIWR_SHARES}; do
  name="${entry%%:*}"
  rest="${entry#*:}"
  uid="${rest%%:*}"
  gid="${rest#*:}"
  [ -d "/shares/${name}" ] || die missing_share "/shares/${name} is not mounted"
  if ! getent group "aiwr-${name}" >/dev/null 2>&1; then
    groupadd -o -g "${gid}" "aiwr-${name}"
  fi
  if ! getent passwd "aiwr-${name}" >/dev/null 2>&1; then
    useradd -o -u "${uid}" -g "${gid}" -M -d "/shares/${name}" \
            -s /usr/sbin/nologin "aiwr-${name}"
  fi
  share_names="${share_names} ${name}"
done

# The passdb lives in tmpfs and is rebuilt from the environment on every
# boot. Rotating the password is a redeploy, and no credential file survives.
mkdir -p /var/lib/samba/private /run/samba /var/log/samba
password="$(cat "${PASSWORD_FILE}")"
printf '%s\n%s\n' "${password}" "${password}" \
  | smbpasswd -a -s "${SMB_USER}" >/dev/null \
  || die passdb "could not set the SMB password for ${SMB_USER}"
smbpasswd -e "${SMB_USER}" >/dev/null 2>&1 || true

# Refuse to start on a bad config rather than serving a half-broken share.
if ! testparm -s /etc/samba/smb.conf >/dev/null 2>/tmp/testparm.err; then
  cat /tmp/testparm.err >&2
  die bad_config "testparm rejected smb.conf"
fi

# vfs_fruit missing would only show up later as strange macOS behaviour.
# shellcheck disable=SC2086
for name in ${share_names}; do
  if ! testparm -s --parameter-name='vfs objects' \
        --section-name="${name}" /etc/samba/smb.conf 2>/dev/null \
        | grep -q fruit; then
    die missing_fruit "vfs_fruit is not loaded for share ${name}; is samba-vfs-modules installed?"
  fi
done

log info start "shares=${share_names# } user=${SMB_USER}"
exec smbd --foreground --no-process-group --debug-stdout
