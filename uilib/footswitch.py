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

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

import pygame

from uilib.box import Box
from uilib.config import Color, Config
from uilib.glyphs import CircleGlyph, RingGlyph
from uilib.glyphs.tint import tint_mask
from pistomp.led import LedFrame, RecordingOverlay
from uilib.misc import InputEvent, get_text_size
from uilib.paint import PaintContext
from uilib.panel import ShroudedPanel
from uilib.widget import Widget

if TYPE_CHECKING:
    import pygame._freetype


class TapTempoProtocol(Protocol):
    anchor: float

    def is_enabled(self) -> bool: ...
    def get_bpm(self) -> float: ...


# Layout constants (pixels). The strip is 36px tall.
DOT_RADIUS = 6
DOT_TOP = 4
DOT_DIAMETER = 2 * DOT_RADIUS
LABEL_TOP = DOT_TOP + DOT_DIAMETER + 1  # 17

# Letter badge: same size and y position as a bound dot.
BADGE_RADIUS = DOT_RADIUS
BADGE_DIAMETER = 2 * BADGE_RADIUS
BADGE_CENTER_Y = DOT_TOP + DOT_RADIUS

# Font threshold: below this slot width the label won't fit at 18pt, so
# drop to the small font.
SMALL_FONT_THRESHOLD = 60

# Title white — same (255,255,255) used for pedalboard/snapshot titles.
TITLE_WHITE: Color = (255, 255, 255)


