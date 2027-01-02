from __future__ import annotations

import math

import numpy as np
import pygame
import pytest

from common.fonts import font_path
from uilib.arc_dial import ArcDialWidget
from uilib.box import Box
from uilib.config import Config
from uilib.container import ContainerWidget
from uilib.coverage import ink_alpha
from uilib.footer import footer_box
from uilib.glyphs import render_rounded_fill, render_rounded_outline
from uilib.glyphs.arc_ring import ArcRingGlyph
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.bar import paint_bar
from uilib.glyphs.circle import CircleGlyph, RingGlyph
from uilib.glyphs.circle_handle import paint_circle_handle
from uilib.glyphs.tint import tint_mask
from uilib.glyphs.toggle import ToggleGlyph
from uilib.misc import TextHAlign
from uilib.paint import PaintContext
from uilib.panel import RoundedPanel
from uilib.pygame_init import font
from uilib.text import Button, ScrollingText, TextWidget
from uilib.text_raster import draw_run, text_extent
from uilib.widget import Widget

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)


def _opaque(size: tuple[int, int], color: tuple[int, int, int] = BLACK) -> pygame.Surface:
    surface = pygame.Surface(size, depth=32, masks=(0xFF0000, 0xFF00, 0xFF, 0))
    surface.fill(color)
    return surface


def _lit_area(surface: pygame.Surface) -> float:
    """Light given off on black, in fully lit white pixels."""
    screen = _opaque(surface.get_size())
    screen.blit(surface, (0, 0))
    return float(((pygame.surfarray.array3d(screen)[:, :, 0] / 255.0) ** 2).sum())


@pytest.mark.parametrize(
    "ink, ground, hint",
    [
        ((220, 220, 220), BLACK, None),
        ((60, 60, 60), BLACK, None),
        ((255, 200, 40), BLACK, None),
        (BLACK, WHITE, None),
        (BLACK, (120, 120, 120), None),
        (WHITE, (100, 100, 100), (100, 100, 100)),
        ((40, 40, 40), (200, 200, 200), (200, 200, 200)),
    ],
)
def test_blit_mixes_light(ink, ground, hint):
    coverage = np.linspace(0, 1, 256)
    source = pygame.Surface((256, 1), pygame.SRCALPHA)
    source.fill(ink)
    alpha = pygame.surfarray.pixels_alpha(source)
    alpha[:, 0] = ink_alpha(coverage, np.array(ink), None if hint is None else np.array(hint)) * 255 + 0.5
    del alpha
    screen = _opaque((256, 1), ground)
    screen.blit(source, (0, 0))

    over, under = np.square(np.array(ink, float)), np.square(np.array(ground, float))
    expected = np.sqrt(under + (over - under) * coverage[:, None])
    assert np.abs(pygame.surfarray.array3d(screen)[:, 0] - expected).max() <= 2


def test_ink_the_colour_of_its_ground_is_left_alone():
    coverage = np.array([0.0, 0.5, 1.0])
    np.testing.assert_allclose(ink_alpha(coverage, np.array(WHITE), np.array(WHITE)), coverage)


def _arc(share: float) -> pygame.Surface:
    return ArcRingGlyph(18).render(share, WHITE, WHITE)


@pytest.mark.parametrize(
    "surface, area",
    [
        pytest.param(lambda: tint_mask(CircleGlyph(6).render(), WHITE), math.pi * 36, id="disc"),
        pytest.param(lambda: tint_mask(RingGlyph(6).render(), WHITE), 2 * math.pi * 6 * 1.5, id="ring"),
        pytest.param(lambda: render_rounded_fill(40, 24, 8, WHITE), 40 * 24 - (4 - math.pi) * 64, id="rounded fill"),
        pytest.param(
            lambda: render_rounded_outline(40, 24, 8, WHITE, 2),
            40 * 24 - (4 - math.pi) * 64 - (36 * 20 - (4 - math.pi) * 36),
            id="rounded outline",
        ),
        pytest.param(
            lambda: render_rounded_outline(40, 24, 8, WHITE, 1.5),
            40 * 24 - (4 - math.pi) * 64 - (37 * 21 - (4 - math.pi) * 6.5**2),
            id="rounded outline, fractional",
        ),
        pytest.param(lambda: _arc(1.0), 2 * math.pi * 18 * 9 * 300 / 360, id="dial, full"),
        pytest.param(lambda: _arc(0.0), 2 * math.pi * 18 * 9 * 300 / 360, id="dial, empty"),
        pytest.param(lambda: _arc(0.4), 2 * math.pi * 18 * 9 * 300 / 360, id="dial, part"),
    ],
)
def test_shapes_give_off_as_much_light_as_their_area(surface, area):
    assert _lit_area(surface()) == pytest.approx(area, rel=0.04)


