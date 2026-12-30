"""NAM Capture on v2, where NAV is the only encoder: Out2 is edited through its dialog."""

from __future__ import annotations

import pytest

from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click, nav_step
from tests.v3.test_nam_panel import FakeEngine, mount
from uilib.parameterdialog import Parameterdialog


@pytest.fixture(autouse=True)
def _sweep(monkeypatch):
    monkeypatch.setattr("pistomp.nam.panel.wav_duration", lambda _: 190.0)


def test_nav_edits_out2(v2_system: SystemFixture, snapshot):
    handler = v2_system.handler
    engine = FakeEngine()
    mount(v2_system, engine)
    nav_step(handler, 2)  # wraps past Name to the dial
    handler.poll_lcd_updates()
    snapshot("dial_selected")

    nav_click(handler)
    handler.poll_lcd_updates()
    assert isinstance(handler.lcd.pstack.current, Parameterdialog)
    nav_step(handler, -8)
    nav_click(handler)
    handler.poll_lcd_updates()
    snapshot("dialog_closed")
    assert engine.out2 is not None and engine.out2 < -5.0
