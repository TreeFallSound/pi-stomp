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

"""Base class for pi-stomp audio subprocess clients.

Manages a single subprocess (a Python module unless _command names a program in pistomp/native) backed by shared memory for
high-frequency telemetry (RT→main) and a stdin pipe for low-frequency control
(main→subprocess).
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
from pathlib import Path
from multiprocessing.shared_memory import SharedMemory

# Root of the pi-stomp source tree (two levels up from pistomp/process_client.py).
# Passed as PYTHONPATH to subprocesses so they load from the source tree like the
# main process does (which gets it via sys.path[0] from the script invocation).
_SRC_ROOT = str(Path(__file__).resolve().parents[1])


def attach_shm(name: str) -> SharedMemory:
    """Attach to a SHM segment created by the parent's ``AudioProcessClient``.

    ``SharedMemory.__init__`` registers with *this process's own*
    resource_tracker even in attach mode, but only the parent (which alone
    calls ``unlink()`` in ``_terminate()``) owns cleanup. Left registered, the
    subprocess's tracker treats the segment as leaked and races the parent to
    unlink it at exit (https://bugs.python.org/issue38119) — so drop it here.
    """
    from multiprocessing import resource_tracker

    shm = SharedMemory(name=name, create=False)
    resource_tracker.unregister(shm._name, "shared_memory")  # pyright: ignore[reportPrivateUsage]
    return shm


class AudioProcessClient:
    """Spawn, communicate with, and kill an audio subprocess.

    Subclasses declare:
        _module     : str                      e.g. "pistomp.nam"
        _frame_type : type[ctypes.Structure]   SHM layout, or None for no telemetry
    """

    _module: str
    _frame_type: type[ctypes.Structure] | None = None

    def __init__(self) -> None:
        self._proc: subprocess.Popen[bytes] | None = None
        self._shm: SharedMemory | None = None
        self._frame: ctypes.Structure | None = None

    def _command(self) -> list[str]:
        return [sys.executable, "-m", self._module]

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def _spawn(self, *extra_args: str) -> None:
        args = list(extra_args)
        if self._frame_type is not None:
            shm = SharedMemory(create=True, size=max(ctypes.sizeof(self._frame_type), 1))
            self._shm = shm
            assert shm.buf is not None and shm.name is not None
            self._frame = self._frame_type.from_buffer(shm.buf)
            args.insert(0, shm.name)
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (_SRC_ROOT + ":" + existing) if existing else _SRC_ROOT
        try:
            self._proc = subprocess.Popen([*self._command(), *args], stdin=subprocess.PIPE, env=env)
        except OSError:
            self._release_shm()
            raise

    def _terminate(self, timeout: float = 3.0) -> int | None:
        """Send stop, wait, escalate to SIGTERM then SIGKILL. Returns exit code."""
        proc = self._proc
        if proc is None:
            return None
        if proc.stdin:
            try:
                proc.stdin.write(b"stop\n")
                proc.stdin.flush()
            except OSError:
                pass
            # A failed flush leaves the line buffered; close anyway, or GC retries it.
            try:
                proc.stdin.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        rc = proc.returncode
        self._proc = None
        self._release_shm()
        return rc

    def _send(self, line: str) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            return
        try:
            proc.stdin.write(f"{line}\n".encode())
            proc.stdin.flush()
        except OSError:
            pass

    def _release_shm(self) -> None:
        self._frame = None
        if self._shm is not None:
            try:
                self._shm.close()
                self._shm.unlink()
            except Exception:
                pass
            self._shm = None

    def poll(self) -> int | None:
        """Return subprocess exit code, or None if still running."""
        if self._proc is None:
            return None
        return self._proc.poll()

    def wait(self, timeout: float | None = None) -> bool:
        """Block until subprocess exits. Returns True if it exited."""
        if self._proc is None:
            return True
        try:
            self._proc.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False
