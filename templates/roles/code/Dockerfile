# This role's toolchains go here: compilers, language runtimes, CLIs. It
# builds FROM the stack's base Claude image, which `make up` builds first.
#
# Never COPY or pass a secret in here. Secrets reach the container at
# runtime, as compose secrets.
#
# End as root: if you switch to `USER claude` for a step, switch back with
# `USER root` after it. The entrypoint needs root to apply the role's
# CLAUDE.md and settings.json, and refuses to start without it. It drops to
# the claude user itself.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
