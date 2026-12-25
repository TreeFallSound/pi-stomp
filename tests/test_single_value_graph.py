"""Fixed-width graph coverage and incremental repaint regressions."""

import pygame
import pytest

from uilib.glyphs.parameter_graph import BAR_WIDTH, render_parameter_bars


def test_linear_bars_match_original_pixel_geometry():
    count = 60
    color = (100, 100, 240)
    actual = render_parameter_bars(count, None, color)
    expected = pygame.Surface((count * BAR_WIDTH, count + 1), pygame.SRCALPHA)
    for i in range(count):
        pygame.draw.rect(expected, color, (i * BAR_WIDTH, count - i - 1, BAR_WIDTH, i + 1), 1)
    assert pygame.image.tobytes(actual, "RGBA") == pygame.image.tobytes(expected, "RGBA")
    assert render_parameter_bars(count, None, color) is actual


@pytest.mark.parametrize("count", [55, 58, 60])
def test_log_bars_have_uniform_width_and_coverage_alpha(count):
    color = (100, 100, 240)
    surface = render_parameter_bars(count, 800 / 30, color)
    assert surface.get_width() == count * BAR_WIDTH
    fractions = []
    for i in range(count):
        x = i * BAR_WIDTH
        occupied = [y for y in range(count + 1) if surface.get_at((x, y)).a]
        assert occupied
        top = occupied[0]
        assert all(surface.get_at((x + dx, top)).a == surface.get_at((x, top)).a for dx in range(BAR_WIDTH))
        pixel = surface.get_at((x, top))
        if 0 < pixel.a < 255:
            assert tuple(pixel)[:3] == color
            fractions.append(pixel.a)
    assert fractions
