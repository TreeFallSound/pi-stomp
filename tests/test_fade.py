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
import numpy as np
import pygame
import pytest

from common.color import ACCENT_CATEGORY_COLORS, ACCENT_UNKNOWN_COLOR
from uilib.coverage import lightness
from uilib.glyphs.fade import fade_color, render_fade
from uilib.parameterdialog import _TINT_LIGHTNESS, _YELLOW_TINT_LIGHTNESS, _see_through, _tint


def _pixels(surface: pygame.Surface) -> np.ndarray:
    return pygame.surfarray.array3d(surface).transpose(1, 0, 2)


def test_fade_uses_only_colours_the_lcd_has():
    pixels = _pixels(render_fade(288, 149, (40.0, 28.0, 36.0)))
    assert not (pixels % (8, 4, 8)).any()


def test_fade_gives_off_the_light_of_a_smooth_one():
    peak = (40.0, 28.0, 36.0)
    light = (_pixels(render_fade(288, 149, peak)).astype(float) ** 2).mean(axis=1)
    smooth = (np.array(peak) * np.linspace(1, 0, 149)[:, None] ** 1.6) ** 2
    np.testing.assert_allclose(light, smooth, atol=12)


def test_fade_ends_in_black():
    assert not _pixels(render_fade(288, 149, (40.0, 28.0, 36.0)))[-1].any()


@pytest.mark.parametrize("accent", [*ACCENT_CATEGORY_COLORS.values(), ACCENT_UNKNOWN_COLOR])
def test_every_plugin_colour_is_bright_enough_and_tints_alike(accent):
    assert lightness(accent) >= 0.55
    yellow = accent in (ACCENT_CATEGORY_COLORS["NAM"], ACCENT_CATEGORY_COLORS["Filter"])
    expected = _YELLOW_TINT_LIGHTNESS if yellow else _TINT_LIGHTNESS
    assert lightness(_tint(accent)) == pytest.approx(expected, abs=1e-3)


def test_fade_color_is_what_the_fade_gives_off():
    peak = (40.0, 28.0, 36.0)
    row = _pixels(render_fade(288, 149, peak))[42].astype(float)
    np.testing.assert_allclose(np.sqrt((row**2).mean(axis=0)), fade_color(149, peak, 42), atol=1.5)


def test_see_through_white_takes_on_its_ground():
    assert _see_through((150, 150, 160), (0, 0, 0)) == (150, 150, 160)
    assert _see_through((102, 102, 102), (50, 0, 0)) == (132, 102, 102)