class FootswitchWidget(Widget):
    """Footswitch indicator: a colored dot (the "LED") with a label below,
    or a letter badge when unassigned.  When the underlying footswitch is the
    tap-tempo switch and tap tempo is enabled, the widget switches to a
    dedicated tap view: an amber pulsing border, a "TAP" header, and the
    current BPM in larger digits."""

    # Bound switches: bright when active, dim ring when off.
    UNBOUND_OFF_BG: Color = (40, 40, 40)
    BOUND_OFF_BG: Color = (90, 90, 90)
    BOUND_OFF_LABEL: Color = (140, 140, 140)
    # Unassigned badges: deliberately dim so they don't compete with bound
    # indicators. On is a muted gray, off is near-black.
    BADGE_ON_FILL: Color = (130, 130, 130)
    BADGE_OFF_BORDER: Color = (50, 50, 50)
    DEFAULT_COLOR: Color = (255, 255, 255)

    TAP_COLOR: Color = (255, 180, 0)  # amber — beat on / header text
    TAP_DIM_COLOR: Color = (110, 78, 0)  # dim amber — beat off
    TAP_BPM_COLOR: Color = (255, 255, 255)  # BPM digits are always white

    # Vertical layout within the 36px strip (draw_text places the line-box top,
    # which sits ~2px above cap tops for DejaVu at these sizes).
    _TAP_Y_LABEL = 2  # "TAP" header (14pt Bold)
    _TAP_Y_BPM = 17  # BPM digits (16pt Bold)

    font: pygame._freetype.Font
    small_font: pygame._freetype.Font | None
    label: str | None
    color: Color | None
    num: int | None
    is_bypassed: bool
    taptempo: TapTempoProtocol | None
    recording: RecordingOverlay | None
    _pulse_on: bool

    def __init__(
        self,
        box: Box,
        label: str | None,
        color: Color | None,
        is_bypassed: bool,
        small_font: pygame._freetype.Font | None = None,
        taptempo: TapTempoProtocol | None = None,
        recording: RecordingOverlay | None = None,
        **kwargs,
    ):
        self._init_attrs(Widget.INH_ATTRS, kwargs)
        super(FootswitchWidget, self).__init__(box, **kwargs)
        self.font = Config().get_font("footswitch")  # pyright: ignore[reportAttributeAccessIssue]
        self.small_font = small_font
        self.label = label
        self.color = color
        self.num = None
        self.is_bypassed = is_bypassed
        self.taptempo = taptempo
        self.recording = recording
        self._pulse_on = True
        self._recording_phase = False

    def _tap_active(self) -> bool:
        return self.taptempo is not None and self.taptempo.is_enabled()

    def _slot_font(self) -> "pygame._freetype.Font":
        """Pick the largest font that comfortably fits the slot width."""
        if self.box is not None and self.box.width < SMALL_FONT_THRESHOLD and self.small_font is not None:
            return self.small_font
        return self.font

    def _fit(self, text: str, max_w: int, font: "pygame._freetype.Font") -> str:
        """Largest leading substring fitting max_w px."""
        if not text:
            return text
        tw, _ = get_text_size(text, font)
        if tw <= max_w:
            return text
        out = ""
        for ch in text:
            tw, _ = get_text_size(out + ch, font)
            if tw > max_w:
                break
            out += ch
        return out

    def _draw_erase(self, ctx: PaintContext) -> None:
        pass  # parent.refresh() clears the RGBA surface and re-applies shroud before drawing us

    def led_frame(self, now: float) -> LedFrame:
        base = LedFrame(not self.is_bypassed, self.color)
        if self.recording is not None:
            return self.recording.frame(base, now)
        return base

    def _draw(self, ctx: PaintContext) -> None:
        if self._tap_active():
            self._draw_tap(ctx)
            return

        w, _h = ctx.width, ctx.height
        now = time.monotonic()
        rec = self.recording
        frame = self.led_frame(now)
        override = frame.color if rec is not None and rec.is_on(now) else None
        if self.label:
            self._draw_dot(ctx, w, frame.lit, override)
            self._draw_label(ctx, w, not self.is_bypassed)
        else:
            self._draw_letter_badge(ctx, w, frame.lit, override)

    def _draw_tap(self, ctx: PaintContext) -> None:
        w, h = ctx.width, ctx.height
        border_color = self.TAP_COLOR if self._pulse_on else self.TAP_DIM_COLOR

        ctx.draw_rectangle(Box.xywh(1, 0, w - 2, h), outline=border_color, width=2, radius=5)

        label_font = Config().get_font("footswitch_badge")
        bpm_font = Config().get_font("footswitch_tap_bpm")

        # "TAP" header centered, color tracks the pulse
        if label_font is not None:
            lw, _ = get_text_size("TAP", label_font)
            ctx.draw_text(((w - lw) // 2, self._TAP_Y_LABEL), "TAP", fill=border_color, font=label_font)

        # BPM digits centered, always white
        bpm = self.taptempo.get_bpm() if self.taptempo is not None else 0
        digits = str(round(bpm)) if bpm else "--"
        if bpm_font is not None:
            dw, _ = get_text_size(digits, bpm_font)
            ctx.draw_text(((w - dw) // 2, self._TAP_Y_BPM), digits, fill=self.TAP_BPM_COLOR, font=bpm_font)

    def _draw_dot(self, ctx: PaintContext, w: int, is_on: bool, color: Color | None = None) -> None:
        cx = w // 2
        cy = DOT_TOP + DOT_RADIUS
        if is_on:
            dot_color = color if color is not None else (self.color if self.color is not None else self.DEFAULT_COLOR)
            mask = CircleGlyph(DOT_RADIUS).render()
            tinted = tint_mask(mask, dot_color)
            ox, oy = ctx._f().topleft
            ctx.surface.blit(tinted, (cx - DOT_RADIUS + ox, cy - DOT_RADIUS + oy))
        else:
            ring_color = self.BOUND_OFF_BG if self.color is not None else self.UNBOUND_OFF_BG
            ox, oy = ctx._f().topleft
            bg_r = DOT_RADIUS + 3
            ctx.surface.blit(tint_mask(CircleGlyph(bg_r).render(), (0, 0, 0)), (cx - bg_r + ox, cy - bg_r + oy))
            ring = RingGlyph(DOT_RADIUS)
            tinted = tint_mask(ring.render(), ring_color)
            ctx.surface.blit(tinted, (cx - ring.half_size + ox, cy - ring.half_size + oy))

    def _draw_label(self, ctx: PaintContext, w: int, is_on: bool) -> None:
        if is_on:
            label_color = TITLE_WHITE
        else:
            label_color = self.BOUND_OFF_LABEL if self.color is not None else self.UNBOUND_OFF_BG
        font = self._slot_font()
        text = self._fit(self.label or "", w - 2, font)
        tw, _ = get_text_size(text, font)
        tx = (w - tw) // 2
        ctx.draw_text((tx, LABEL_TOP), text, fill=label_color, font=font)

    def _draw_letter_badge(self, ctx: PaintContext, w: int, is_on: bool, color: Color | None = None) -> None:
        cx = w // 2
        cy = BADGE_CENTER_Y
        ox, oy = ctx._f().topleft

        if color is not None:
            ctx.surface.blit(
                tint_mask(CircleGlyph(BADGE_RADIUS).render(), color),
                (cx - BADGE_RADIUS + ox, cy - BADGE_RADIUS + oy),
            )
            return

        fill = self.BADGE_ON_FILL if is_on else (0, 0, 0)
        fill_r = BADGE_RADIUS if is_on else BADGE_RADIUS + 3
        ctx.surface.blit(tint_mask(CircleGlyph(fill_r).render(), fill), (cx - fill_r + ox, cy - fill_r + oy))

        if not is_on:
            ring = RingGlyph(BADGE_RADIUS)
            ctx.surface.blit(
                tint_mask(ring.render(), self.BADGE_OFF_BORDER), (cx - ring.half_size + ox, cy - ring.half_size + oy)
            )

    def refresh(self, box=None):
        if self.parent is not None:
            if hasattr(self.parent, "refresh_child"):
                # XXX: fast path for shrouded panel; kinda gross coupling
                self.parent.refresh_child(self)  # pyright: ignore[reportAttributeAccessIssue]
            else:
                self.parent.refresh()
        else:
            super().refresh(box)

    def tick(self) -> None:
        """Blink the tap border at tempo, phase-locked to the last tap."""
        rec = self.recording
        if rec is not None:
            on = rec.is_on(time.monotonic())
            if on != self._recording_phase:
                self._recording_phase = on
                self.refresh()
        taptempo = self.taptempo
        if taptempo is None or not taptempo.is_enabled():
            return
        bpm = taptempo.get_bpm()
        if not bpm:
            # No tempo yet — show steady amber
            if not self._pulse_on:
                self._pulse_on = True
                self.refresh()
            return
        period = 60.0 / bpm
        phase = (time.monotonic() - taptempo.anchor) % period
        on = phase < period / 4
        if on != self._pulse_on:
            self._pulse_on = on
            self.refresh()

    def toggle(self, is_bypassed: bool) -> None:
        self.is_bypassed = is_bypassed


class FootswitchBarPanel(ShroudedPanel):
    """The footswitch strip, selectable as one whole widget (never per-switch:
    the individual FootswitchWidget children are never added to any sel_list).

    CLICK and LONG_CLICK both delegate to ``on_press`` — this panel holds no
    opinion on what that opens."""

    def __init__(
        self,
        box: Box,
        on_press: Callable[[], None] | None = None,
        **kwargs,
    ):
        super(FootswitchBarPanel, self).__init__(box=box, **kwargs)
        self.on_press = on_press

    def sel_children(self):
        return [self]

    def input_event(self, event: InputEvent) -> bool:
        if event in (InputEvent.CLICK, InputEvent.LONG_CLICK) and self.on_press is not None:
            self.on_press()
            return True
        return False