@pytest.mark.parametrize("value, colours", [(0.0, {BLUE}), (1.0, {RED}), (0.5, {RED, BLUE})])
def test_a_dial_only_mixes_its_colours_where_they_meet(value, colours):
    ring = ArcRingGlyph(18).render(value, RED, BLUE)
    drawn = pygame.surfarray.array3d(ring)[pygame.surfarray.array_alpha(ring) > 0]
    seen, counts = np.unique(drawn, axis=0, return_counts=True)
    pure = {tuple(int(c) for c in colour) for colour in seen} & {RED, BLUE}
    mixed = sum(int(n) for colour, n in zip(seen, counts) if tuple(colour) not in (RED, BLUE))
    assert pure == colours
    assert mixed <= (20 if value == 0.5 else 0)


def _light(surface: pygame.Surface, ink: tuple[int, int, int], ground: tuple[int, int, int]) -> float:
    """How far ``surface`` moves ``ground`` towards ``ink``, in pixels, by light."""
    screen = _opaque(surface.get_size(), ground)
    screen.blit(surface, (0, 0))
    light = (pygame.surfarray.array3d(screen)[:, :, 0] / 255.0) ** 2
    start, end = (ground[0] / 255) ** 2, (ink[0] / 255) ** 2
    return float(((light - start) / (end - start)).sum())


@pytest.mark.parametrize(
    "ink, ground",
    [
        (WHITE, BLACK),
        (BLACK, WHITE),
        (BLACK, (120, 120, 120)),
        ((48, 48, 48), WHITE),
        ((120, 120, 120), WHITE),
        ((170, 170, 170), WHITE),
        (WHITE, (64, 64, 64)),
    ],
)
@pytest.mark.parametrize("font_name", ["default", "small", "tiny", "arc_label", "default_title"])
def test_text_weighs_what_raw_mixing_made_it_weigh(font_name, ink, ground):
    font = Config().get_font(font_name)
    text = "Neural Amp Modeler"
    raw, _ = font.render(text, ink)
    drawn = pygame.Surface((300, 60), pygame.SRCALPHA)
    draw_run(drawn, (8, 8), text, font, (*ink, 255), ground)
    assert _light(drawn, ink, ground) == pytest.approx(
        _light(raw, ink, ground), rel=0.08
    )


def _shown(widget_type: type[TextWidget], ground: tuple[int, int, int], start: tuple[int, int, int]) -> np.ndarray:
    """``widget_type`` drawn on ``ground``, after a first draw on ``start``."""
    grey = (120, 120, 120)
    panel = ContainerWidget(box=Box(0, 0, 100, 30))
    text = widget_type(box=Box(0, 0, 100, 30), text="v3.0.0", fgnd_color=grey, bkgnd_color=start, parent=panel)
    panel.refresh()
    text.set_background(ground)
    panel.refresh()
    assert panel.surface is not None
    return pygame.surfarray.array3d(panel.surface)


@pytest.mark.parametrize("widget_type", [TextWidget, ScrollingText])
def test_text_edges_follow_the_widgets_background(widget_type):
    font = Config().get_font("default")
    on_white = _opaque((100, 30), WHITE)
    draw_run(on_white, (0, 0), "v3.0.0", font, (120, 120, 120, 255), WHITE)
    expected = np.unique(pygame.surfarray.array3d(on_white))
    for start in (WHITE, BLACK):
        np.testing.assert_array_equal(np.unique(_shown(widget_type, WHITE, start)), expected)


