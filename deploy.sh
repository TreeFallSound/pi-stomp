#!/usr/bin/env bash

# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

# Deploy pi-stomp source to the device via rsync and restart the service.
# Override PISTOMP_HOST / PISTOMP_USER if your device differs from the default.
set -euo pipefail

HOST="${PISTOMP_HOST:-pistomp.local}"
USER="${PISTOMP_USER:-pistomp}"
TARGET="${USER}@${HOST}"
REMOTE_DIR="/home/pistomp/pi-stomp"

echo "==> Deploying to ${TARGET}"

# The pedal's JACK clients can stay only if they were built from the source we send.
NATIVE_SUM="$(cat pistomp/native/Makefile pistomp/native/*.[ch] | cksum)"
NATIVE="$(ssh "${TARGET}" "if command -v make >/dev/null && command -v cc >/dev/null &&
    command -v pkg-config >/dev/null && [ -e /usr/include/stdio.h ]; then echo build
elif [ -d ${REMOTE_DIR}/pistomp/native/bin ] &&
    [ \"\$(cat ${REMOTE_DIR}/pistomp/native/Makefile ${REMOTE_DIR}/pistomp/native/*.[ch] | cksum)\" = '${NATIVE_SUM}' ]; then echo keep
else echo install
fi")"
if [ "${NATIVE}" = install ]; then
    echo "==> Installing a C compiler on the device (first deploy only, about 40 MB)"
    if ! ssh "${TARGET}" "sudo apt-get update -qq &&
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends make gcc libc6-dev pkg-config"; then
        echo "ERROR: could not install a C compiler on the device. Is it online?"
        echo "You can install a .deb of this tree instead. Nothing was deployed."
        exit 1
    fi
    NATIVE=build
fi

# Exact versions from uv.lock. Pins the device already has need no network.
REQS="$(uv export -q --locked --no-dev --extra hardware --no-emit-project --no-hashes --no-annotate)"
echo "==> Checking Python dependencies"
# --no-deps: the list is complete, and resolving would pull RPi.GPIO in over rpi-lgpio.
# --only-binary: the device can't build source packages.
if ! ssh "${TARGET}" "/opt/pistomp/venvs/pi-stomp/bin/python -m pip install -q --disable-pip-version-check \
    --no-deps --only-binary=:all: -r /dev/stdin" <<<"${REQS}"; then
    echo "ERROR: could not install Python dependencies. Is the device online?"
    echo "You can install a .deb of this tree instead. Nothing was deployed."
    exit 1
fi

rsync -az --delete \
    --exclude='.venv' --exclude='__pycache__' --exclude='*.pyc' \
    --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.coverage' \
    --exclude='.DS_Store' --exclude='.claude' --exclude='.github' \
    --exclude='typings' \
    --exclude='.git' --exclude='.gitignore' --exclude='tests' \
    --exclude='debian' --exclude='build.sh' \
    --exclude='setup' --exclude='*.md' --exclude='*.yml' --exclude='*.yaml' \
    --exclude='*.json' --exclude='*.toml' --exclude='*.lock' \
    --exclude='/pistomp/native/bin' \
    --filter='protect .git-meta' \
    ./ \
    "${TARGET}:${REMOTE_DIR}/"

if [ "${NATIVE}" = build ]; then
    echo "==> Building the JACK clients"
    # Remove them first, so a failed build can't leave old ones running with the new Python.
    ssh "${TARGET}" "rm -rf ${REMOTE_DIR}/pistomp/native/bin && make -C ${REMOTE_DIR}/pistomp/native"
fi

echo "==> Restarting mod-ala-pi-stomp"
ssh "${TARGET}" 'sudo systemctl restart mod-ala-pi-stomp'

echo "==> Service starting, showing logs..."
echo "----------------------------------------"
ssh "${TARGET}" "timeout 2 sudo journalctl -u mod-ala-pi-stomp -f --since '1 second ago' 2>/dev/null || true"
echo "----------------------------------------"

if ssh "${TARGET}" 'sudo systemctl is-active --quiet mod-ala-pi-stomp'; then
    echo "==> Service started successfully."
else
    echo "ERROR: Service failed to start!"
    echo "----------------------------------------"
    echo "Service status:"
    ssh "${TARGET}" 'sudo systemctl status mod-ala-pi-stomp'
    exit 1
fi

echo "==> Done"
