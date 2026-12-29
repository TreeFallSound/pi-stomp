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


def test_bypass_paints_the_button_then_the_rest_at_once(v3_system: SystemFixture, fake_lcd) -> None:
    window = _open_window(v3_system, _plugin("/u/NAM Models/Root.nam"))
    v3_system.handler.poll_lcd_updates()
    pushed = len(fake_lcd.frames)
    window._on_toggle_bypass()
    v3_system.handler.poll_lcd_updates()
    tile, button, rest = fake_lcd.frames[pushed:]

    footer = window.box.y0 + window.content_box.y1
    above = (0, 0, 320, footer)
    assert pygame.image.tobytes(button, "RGB") != pygame.image.tobytes(tile, "RGB")
    assert pygame.image.tobytes(button.subsurface(above), "RGB") == pygame.image.tobytes(tile.subsurface(above), "RGB")
    assert pygame.image.tobytes(rest, "RGB") != pygame.image.tobytes(button, "RGB")


def test_one_edit_is_pushed_before_the_next_tick(v3_system: SystemFixture, fake_lcd) -> None:
    window = _open_window(v3_system, _plugin("/u/NAM Models/Root.nam"))
    v3_system.handler.poll_lcd_updates()
    pushed = len(fake_lcd.frames)
    window._slot_widgets[0].on_encoder_rotation(3)
    assert len(fake_lcd.frames) == pushed + 1
    v3_system.handler.poll_lcd_updates()
    assert len(fake_lcd.frames) == pushed + 1