class _Captioned(ContainerWidget):
    """Draws its own text, rather than holding a text widget."""

    def _draw(self, ctx: PaintContext) -> None:
        ctx.draw_text((0, 0), "v3.0.0", (120, 120, 120), Config().get_font("default"))


@pytest.mark.parametrize("route", ["refresh", "scrolling refresh", "parent's repaint"])
def test_a_containers_own_text_is_corrected_for_its_background(route):
    box = Box(0, 0, 100, 30)
    outer = ContainerWidget(box=box)
    inner = _Captioned(box=box, bkgnd_color=WHITE, parent=outer, virtual=route == "scrolling refresh")
    (outer if route == "parent's repaint" else inner).refresh()
    expected = _opaque((100, 30), WHITE)
    draw_run(expected, (0, 0), "v3.0.0", Config().get_font("default"), (120, 120, 120, 255), WHITE)
    assert inner.surface is not None
    np.testing.assert_array_equal(pygame.surfarray.array3d(inner.surface), pygame.surfarray.array3d(expected))


def test_letters_are_spaced_to_a_fraction_of_a_pixel():
    font = Config().get_font("arc_label")
    # Whole-pixel advances would make this 9.
    gap = text_extent("CHARA", font).advance - text_extent("CHAR", font).advance
    assert gap == pytest.approx(8.52, abs=0.13)


def test_text_is_kerned():
    font = Config().get_font("default")
    apart = text_extent("T", font).advance + text_extent("o", font).advance
    assert text_extent("To", font).advance < apart - 1


@pytest.mark.parametrize("text", ["CHARACTER", "gjpqy", "j", "█", "To", "0.70 ms"])
def test_measured_ink_is_the_drawn_ink(text):
    font = Config().get_font("default")
    extent = text_extent(text, font)
    baseline = 8 + int(font.get_sized_ascender())
    surface = pygame.Surface((200, 60), pygame.SRCALPHA)
    draw_run(surface, (8, 8), text, font, (*WHITE, 255))
    drawn = pygame.surfarray.array_alpha(surface)
    columns, rows = np.flatnonzero(drawn.max(axis=1)) - 8, baseline - np.flatnonzero(drawn.max(axis=0))
    assert 0 <= extent.top - rows[0] <= 1
    assert 0 <= rows[-1] - 1 - extent.bottom <= 1
    assert abs(columns[0] - math.floor(extent.left)) <= 1
    assert abs(columns[-1] + 1 - math.ceil(extent.right)) <= 1


@pytest.mark.parametrize("outline", [0, 2])
def test_repainting_part_of_a_panel_leaves_its_corners_alone(outline):
    panel = RoundedPanel(box=Box(0, 0, 100, 60), radius=10, outline=outline, bkgnd_color=(80, 80, 80))
    child = Widget(box=Box(40, 30, 60, 40), parent=panel, visible=True)
    panel.refresh()

    def shown() -> np.ndarray:
        screen = _opaque((100, 60), (120, 0, 0))
        panel.do_draw(PaintContext(screen, Box(0, 0, 100, 60)), panel.box)
        return pygame.surfarray.array3d(screen)

    before = shown()
    for _ in range(5):
        panel._invalidate_cache(Box(40, 30, 60, 40))
        shown()
        child.refresh()
    np.testing.assert_array_equal(shown(), before)


def test_panel_outline_is_as_thick_as_asked():
    panel = RoundedPanel(box=Box(0, 0, 100, 60), radius=10, outline=2, outline_color=WHITE)
    panel.refresh()
    assert panel.surface is not None
    drawn = pygame.surfarray.array3d(panel.surface)[:, :, 0]
    for edge in (drawn[50, :4], drawn[50, ::-1][:4], drawn[:4, 30], drawn[::-1, 30][:4]):
        np.testing.assert_array_equal(edge, [255, 255, 0, 0])


def test_toggle_letter_has_no_specks_around_it():
    glyph = ToggleGlyph("M", width=18, height=18, radius=4, fill=BLACK, text_color=WHITE)
    screen = _opaque((18, 18))
    screen.blit(glyph.render(), (0, 0))
    lit = np.flatnonzero(pygame.surfarray.array3d(screen)[:, :, 0].max(axis=1))
    extent = text_extent("M", Config().get_font("default"))
    assert lit[-1] - lit[0] + 1 <= math.ceil(extent.right - extent.left) + 1
    assert (np.diff(lit) == 1).all()


