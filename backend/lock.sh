#!/usr/bin/env sh
# Regenerates the hash-pinned lock files from pyproject.toml, for the platform the
# images run on (Linux, Python 3.13). Run after changing a dependency:
#   docker run --rm -v "$PWD/backend:/app" -w /app python:3.13-slim sh lock.sh
set -eu
pip install --quiet --root-user-action=ignore "uv==0.13.17"
for target in runtime dev; do
    extra=""; out=requirements.lock
    [ "$target" = dev ] && { extra="--extra dev"; out=requirements-dev.lock; }
    # shellcheck disable=SC2086  # $extra is empty or two words on purpose
    uv pip compile pyproject.toml $extra --python-version 3.13 --python-platform linux \
        --generate-hashes --quiet --output-file "$out" \
        --custom-compile-command "backend/lock.sh"
done
