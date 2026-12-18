#!/usr/bin/env bash
# Run the tests on a Linux Docker host: in the Python image the Dockerfile builds the
# watcher from, and in each IMAGE given.
#
# Usage: scripts/test-on-linux.sh USER@HOST [IMAGE...]
#
# Each image gets a throwaway container that installs a copy of this tree and runs pytest
# as the host's user. An image the host had to pull is removed again. Exits 1 when the
# tests fail in any image.
set -Eeuo pipefail

target="${1:?usage: scripts/test-on-linux.sh USER@HOST [IMAGE...]}"
shift
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

base="$(sed -n 's/^FROM \(.*\) AS base$/\1/p' "${repo}/Dockerfile")"
if [[ -z "${base}" ]]; then
    echo "test-on-linux: the Dockerfile names no base image" >&2
    exit 1
fi
images=("${base}" "$@")

tree="$(ssh "${target}" 'mktemp -d /tmp/culm-tests.XXXXXX')"
if [[ "${tree}" != /tmp/culm-tests.* ]]; then
    echo "test-on-linux: no directory for the tree on ${target}: ${tree}" >&2
    exit 1
fi
# shellcheck disable=SC2029  # the directory is expanded on this side on purpose
trap 'ssh "${target}" "rm -rf ${tree}"' EXIT

# The tracked files and the new ones git does not ignore, less those deleted from the
# working tree.
# shellcheck disable=SC2029  # the directory is expanded on this side on purpose
(
    cd "${repo}"
    git ls-files -z --cached --others --exclude-standard \
        | while IFS= read -r -d '' file; do
            if [[ -e "${file}" ]]; then
                printf '%s\0' "${file}"
            fi
        done \
        | COPYFILE_DISABLE=1 tar --no-xattrs --null -T - -czf -
) | ssh "${target}" "tar -xzf - -C ${tree}"

failed=0
for image in "${images[@]}"; do
    echo "test-on-linux: ${image}"
    # shellcheck disable=SC2029  # the image and the directory are expanded on this side
    if ! ssh "${target}" "IMAGE=$(printf '%q' "${image}") TREE=${tree} bash -s" <<'REMOTE'
set -Eeuo pipefail
pulled=0
if ! docker image inspect "${IMAGE}" > /dev/null 2>&1; then
    pulled=1
fi
status=0
# The tree is mounted read-only and copied, so the install and the tests write nothing
# on the host. The host's user has no passwd entry in the image, so HOME is set.
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "${TREE}:/src:ro" "${IMAGE}" sh -c '
    cp -r /src /tmp/tree && cd /tmp/tree \
    && python -m venv /tmp/venv \
    && /tmp/venv/bin/pip install --quiet --disable-pip-version-check -e ".[dev]" \
    && /tmp/venv/bin/python --version \
    && /tmp/venv/bin/python -m pytest -rs' < /dev/null || status=$?
if [[ "${pulled}" == 1 ]]; then
    docker rmi "${IMAGE}" > /dev/null 2>&1 || true
fi
exit "${status}"
REMOTE
    then
        failed=1
    fi
done
if [[ "${failed}" == 1 ]]; then
    echo "test-on-linux: the tests failed in at least one image" >&2
fi
exit "${failed}"
