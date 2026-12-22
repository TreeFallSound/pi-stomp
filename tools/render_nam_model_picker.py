#!/usr/bin/env python3
"""Render the NAM model-picker design using the same uilib widgets as the LCD."""

from pathlib import Path
import sys
from unittest.mock import patch
from functools import lru_cache

import numpy as np
import pygame
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plugins.chrome import build_bottom_row
from plugins.scheme import scheme_for_category
from uilib.arc_dial import ArcDialWidget, dial_box_size
from uilib.box import Box
from uilib.config import Config
from uilib.container import ContainerWidget
from uilib.dialog import Dialog, DialogDecorator
from uilib.footer import FooterButton, build_footer, footer_height
from uilib.glyphs.audio_midi_tile import _polygon_masks
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.tint import tint_mask
from uilib.menu import Menu, MenuItem
from uilib.misc import TextHAlign, get_text_size
from uilib.panel import LcdBase, Panel, PanelStack
from uilib.pygame_init import init
from uilib.rich_text import IconSeg, RichTextWidget, Spacer, TextSeg
from uilib.text import ScrollingText, TextWidget
from uilib.widget import Widget

WIDTH = 320
HEIGHT = 240
TITLE_H = 26
READOUT_H = 24
FILE_H = 22
ACTIVE = (100, 212, 135)
AMBER = (255, 191, 63)
DIM = (110, 110, 118)

BOOST = [
    "FORTIN GRIND",
    "FORTIN HEX DRIVE",
    "IBANEZ TS 808 (BOOST)",
    "IBANEZ TS 808 (MOD)",
    "Precision Drive",
    "TC Spark Booster",
]
TS9 = [
    "Ibanez TS9 Tube Screamer Drive 0 Tone 6 Level 6",
    "Ibanez TS9 Tube Screamer Drive 0 Tone 9 Level 9",
    "Ibanez TS9 Tube Screamer Drive 2 Tone 7 Level 10",
    "Ibanez TS9 Tube Screamer Drive 7 Tone 7 Level 9",
    "Ibanez TS9 Tube Screamer Drive 8 Tone 4 Level 5",
    "Ibanez TS9 Tube Screamer Drive 8 Tone 8 Level 8",
    "Ibanez TS9 Tube Screamer Drive 10 Tone 9 Level 7",
]
FOLDERS = [
    "NAM Models",
    "Boost Pedal Pack",
    "Ibanez TS9 Tube Screamer",
    "Lizard Queen Octave Fuzz",
    "pelennor2170-NAM_models",
]


class PreviewLcd(LcdBase):
    def dimensions(self) -> tuple[int, int]:
        return WIDTH, HEIGHT

    def default_format(self) -> str:
        return "RGB"

    def update(self, image: pygame.Surface, box=None) -> None:
        pass


class PlayGlyph:
    width = 10
    height = 10

    def render(self) -> pygame.Surface:
        return tint_mask(self._mask(), ACTIVE)

    @staticmethod
    @lru_cache(maxsize=1)
    def _mask() -> pygame.Surface:
        coverage, _, x, y = _polygon_masks(((1.0, 0.5), (8.5, 4.5), (1.0, 8.5)))
        height, width = coverage.shape
        layer = pygame.Surface((width, height), pygame.SRCALPHA)
        layer.fill((255, 255, 255, 0))
        alpha = pygame.surfarray.pixels_alpha(layer)
        alpha[:] = np.rint(coverage.T * 255).astype(np.uint8)
        del alpha
        surface = pygame.Surface((PlayGlyph.width, PlayGlyph.height), pygame.SRCALPHA)
        surface.blit(layer, (x, y))
        return surface


class ModelRow(Widget):
    def __init__(self, box: Box, name: str, auditioned: bool, parent: Widget) -> None:
        super().__init__(box=box, parent=parent, action=noop)
        font = Config().get_font("small")
        self.name = ScrollingText(
            box=Box.xywh(2, 2, box.width - 26, box.height - 4),
            text=name,
            font=font,
            text_halign=TextHAlign.LEFT,
            h_margin=3,
            v_margin=0,
            sel_width=0,
            parent=self,
        )
        TextWidget(
            box=Box.xywh(box.width - 22, 2, 20, box.height - 4),
            text="✓" if auditioned else "",
            font=font,
            text_halign=TextHAlign.RIGHT,
            h_margin=4,
            v_margin=0,
            parent=self,
        )

    def set_selected(self, selected: bool) -> None:
        self.name.set_selected(selected)
        super().set_selected(selected)

    def tick(self) -> None:
        self.name.tick()


def make_stack() -> PanelStack:
    return PanelStack(PreviewLcd())


