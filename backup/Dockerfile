# Commits the workspace to a git repo on the mounted backup storage, copies
# the session transcripts alongside it, and keeps both repos healthy.
#
# The storage is whatever the OS mounted. Docker bind-mounts it at /backup and
# this container writes to it as an ordinary directory.

FROM alpine:3.21

# supercronic rather than busybox crond: it logs each job's output to its own
# stdout with the job name and exit code, inherits the container environment,
# and runs as a non-root uid without needing a passwd entry.
#
# The checksums are GitHub's published asset digests for v0.2.49. TARGETARCH
# is set by BuildKit to the platform being built, so the same Dockerfile builds
# on an arm64 Mac and an amd64 server.
ARG SUPERCRONIC_VERSION=v0.2.49
ARG TARGETARCH

RUN apk add --no-cache \
      bash \
      coreutils \
      curl \
      git \
      rsync \
      tzdata

RUN case "${TARGETARCH}" in \
      amd64) sha=a53ae236602c7338aba3fbaff40bda6300eae3b9fedb8261eb06cfe3724430c1 ;; \
      arm64) sha=02aa0cb229ba09050cba6638059dadb9eedc2276632ea43d6a57a2f8c1629dd5 ;; \
      *) echo "unsupported TARGETARCH '${TARGETARCH}': supercronic is pinned for amd64 and arm64" >&2; exit 1 ;; \
    esac \
 && f="supercronic-linux-${TARGETARCH}" \
 && curl -fsSLO "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/${f}" \
 && echo "${sha}  ${f}" | sha256sum -c - \
 && chmod +x "${f}" \
 && mv "${f}" /usr/local/bin/supercronic

# Set here, not in the entrypoint: `docker compose exec` inherits the image
# environment, not PID 1's, so a manually invoked job would otherwise have no
# git identity and no writable HOME.
ENV HOME=/tmp \
    GIT_CONFIG_GLOBAL=/tmp/gitconfig

COPY --chmod=755 entrypoint.sh /opt/aiwr/entrypoint.sh
COPY --chmod=755 scripts/ /opt/aiwr/

ENTRYPOINT ["/opt/aiwr/entrypoint.sh"]
