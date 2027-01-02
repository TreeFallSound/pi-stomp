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

import logging
import os
import select
import socket
import threading

import pygame

from uilib import PanelStack


class LcdCapture:
    SOCKET_PATH = "/tmp/pistomp-lcd.sock"
    CHECK_TICKS = 100

    def __init__(self, pstack: PanelStack):
        self._pstack = pstack
        self._sender: _FrameSender | None = None
        self._ticks = 0

    def poll(self) -> None:
        if self._sender is not None:
            if not self._sender.is_alive():
                self._pstack.set_capture_callback(None)
                self._sender = None
                logging.info("LCD capture disabled")
            return
        self._ticks += 1
        if self._ticks % self.CHECK_TICKS == 0 and os.path.exists(self.SOCKET_PATH):
            self._connect()

    def _connect(self) -> None:
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError:
            return
        try:
            sock.setblocking(False)  # connect() waits if the recorder isn't accepting
            sock.connect(self.SOCKET_PATH)
            sock.setblocking(True)
            sender = _FrameSender(sock)
            sender.start()
        except (OSError, RuntimeError):
            sock.close()
            return
        self._sender = sender
        self._pstack.set_capture_callback(sender.send)
        logging.info("LCD capture connected")
        self._pstack.refresh()  # the recorder needs a frame even if nothing changes


class _FrameSender(threading.Thread):
    """Only the sender may wait for the recorder. Keep at most one frame pending."""

    def __init__(self, sock: socket.socket):
        super().__init__(name="lcd-capture", daemon=True)
        self._sock = sock
        self._frame = b""
        self._ready = threading.Event()

    def send(self, image: pygame.Surface) -> None:
        self._frame = image.get_buffer().raw
        self._ready.set()

    def run(self) -> None:
        with self._sock:
            try:
                while True:
                    while not self._ready.wait(1.0):
                        # The recorder never writes, so readability means it hung up.
                        if select.select([self._sock], [], [], 0)[0]:
                            return
                    self._ready.clear()
                    self._sock.sendall(self._frame)
            except OSError:
                pass
