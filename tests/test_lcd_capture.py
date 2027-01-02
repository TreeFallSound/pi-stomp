import os
import socket
import threading
import time
import uuid
from collections.abc import Callable

import pytest

from pistomp.lcd_capture import LcdCapture
from uilib import PanelStack

FRAME_SIZE = 320 * 240 * 4


@pytest.fixture
def capture(fake_lcd, monkeypatch):
    # AF_UNIX sun_path is 104 bytes on macOS; pytest tmp_path overruns it.
    path = f"/tmp/pistomp-lcd-test-{uuid.uuid4().hex}.sock"
    monkeypatch.setattr(LcdCapture, "SOCKET_PATH", path)
    monkeypatch.setattr(LcdCapture, "CHECK_TICKS", 1)
    pstack = PanelStack(fake_lcd)
    yield LcdCapture(pstack), pstack
    if os.path.exists(path):
        os.remove(path)


def _listen() -> socket.socket:
    if os.path.exists(LcdCapture.SOCKET_PATH):
        os.remove(LcdCapture.SOCKET_PATH)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.settimeout(5)
    server.bind(LcdCapture.SOCKET_PATH)
    server.listen(1)
    return server


def _frame(conn: socket.socket) -> bytes:
    conn.settimeout(5)
    data = b""
    while len(data) < FRAME_SIZE:
        chunk = conn.recv(FRAME_SIZE - len(data))
        assert chunk, "hung up mid-frame"
        data += chunk
    return data


def _wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def _paint(pstack: PanelStack, color: tuple[int, int, int]) -> bytes:
    assert pstack.surface is not None and pstack.capture_callback is not None
    pstack.surface.fill(color)
    pstack.capture_callback(pstack.surface)
    return pstack.surface.get_buffer().raw


def test_recorder_gets_the_screen_then_each_change(capture):
    lcd_capture, pstack = capture
    for _ in range(2):  # a second recording works after the first hangs up
        with _listen() as server:
            lcd_capture.poll()
            with server.accept()[0] as conn:
                _frame(conn)
                assert _frame_after(conn, pstack, (255, 0, 0))
                assert _frame_after(conn, pstack, (0, 0, 255))
        os.remove(LcdCapture.SOCKET_PATH)

        def _released() -> bool:
            lcd_capture.poll()
            return pstack.capture_callback is None

        _wait_until(_released)


def _frame_after(conn: socket.socket, pstack: PanelStack, color: tuple[int, int, int]) -> bool:
    return _paint(pstack, color) == _frame(conn)


def test_stalled_recorder_does_not_hold_up_the_ui(capture):
    lcd_capture, pstack = capture
    with _listen() as server:
        lcd_capture.poll()
        with server.accept()[0]:
            painting = threading.Thread(
                target=lambda: [_paint(pstack, (i, 0, 0)) for i in range(50)], daemon=True
            )
            painting.start()
            painting.join(4)
            assert not painting.is_alive()


def test_dead_recorders_socket_is_ignored(capture):
    lcd_capture, pstack = capture
    _listen().close()
    lcd_capture.poll()
    assert pstack.capture_callback is None
