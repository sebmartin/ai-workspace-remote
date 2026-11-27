# This role's toolchains go here: compilers, language runtimes, CLIs. It
# builds FROM the stack's base image, which aiwr builds first.
#
# Never COPY or pass a secret in here. Secrets reach the container at runtime,
# as compose secrets.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