@pytest.mark.parametrize("outline", [0, 1])
@pytest.mark.parametrize("text", ["gxcabi", "tubew", "platex", "digital"])
def test_centred_text_has_equal_gaps(text, outline):
    font = Config().get_font("footswitch")
    button = Button(box=Box(0, 0, 74, 28), text=text, font=font, outline=outline, text_halign=TextHAlign.CENTRE)
    button.selectable = True
    screen = _opaque((74, 28))
    with PaintContext(screen, Box(0, 0, 74, 28)).painting(Box(0, 0, 74, 28)) as ctx:
        button._draw(ctx)
    light = (pygame.surfarray.array3d(screen)[:, :, 0].max(axis=1) / 255.0) ** 2
    lit = np.flatnonzero(light > 0.1)
    assert abs(lit[0] - (73 - lit[-1])) <= 1


@pytest.mark.parametrize("width, columns", [(240, 3), (256, 3), (320, 3), (240, 2)])
def test_footer_buttons_line_up_with_the_columns_above(width, columns):
    for i in range(columns):
        button, column = footer_box(width, 0, i, columns), Box(0, 0, width, 10).column(i, columns)
        assert button.x0 + button.x1 == column.x0 + column.x1


@pytest.mark.parametrize("radius", [4, 5, 6])
def test_a_selected_handle_reaches_3px_past_its_radius(radius):
    screen = _opaque((41, 41), BLUE)
    with PaintContext(screen, Box(0, 0, 41, 41)).painting(Box(0, 0, 41, 41)) as ctx:
        paint_circle_handle(ctx, 20, 20, WHITE, True, radius=radius)
    changed = np.flatnonzero((pygame.surfarray.array3d(screen) != BLUE).any(axis=2).any(axis=1))
    assert (changed[0], changed[-1]) == (17 - radius, 23 + radius)


@pytest.mark.parametrize("height", [23, 24])
def test_a_horizontal_bar_is_centred_like_text(height):
    screen = _opaque((20, height))
    with PaintContext(screen, Box(0, 0, 20, height)).painting(Box(0, 0, 20, height)) as ctx:
        _, y = paint_bar(
            ctx, box=Box(0, 0, 20, height), orientation="horizontal", frac=1.0,
            track_color=RED, fill_color=WHITE, thickness=3,
        )
    lit = np.flatnonzero(pygame.surfarray.array3d(screen)[5, :, 1])
    assert (lit[0], y) == ((height - 3) // 2, lit[1])


@pytest.mark.parametrize("radius", [26, 28, 29, 32, 39])
def test_turning_a_selected_dial_repaints_its_whole_handle(radius):
    parent = ContainerWidget(box=Box(0, 0, 160, 160))
    dial = ArcDialWidget(
        box=Box.xywh(5, 5, 150, 150), label="GAIN", minimum=0.0, maximum=1.0, color=RED,
        formatter=lambda value: (f"{value:.2f}", ""), parent=parent, radius=radius,
    )
    dial.selected = True
    dial.refresh()
    assert parent.surface is not None
    for step in range(301):
        dial.set_value(step / 300)
        partial = pygame.surfarray.array3d(parent.surface)
        dial.refresh()
        np.testing.assert_array_equal(partial, pygame.surfarray.array3d(parent.surface), err_msg=f"step {step}")


def test_widgets_that_come_and_go_share_one_open_font():
    assert font(font_path("DejaVuSans.ttf"), 9) is font(font_path("DejaVuSans.ttf"), 9)


@pytest.mark.parametrize("char", ["A", "8", "H"])
def test_a_symmetrical_badge_letter_balances_on_the_middle(char):
    badge = BadgeGlyph(char)
    chip = _opaque((badge.width, badge.height), (255, 255, 255))
    chip.blit(badge.render(), (0, 0))
    ink = (255.0 - pygame.surfarray.array_red(chip)).sum(axis=1)
    assert np.average(np.arange(badge.width), weights=ink) == pytest.approx((badge.width - 1) / 2, abs=0.1)
