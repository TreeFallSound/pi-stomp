#!/usr/bin/env sh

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

# Launch the pi-stomp emulator.

# Optional first argument: v2 / v3 (default: v3)
_version="${1:-v3}"
case "$_version" in
    v2|v3) [ $# -eq 0 ] || shift ;;
    *) _version="v3" ;;
esac

# Probe by compiling: macOS has a cc that only offers to install the real one.
if ! command -v make >/dev/null ||
    ! echo '#include <jack/jack.h>' | cc $(pkg-config --cflags jack 2>/dev/null) -E -x c - >/dev/null 2>&1; then
    echo "ERROR: the emulator needs a C compiler, make and the JACK headers." >&2
    if [ "$(uname -s)" = "Darwin" ]; then
        cat >&2 <<'EOF'
Install Homebrew from https://brew.sh, which sets up the compiler (you don't need the Xcode app), then run:

    brew install jack pkgconf
EOF
    else
        cat >&2 <<'EOF'
Packages on Debian and Ubuntu: build-essential, pkg-config, libjack-jackd2-dev.
Other distros have the same under similar names.
EOF
    fi
    exit 1
fi

make -s -C pistomp/native emulator || exit 1

# MOD Desktop runs its own JACK server named "mod-desktop" rather than the
# system default. JACK2's C library reads JACK_DEFAULT_SERVER automatically,
# so this covers both the tuner and the NAM capture client with no code changes.
export JACK_DEFAULT_SERVER="${JACK_DEFAULT_SERVER:-mod-desktop}"

# A JACK client must speak the server's protocol version, and a system JACK can differ
# from the one MOD Desktop bundles. Use the library beside the jackd that is running.
if [ "$(uname -s)" = "Darwin" ] && [ "$JACK_DEFAULT_SERVER" = "mod-desktop" ]; then
    _jackd="$(ps -axo comm= | grep '/MOD Desktop\.app/Contents/MacOS/jackd$' | head -n 1)"
    if [ -n "$_jackd" ]; then
        _jack_lib="$HOME/.pistomp_emulator/lib"
        mkdir -p "$_jack_lib"
        # python-jack loads the first name; C programs link to either of the others.
        for _name in libjack.dylib libjack.0.dylib libjack.0.1.0.dylib; do
            ln -sf "${_jackd%/*}/libjack.0.dylib" "$_jack_lib/$_name"
        done
        export DYLD_LIBRARY_PATH="$_jack_lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
    fi
fi

# pygame runs in headless mode by default; set an appropriate video driver
# for the current platform so we can see the emulator.
case "$(uname -s)" in
    Darwin) export SDL_VIDEODRIVER="cocoa" ;;
    Linux)  export SDL_VIDEODRIVER="x11" ;;
    *)      export SDL_VIDEODRIVER="windib" ;;
esac

exec uv run python3 modalapistomp.py --host "emulator_${_version}" "$@"
