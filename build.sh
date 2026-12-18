#!/bin/bash
# Build the pi-stomp .deb for arm64 Debian Trixie. pi-gen-pistomp runs this
# from its scripts/build-deb.sh, with this repo checked out at debpkgs/pi-stomp.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
source "${ROOT_DIR}/scripts/build-common.sh"

PKG="pi-stomp"
SUBMODULE="debpkgs/${PKG}"
BUILD_DIR="${WORKDIR}/${PKG}-build"

mkdir -p "${WORKDIR}"
rm -rf "${BUILD_DIR}"
cp -a "${SCRIPT_DIR}" "${BUILD_DIR}"
rm -rf "${BUILD_DIR}/.git"

# The .deb ships .git-meta/ in place of .git, so util/expand-git.sh can seed
# a real repo on the device. The pin's URL and tracked branch come from the
# superproject's .gitmodules.
META_DIR="${BUILD_DIR}/.git-meta"
mkdir -p "${META_DIR}"
git config -f "${ROOT_DIR}/.gitmodules" "submodule.${SUBMODULE}.url" > "${META_DIR}/origin-url" \
    || echo "https://github.com/TreeFallSound/pi-stomp.git" > "${META_DIR}/origin-url"
git config -f "${ROOT_DIR}/.gitmodules" "submodule.${SUBMODULE}.branch" > "${META_DIR}/branch" \
    || echo "main" > "${META_DIR}/branch"
# In a container, a worktree's .git can point at a host path git can't follow.
# expand-git.sh falls back to the branch tip without a built-sha.
if ! git -C "${SCRIPT_DIR}" rev-parse HEAD > "${META_DIR}/built-sha" 2>/dev/null; then
    rm -f "${META_DIR}/built-sha"
    echo "WARNING: cannot read ${SUBMODULE}'s commit; shipping .git-meta without built-sha" >&2
fi

cd "${BUILD_DIR}"
dpkg-buildpackage -b -us -uc
move_to_cache "${WORKDIR}"