def snapshot(stack: PanelStack) -> Image.Image:
    stack.poll_updates()
    assert stack.surface is not None
    return Image.frombytes("RGB", (WIDTH, HEIGHT), pygame.image.tobytes(stack.surface, "RGB"))


def fit(text: str, font, width: int) -> str:
    if get_text_size(text, font)[0] <= width:
        return text
    while text and get_text_size(text + "…", font)[0] > width:
        text = text[:-1]
    return text + "…"


def fit_audition(text: str, font, width: int) -> str:
    if get_text_size(text, font)[0] <= width:
        return text
    left = len(text) // 3
    right = len(text) - left
    while get_text_size(text[:left] + "…" + text[-right:], font)[0] > width:
        if right > 2 * left:
            right -= 1
        else:
            left -= 1
    return text[:left] + "…" + text[-right:]


def noop(*_args) -> None:
    pass


def parameter_window() -> Image.Image:
    cfg = Config()
    stack = make_stack()
    background = Panel(box=Box.xywh(0, 0, WIDTH, HEIGHT))
    TextWidget(
        box=Box.xywh(4, 4, 312, 24), text="Integration Rig", font=cfg.get_font("default_title"),
        text_halign=TextHAlign.LEFT, parent=background,
    )
    TextWidget(
        box=Box.xywh(4, 32, 312, 20), text="Lead", font=cfg.get_font("small"),
        text_halign=TextHAlign.LEFT, fgnd_color=DIM, parent=background,
    )
    stack.push_panel(background)

    ring_w, ring_h = dial_box_size(28, cfg.get_font("arc_label"))
    width = max(240, min(304, 3 * ring_w))
    row_h = 24
    footer_y = 2 + ring_h + row_h + 2
    panel = Dialog(width=width, height=footer_y + 30, title=BOOST[3], scheme=scheme_for_category("Simulator"))
    assert isinstance(panel.decorator, DialogDecorator)
    panel.decorator.title.set_badge(BadgeGlyph("1"))

    for index, label in enumerate(("Input", "Output", "Quality")):
        is_quality = label == "Quality"
        dial = ArcDialWidget(
            box=Box.xywh(index * (width // 3) + (width // 3 - ring_w) // 2, 2, ring_w, ring_h),
            label=label,
            minimum=0 if is_quality else -24,
            maximum=1 if is_quality else 24,
            color=AMBER if not is_quality else (180, 180, 180),
            formatter=(lambda v: (f"{v:.2f}", "")) if is_quality else (lambda v: (f"{v:.1f}", "dB")),
            parent=panel,
            radius=28,
        )
        dial.set_value(1 if is_quality else 0)
        panel.add_sel_widget(dial)

    model_name = fit(BOOST[3], cfg.get_font("small"), width - 66)
    model = RichTextWidget(
        box=Box.xywh(1, 2 + ring_h, width - 2, row_h),
        segments=[TextSeg("Model"), Spacer(), TextSeg(model_name)],
        font=cfg.get_font("small"),
        h_margin=5,
        v_margin=2,
        parent=panel,
        action=noop,
    )
    panel.add_sel_widget(model)
    for button in build_bottom_row(
        parent=panel, width=width, bottom_y=footer_y, font=cfg.get_font("small"),
        v_margin=6, on_back=noop, on_bypass=noop, on_reset=noop,
    ):
        panel.add_sel_widget(button)
    panel.sel_widget(model)
    stack.push_panel(panel)
    return snapshot(stack)


def picker(
    folder: str,
    files: list[str],
    cursor: str,
    audition: str,
    focus: str = "file",
) -> tuple[PanelStack, Panel]:
    cfg = Config()
    stack = make_stack()
    panel = Panel(box=Box.xywh(0, 0, WIDTH, HEIGHT), opaque=True, no_dim=True)

    # Same palette and height as the NAM capture title strip, with a native
    # rich-text row so the inline badge/arrow are laid out by uilib.
    title = RichTextWidget(
        box=Box.xywh(0, 0, WIDTH, TITLE_H),
        segments=[
            IconSeg(BadgeGlyph("2")),
            TextSeg(" " + fit(folder, cfg.get_font("default_title"), 264)),
            Spacer(),
            TextSeg("▾"),
        ],
        font=cfg.get_font("default_title"),
        fgnd_color=cfg.get_color("default_title_fgnd"),
        bkgnd_color=cfg.get_color("default_title_bkgnd"),
        h_margin=5,
        v_margin=3,
        parent=panel,
        action=noop,
    )
    panel.add_sel_widget(title)

    file_y = TITLE_H
    readout_y = HEIGHT - footer_height(rule=False) - READOUT_H
    list_height = readout_y - file_y
    listing = ContainerWidget(
        box=Box.xywh(0, file_y, WIDTH, list_height),
        virtual=len(files) * FILE_H > list_height,
        content_height=len(files) * FILE_H,
        parent=panel,
    )
    cursor_widget = None
    for index, name in enumerate(files):
        row = ModelRow(
            box=Box.xywh(2, index * FILE_H, WIDTH - 4, FILE_H),
            name=name,
            auditioned=name == audition,
            parent=listing,
        )
        listing.add_sel_widget(row)
        if name == cursor:
            cursor_widget = row
    panel.add_sel_widget(listing)

    RichTextWidget(
        box=Box.xywh(0, readout_y, WIDTH, READOUT_H),
        segments=[
            IconSeg(PlayGlyph()),
            TextSeg(" " + fit_audition(audition, cfg.get_font("default"), WIDTH - 46)),
            Spacer(),
            IconSeg(BadgeGlyph("1")),
        ],
        font=cfg.get_font("default"),
        fgnd_color=ACTIVE,
        bkgnd_color=(20, 26, 20),
        h_margin=5,
        v_margin=1,
        parent=panel,
    )

    buttons = build_footer(
        parent=panel,
        width=WIDTH,
        bottom=HEIGHT,
        slots=[FooterButton("Cancel", noop), FooterButton("Apply", noop)],
    )
    for button in buttons:
        panel.add_sel_widget(button)
    if focus == "folder":
        panel.sel_widget(title)
    elif focus == "apply":
        panel.sel_widget(buttons[1])
    elif cursor_widget is not None:
        panel.sel_widget(cursor_widget)

    stack.push_panel(panel)
    return stack, panel


def folder_selector() -> Image.Image:
    stack, _ = picker("Boost Pedal Pack", BOOST, BOOST[3], BOOST[3], "folder")
    items: list[MenuItem] = [(name, noop, None, name == "Boost Pedal Pack") for name in FOLDERS]
    menu = Menu(
        items,
        title="Choose folder",
        width=300,
        max_height=180,
        text_halign=TextHAlign.LEFT,
        default_item="Boost Pedal Pack",
        auto_destroy=True,
    )
    stack.push_panel(menu)
    return snapshot(stack)


def picker_image(
    folder: str, files: list[str], cursor: str, audition: str, focus: str = "file", scroll: bool = False,
) -> Image.Image:
    stack, panel = picker(folder, files, cursor, audition, focus)
    if scroll and isinstance(panel.sel_ref, ModelRow):
        # Drive the real ScrollingText clock past its initial pause.
        for tick in range(35):
            with patch("time.monotonic", return_value=tick / 10):
                panel.sel_ref.tick()
    return snapshot(stack)


def main() -> None:
    init()
    screens = [
        ("PARAMETER WINDOW", parameter_window()),
        ("MODEL PICKER", picker_image("Boost Pedal Pack", BOOST, BOOST[3], BOOST[3])),
        ("FOLDER SELECTOR · NAV CLICK", folder_selector()),
        ("TWEAK2 · SWITCH FOLDER + AUDITION", picker_image(FOLDERS[2], TS9, TS9[0], TS9[0], scroll=True)),
        ("NAV · FOCUS BEFORE CLICK", picker_image(FOLDERS[1], BOOST, BOOST[0], BOOST[3])),
        ("TWEAK1 · INSTANT AUDITION", picker_image(FOLDERS[1], BOOST, BOOST[0], BOOST[0])),
    ]

    # The individual LCD frames are rendered entirely by uilib. Pillow only
    # assembles the contact sheet and adds review captions outside the LCDs.
    canvas = Image.new("RGB", (1376, 1640), "#17171a")
    draw = ImageDraw.Draw(canvas)
    heading = ImageFont.truetype(str(ROOT / "fonts/DejaVuSans-Bold.ttf"), 27)
    small = ImageFont.truetype(str(ROOT / "fonts/DejaVuSans.ttf"), 15)
    caption_font = ImageFont.truetype(str(ROOT / "fonts/DejaVuSans-Bold.ttf"), 12)
    draw.text((32, 20), "NAM model picker", font=heading, fill="#efeff1")
    draw.text((32, 56), "320 × 240 LCD · rendered with uilib primitives", font=small, fill="#a5a5ad")
    for index, (caption, image) in enumerate(screens):
        x, y = 32 + index % 2 * 672, 102 + index // 2 * 510
        draw.text((x, y - 20), caption, font=caption_font, fill="#bfc0ca")
        canvas.paste(image.resize((640, 480), Image.Resampling.NEAREST), (x, y))
    canvas.save(ROOT / "docs/nam-model-picker-mockup.png")


if __name__ == "__main__":
    main()
