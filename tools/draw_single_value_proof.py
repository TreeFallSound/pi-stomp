# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# This software is free under the GNU Affero General Public License,
# version 3 or (at your option) any later version.

"""Render the detent editor and selection popup design proofs."""

from pathlib import Path

import pygame

from plugins.scheme import scheme_for_category
from uilib.box import Box
from uilib.config import Config
from uilib.dialog import Dialog
from uilib.footer import FooterButton, build_footer
from uilib.glyphs.badge import BadgeGlyph
from uilib.menu import Menu, MenuItem
from uilib.misc import WidgetAlign, get_text_size
from uilib.panel import LcdBase, PanelStack
from uilib.paint import PaintContext
from uilib.rich_text import Segment, Spacer, TextSeg
from uilib.widget import Widget

SIZE = (320, 240)
FIELD_INSET = 18
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
MUTED = (160, 160, 172)
TRACK = (108, 108, 120)
OUTPUT = Path(__file__).resolve().parents[1] / "docs/single-value-editor"


class _ProofLCD(LcdBase):
    def dimensions(self) -> tuple[int, int]:
        return SIZE

    def default_format(self) -> str:
        return "RGB"

    def update(self, image, box=None) -> None:
        pass


class _ChoiceBody(Widget):
    def __init__(
        self, parent: Dialog, labels: tuple[str, ...], applied: int, focused: bool, choice_focus: int | None,
        parameter_label: str | None, ends: tuple[str, str] | None, grid: bool, tweak1: bool,
    ) -> None:
        height = int(parent.box.height) - 36
        super().__init__(parent=parent, box=Box.xywh(0, 0, parent.box.width, height),
                         align=WidgetAlign.NONE)
        self.labels = labels
        self.applied = applied
        self.focused = focused
        self.choice_focus = choice_focus
        self.badge = BadgeGlyph("1") if tweak1 else None
        self.parameter_label = parameter_label
        self.ends = ends or (labels[0], labels[-1])
        self.grid = grid

    def _draw(self, ctx: PaintContext) -> None:
        config = Config()
        if self.badge is not None:
            ctx.paste(self.badge.render(), (4, 4))
        focus_color = YELLOW if self.focused else WHITE
        if self.parameter_label is not None:
            font = config.get_font("arc_label")
            w, _ = get_text_size(self.parameter_label, font)
            ctx.draw_text(((ctx.width - w) // 2, 10), self.parameter_label,
                          fill=YELLOW if self.focused else MUTED, font=font)
        if self.grid:
            self._draw_grid(ctx)
            return
        small = config.get_font("small")
        default = config.get_font("default")
        left, right = FIELD_INSET, ctx.width - FIELD_INSET
        value_y, bottom_inset = (14, 27) if self.parameter_label is None else (27, 21)
        bottom = ctx.height - bottom_inset
        for i in range(len(self.labels)):
            x = round(left + i * (right - left) / (len(self.labels) - 1))
            active = i == self.applied
            height = 25 if active else 9
            width = 3 if active else 1
            color = focus_color if active else TRACK
            ctx.draw_rectangle(Box.xywh(x - width // 2, bottom - height, width, height), fill=color)

        value = self.labels[self.applied]
        w, _ = get_text_size(value, default)
        ctx.draw_text(((ctx.width - w) // 2, value_y), value, fill=focus_color, font=default)
        first, last = self.ends
        w, _ = get_text_size(last, small)
        first_glyph, _ = get_text_size(first[0], small)
        last_glyph, _ = get_text_size(last[-1], small)
        ctx.draw_text((left - first_glyph // 2, bottom + 4), first, fill=MUTED, font=small)
        ctx.draw_text((right - w + last_glyph // 2, bottom + 4), last, fill=MUTED, font=small)

    def _draw_grid(self, ctx: PaintContext) -> None:
        font = Config().get_font("default")
        gap = 7
        columns = len(self.labels)
        width = (ctx.width - 2 * FIELD_INSET - gap * (columns - 1)) // columns
        left = (ctx.width - (width * columns + gap * (columns - 1))) // 2
        height = 34
        y = ctx.height - height - 22
        for i, label in enumerate(self.labels):
            x = left + i * (width + gap)
            cell = Box.xywh(x, y, width, height)
            applied = i == self.applied
            focused = i == self.choice_focus
            if applied:
                ctx.draw_rectangle(cell, fill=YELLOW if focused else WHITE, radius=4)
            ctx.draw_rectangle(cell, outline=YELLOW if focused else TRACK,
                               width=2 if focused else 1, radius=4)
            w, h = get_text_size(label, font)
            ctx.draw_text((x + (width - w) // 2, y + (height - h) // 2), label,
                          fill=(0, 0, 0) if applied else WHITE, font=font)


def _capture(panel: Dialog) -> pygame.Surface:
    stack = PanelStack(_ProofLCD(), use_dimming=False)
    stack.push_panel(panel)
    assert stack.surface is not None
    return stack.surface


def _no_action() -> None:
    pass


def _editor(
    plugin: str, parameter: str, labels: tuple[str, ...], applied: int,
    footer_focus: str | None = None, *, standalone: bool = False, category: str | None = "Utility",
    ends: tuple[str, str] | None = None, choice_focus: int | None = None, grid: bool = False, tweak1: bool = True,
) -> pygame.Surface:
    width, height = (270, 130) if standalone else (256, 144)
    title = f"{plugin}:{parameter}" if standalone else plugin
    panel = Dialog(width, height, title, scheme=scheme_for_category(None if standalone else category))
    _ChoiceBody(panel, labels, applied, footer_focus is None, choice_focus,
                None if standalone else parameter.upper(), ends, grid, tweak1 and not standalone)
    names = ("Close",) if standalone else ("Back", "Bypass", "Reset")
    slots = [None, FooterButton("Close", _no_action), None] if standalone else [
        FooterButton(name, _no_action) for name in names
    ]
    for name, button in zip(names, build_footer(parent=panel, width=width, bottom=height, slots=slots), strict=True):
        button.set_selected(standalone or name == footer_focus)
    return _capture(panel)


def _clock_source() -> pygame.Surface:
    items: list[MenuItem] = []
    for label in ("Internal", "Ableton Link", "MIDI Clock Slave"):
        row: list[Segment] = [TextSeg(label), Spacer(8)]
        if label == "Internal":
            row.append(TextSeg("✔"))
        items.append((row, None, None))
    return _capture(Menu(title="Clock Source", items=items, auto_dismiss=True, default_item="Ableton Link"))


def _sheet(name: str, columns: int, frames: list[tuple[str, pygame.Surface]]) -> None:
    cell_w, cell_h = 324, 268
    sheet = pygame.Surface((columns * cell_w + 4, ((len(frames) + columns - 1) // columns) * cell_h), depth=24)
    sheet.fill((27, 27, 30))
    font = Config().get_font("tiny")
    for i, (caption, frame) in enumerate(frames):
        x, y = 4 + i % columns * cell_w, i // columns * cell_h
        font.render_to(sheet, (x + 4, y + 5), caption, WHITE)
        sheet.blit(frame, (x, y + 22))
    pygame.image.save(sheet, OUTPUT / name)


def main() -> None:
    pygame.display.init()
    ports = ("Port 1-2", "Port 3-4")
    channels = ("Any", *(f"{n:02d}" for n in range(1, 17)))

    def port(applied: int, focused: int) -> pygame.Surface:
        return _editor("MIDI SwitchBox 2C", "Target", ports, applied, choice_focus=focused, grid=True)

    def three_ports(applied: int, focused: int) -> pygame.Surface:
        return _editor("MIDI SwitchBox 1-3", "Target", ("Port 1", "Port 2", "Port 3"), applied,
                       choice_focus=focused, grid=True)

    def channel(applied: int, footer: str | None = None, *, standalone: bool = False,
                tweak1: bool = True) -> pygame.Surface:
        return _editor("MIDI Note Toggle", "Channel", channels, applied, footer, standalone=standalone, tweak1=tweak1)

    _sheet("choices.png", 2, [
        ("Two port groups; current port focused", port(0, 0)),
        ("Second port focused; first still applied", port(0, 1)),
        ("Tweak1 applies second port; focus stays on first", port(1, 0)),
        ("NAV click applies the focused second port", port(1, 1)),
        ("17 declared choices", channel(8)),
        ("Integer steps", _editor("MDA Degrade", "Quant", tuple(f"{n} bits" for n in range(4, 17)), 4,
                                  category="Distortion", ends=("4", "16"))),
    ])
    _sheet("three-port-grid.png", 2, [
        ("Port 2 applied and focused", three_ports(1, 1)),
        ("Port 2 applied; NAV focus on Port 3", three_ports(1, 2)),
    ])
    _sheet("focus-traversal.png", 3, [
        ("v2: number line focused", channel(15, tweak1=False)),
        ("v2: NAV click opens the parameter dialog", channel(15, standalone=True, tweak1=False)),
        ("v2: NAV turn applies 16 immediately", channel(16, standalone=True, tweak1=False)),
        ("v2: Close returns focus to the number line", channel(16, tweak1=False)),
        ("v3: Back focused before Tweak1 turn", channel(16, "Back")),
        ("v3: Tweak1 applies 15; Back stays focused", channel(15, "Back")),
    ])
    _sheet("editor-contexts.png", 2, [
        ("Plugin host: title, parameter subtitle, plugin footer", channel(8)),
        ("Parameter host: same body, 270 × 130", channel(8, standalone=True)),
    ])
    _sheet("selection-popup.png", 1, [("Applied source on the right; NAV on the next row", _clock_source())])


if __name__ == "__main__":
    main()
