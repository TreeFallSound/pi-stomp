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
from uilib.menu import Menu, MenuItem
from uilib.misc import WidgetAlign, get_text_size
from uilib.panel import LcdBase, PanelStack
from uilib.paint import PaintContext
from uilib.rich_text import Segment, Spacer, TextSeg
from uilib.widget import Widget

SIZE = (320, 240)
FIELD_LEFT, FIELD_RIGHT = 18, 238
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
        self, parent: Dialog, labels: tuple[str, ...], applied: int, preview: int | None,
        parameter_label: str | None, ends: tuple[str, str] | None, grid: bool,
    ) -> None:
        height = int(parent.box.height) - 36
        super().__init__(parent=parent, box=Box.xywh((parent.box.width - 256) // 2, 0, 256, height),
                         align=WidgetAlign.NONE)
        self.labels = labels
        self.applied = applied
        self.preview = preview
        self.parameter_label = parameter_label
        self.ends = ends or (labels[0], labels[-1])
        self.grid = grid

    def _draw(self, ctx: PaintContext) -> None:
        config = Config()
        small = config.get_font("small")
        default = config.get_font("default")
        if self.parameter_label is not None:
            font = config.get_font("arc_label")
            w, _ = get_text_size(self.parameter_label, font)
            ctx.draw_text(((256 - w) // 2, 10), self.parameter_label, fill=MUTED, font=font)
        if self.grid:
            self._draw_grid(ctx)
            return
        bottom = ctx.height - 21
        for i in range(len(self.labels)):
            x = round(FIELD_LEFT + i * (FIELD_RIGHT - FIELD_LEFT) / (len(self.labels) - 1))
            active = i == self.applied
            focused = i == self.preview
            height = 25 if active else 9
            width = 3 if active or focused else 1
            color = YELLOW if focused else WHITE if active else TRACK
            ctx.draw_rectangle(Box.xywh(x - width // 2, bottom - height, width, height), fill=color)

        value = self.labels[self.applied if self.preview is None else self.preview]
        w, _ = get_text_size(value, default)
        ctx.draw_text(((256 - w) // 2, 27), value, fill=WHITE if self.preview is None else YELLOW, font=default)
        first, last = self.ends
        w, _ = get_text_size(last, small)
        first_glyph, _ = get_text_size(first[0], small)
        last_glyph, _ = get_text_size(last[-1], small)
        ctx.draw_text((FIELD_LEFT - first_glyph // 2, bottom + 4), first, fill=MUTED, font=small)
        ctx.draw_text((FIELD_RIGHT - w + last_glyph // 2, bottom + 4), last, fill=MUTED, font=small)

    def _draw_grid(self, ctx: PaintContext) -> None:
        font = Config().get_font("default")
        gap = 7
        width = (FIELD_RIGHT - FIELD_LEFT - gap) // 2
        height = 34
        y = (ctx.height - height) // 2
        for i, label in enumerate(self.labels):
            x = FIELD_LEFT + i * (width + gap)
            cell = Box.xywh(x, y, width, height)
            applied = i == self.applied
            if applied:
                ctx.draw_rectangle(cell, fill=WHITE, radius=4)
            ctx.draw_rectangle(cell, outline=YELLOW if i == self.preview else TRACK,
                               width=2 if i == self.preview else 1, radius=4)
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
    plugin: str, parameter: str, labels: tuple[str, ...], applied: int, preview: int | None,
    footer_focus: str | None = None, *, standalone: bool = False, category: str | None = "Utility",
    ends: tuple[str, str] | None = None, grid: bool = False,
) -> pygame.Surface:
    width, height = (270, 130) if standalone else (256, 144)
    title = f"{plugin}:{parameter}" if standalone else plugin
    panel = Dialog(width, height, title, scheme=scheme_for_category(None if standalone else category))
    _ChoiceBody(panel, labels, applied, preview, None if standalone else parameter.upper(), ends, grid)
    names = ("Close",) if standalone else ("Back", "Bypass", "Reset")
    slots = [None, FooterButton("Close", _no_action), None] if standalone else [
        FooterButton(name, _no_action) for name in names
    ]
    for name, button in zip(names, build_footer(parent=panel, width=width, bottom=height, slots=slots), strict=True):
        button.set_selected(name == footer_focus)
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

    def port(applied: int, preview: int, *, standalone: bool = False) -> pygame.Surface:
        return _editor("MIDI SwitchBox 2C", "Target", ports, applied, preview, standalone=standalone, grid=True)

    def channel(applied: int, preview: int | None, footer: str | None = None) -> pygame.Surface:
        return _editor("MIDI Note Toggle", "Channel", channels, applied, preview, footer)

    _sheet("choices.png", 2, [
        ("Two port groups; current port focused", port(0, 0)),
        ("Second port focused; first still applied", port(0, 1)),
        ("17 declared choices", channel(8, 8)),
        ("17 choices with footer focus", channel(8, None, "Back")),
        ("Integer steps", _editor("MDA Degrade", "Quant", tuple(f"{n} bits" for n in range(4, 17)), 4, 4,
                                  category="Distortion", ends=("4", "16"))),
        ("Integer with footer focus", _editor("MIDI Channelize", "Channel", tuple(map(str, range(1, 17))),
                                              7, None, "Back")),
    ])
    _sheet("focus-traversal.png", 3, [
        ("Current channel focused", channel(15, 15)),
        ("Turn: 16 previewed, 15 still applied", channel(15, 16)),
        ("Click: 16 applied", channel(16, 16)),
        ("Back focused; 16 stays applied", channel(16, None, "Back")),
        ("Bypass focused", channel(16, None, "Bypass")),
        ("Reset focused", channel(16, None, "Reset")),
    ])
    _sheet("editor-contexts.png", 2, [
        ("Plugin host: title, parameter subtitle, plugin footer", port(0, 0)),
        ("Future parameter host: same body, 270 × 130", port(0, 0, standalone=True)),
    ])
    _sheet("selection-popup.png", 1, [("Applied source on the right; NAV on the next row", _clock_source())])


if __name__ == "__main__":
    main()
