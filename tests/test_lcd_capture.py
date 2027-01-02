import select
import threading
import time
import uuid

import pytest

from pistomp.lcd_capture import LcdCapture
from uilib import PanelStack
from util import record_lcd


@pytest.fixture
def capture(fake_lcd, monkeypatch):
    # AF_UNIX sun_path is 104 bytes on macOS; pytest tmp_path overruns it.
    path = f"/tmp/pistomp-lcd-test-{uuid.uuid4().hex}.sock"
    monkeypatch.setattr(LcdCapture, "SOCKET_PATH", path)
    monkeypatch.setattr(LcdCapture, "CHECK_TICKS", 1)
    pstack = PanelStack(fake_lcd)
    try:
        with record_lcd.bind_capture_socket(path) as server:
            server.settimeout(5)
            yield LcdCapture(pstack), pstack, server
    finally:
        record_lcd.unlink_socket(path)


def test_record_again_after_an_idle_disconnect(capture):
    lcd_capture, pstack, server = capture
    lcd_capture.poll()  # Socket exists, but no recorder is listening yet.
    server.listen(1)
    for color in ((255, 0, 0), (0, 0, 255)):
        pstack.set_background(color)
        deadline = time.monotonic() + 5
        while not select.select([server], [], [], 0.01)[0]:
            assert time.monotonic() < deadline
            lcd_capture.poll()
        with server.accept()[0] as conn:
            conn.settimeout(5)
            assert record_lcd.recv_frame(conn)[:3] == bytes(reversed(color))


def test_stalled_recorder_skips_to_latest_screen_without_blocking_paint(capture):
    lcd_capture, pstack, server = capture
    server.listen(1)
    lcd_capture.poll()
    with server.accept()[0] as conn:
        conn.settimeout(5)
        record_lcd.recv_frame(conn)
        painted = threading.Event()
        last_red = 32  # More frames than fit in the socket buffers.

        def paint():
            for red in range(1, last_red + 1):
                pstack.set_background((red, 0, 0))
                pstack.refresh()
            painted.set()

        threading.Thread(target=paint, daemon=True).start()
        assert painted.wait(5), "painting blocked while the recorder wasn't reading"
        assert any(record_lcd.recv_frame(conn)[2] == last_red for _ in range(last_red - 1))
