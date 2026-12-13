# shellcheck shell=bash
# Appended to /etc/bash.bashrc. A claude started from a root shell (Portainer
# console, docker compose exec) rewrites /config/.claude.json as root, and the
# claude user then cannot read it, which loses every Remote Control session at
# the next restart. In root interactive shells, claude and codex re-run as the
# claude user instead. `command claude` runs it as root on purpose.
if [ "$(id -u)" = 0 ]; then
  echo "Root shell. claude and codex run as the claude user here; make shell opens a claude shell." >&2

  _run_as_claude() {
    local name=$1 fallback=$2 bin
    shift 2
    bin=$(type -P "$name")
    if [ -z "$bin" ] && [ -n "$fallback" ] && [ -x "$fallback" ]; then
      bin=$fallback
    fi
    if [ -z "$bin" ]; then
      echo "$name: not installed" >&2
      return 127
    fi
    # runuser -u keeps the caller's environment and directory. After `su -`
    # these are /root, which the claude user cannot use.
    (
      runuser -u claude -- test -x "$PWD" || cd /home/claude || exit 1
      exec runuser -u claude -- env HOME=/home/claude USER=claude LOGNAME=claude "$bin" "$@"
    )
  }

  claude() { _run_as_claude claude /home/claude/.local/bin/claude "$@"; }
  codex() { _run_as_claude codex "" "$@"; }
fi
