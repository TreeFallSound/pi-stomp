"""A parameter window redraws only what moved, which must look the same as redrawing everything."""

from __future__ import annotations

import pygame

from common.parameter import Parameter, Symbol
from tests.types import SystemFixture
from tests.v3.test_file_picker import MODEL, _open_window, _plugin


def test_updates_match_a_full_redraw(v3_system: SystemFixture, fake_lcd) -> None:
    plugin = _plugin("/u/NAM Models/Root.nam")
    for name in ("low", "mid", "high"):
        plugin.parameters[Symbol(name)] = Parameter({"symbol": name, "name": name}, 0.5, None, "nam")
    window = _open_window(v3_system, plugin)
    window.sel_widget(window._list_rows[1])

    def screen() -> bytes:
        v3_system.handler.poll_lcd_updates()
        fake_lcd.flush()
        return pygame.image.tobytes(fake_lcd.frames[-1], "RGB")

    before = screen()
    for change, messages in {
        "one row": ["param_set /graph/nam low 0.9"],
        "two rows": ["param_set /graph/nam mid 0.1", "param_set /graph/nam high 0.8"],
        "a dial": ["param_set /graph/nam input_level 0.2"],
        "the file": [f"patch_set /graph/nam 1 {MODEL} p /u/NAM Models/Spark.nam"],
        "bypass": ["param_set /graph/nam :bypass 1.0"],
    }.items():
        for message in messages:
            v3_system.ws_bridge.inject(message)
        v3_system.handler.poll_ws_messages()
        updated = screen()
        assert updated != before, change

        for widget in (*window._list_rows, *window._slot_widgets, *window._file_rows, window._btn_bypass):
            assert widget is not None
            widget.refresh()
        before = screen()
        assert before == updated, change
