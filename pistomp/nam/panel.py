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

"""Full-screen LCD panel for the NAM Capture pedalboard marker.

Two distinct layouts:

  SETUP VIEW (IDLE)
  ┌─ NAM Capture ─────────────────────────────────┐
  │ Name: [ my-fender-clean                     ] │
  │ ~3:10 · T3K-sweep-v3                          │
  │   ╭──────────╮           ╭──────────╮         │
  │   │  INPUT   │           │  HEADPH  │         │
  │   │   GAIN   │           │   VOL    │         │
  │   │  (knob)  │           │  (knob)  │         │
  │   │  -6.0 dB │           │ -12.0 dB │         │
  │   ╰──────────╯           ╰──────────╯         │
  │ [ Close ]                         [ Start ]   │
  └───────────────────────────────────────────────┘

  CAPTURE VIEW (CAPTURING / DONE / FAILED / ABORTED)
  ┌─ ● NAM Capture              my-fender-clean ──┐
  │  ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░░░░░░░░░░░░░░░░░░░░░░░░  │
  │  0:52                                  −1:18  │
  │                                               │
  │ OUT ████████████░░░░░░  -9.1dB                │
  │  IN ████████████████░░  -3.1dB                │
  │                              [ Abort ]        │
  └───────────────────────────────────────────────┘

Levels freeze on failure (FAILED/ABORTED) so the screen serves as a
diagnostic snapshot. Enc 2 (tweak) controls input gain; enc 3 (vol)
controls headphone volume — in both views (setup shows knobs; capture
adjusts silently).
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Callable

from uilib.box import Box
from uilib.config import Config
from uilib.arc_dial import ArcDialWidget, DialVariant, fmt_unavailable
from uilib.glyphs.badge import BadgeGlyph
from uilib.label import Label
from uilib.misc import TextHAlign, get_text_bbox, get_text_size
from uilib.paint import PaintContext
from uilib.progress_bar import ProgressBarWidget, fmt_time
from uilib.pygame_init import font as _make_font
from uilib.text import Button, TextWidget
from uilib.widget import Widget

import common.token as Token
from common.contexts import (
    AudioCardEffect,
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    NoneEffect,
)
from common.param_roles import ParamRole
from common.parameter import Parameter, PortInfo, Symbol

from uilib.panel import Panel
from pistomp.audiocard import HAT_CAPTURE_RANGE, HAT_MASTER_RANGE
from pistomp.input.dispatch import Selectable, fire, resolve_local
from pistomp.input.event import ControllerEvent, EncoderEvent, SwitchEvent
from pistomp.nam import routing
from pistomp.nam.engine import CaptureState, NamCaptureEngine
from pistomp.nam.wavio import wav_duration
from uilib.footer import FOOTER_GAP as _BTN_GAP, FOOTER_H as _BTN_H

_W = 320
_H = 240

_FONTS_DIR = Path(__file__).resolve().parents[2] / "fonts"
_REAMP_WAV = Path(__file__).resolve().parents[2] / "setup" / "nam" / "T3K-sweep-v3.wav"

# ── Layout constants ──────────────────────────────────────────────────────────

# Setup view
_TITLE_H = 26
_NAME_Y = 30
_NAME_H = 28
_KNOB_Y = 70
_KNOB_H = 124  # the enc2/enc3 badge sits in the ring's bottom cutout, so the box
# only needs to clear the ring + top label
_KNOB_W = 148

# enc2/enc3 are only ever live while the setup view is showing (both rows'
# enabled_when is idle(); the capture view swaps these knobs out entirely),
# so a badge set once at construction is accurate for as long as it's
# visible — same fixed-knob pattern as gx_cabinet/tap_reverb.
_BADGE_TWEAK2 = BadgeGlyph("2")
_BADGE_TWEAK3 = BadgeGlyph("3")

# Chrome row — shared between views
_BTN_Y = _H - _BTN_H - _BTN_GAP  # 210
_BTN_W = (_W - 4 * _BTN_GAP) // 3  # 104
_BTN_X_CLOSE = _BTN_GAP
_BTN_X_ACTION = _BTN_GAP * 3 + _BTN_W * 2

# Capture view
_CAP_HDR_H = 22
_REEL_Y = _CAP_HDR_H
_REEL_H = 110
_ERR_Y = _REEL_Y + _REEL_H + 2  # 134 — feedback text above meters
_METER_H = 22
_METER_OUT_Y = _ERR_Y + _METER_H  # 156
_METER_IN_Y = _METER_OUT_Y + _METER_H + 2  # 180

# ── Colour palette ────────────────────────────────────────────────────────────

# Progress bar colour stops (position 0.0–1.0 along bar width)
# Status LED
_LED_IDLE = (70, 70, 78)
_LED_CAPTURING = (0, 200, 80)
_LED_DONE = (0, 210, 90)
_LED_FAILED = (230, 70, 70)
_LED_ABORTED = (160, 90, 20)
_LED_OFF = (14, 14, 17)

# Level meters
_SEG_GREEN = (0, 175, 55)
_SEG_YELLOW = (195, 165, 0)
_SEG_RED = (215, 55, 40)
_SEG_OFF = (16, 20, 14)
_METER_LABEL_FG = (110, 110, 118)
_METER_VALUE_FG = (155, 155, 165)
_METER_CLIP_FG = (220, 60, 50)

# Knobs
_KNOB_ARC_FG = (195, 135, 40)  # amber — filled arc
_KNOB_ARC_BG = (38, 30, 14)  # dim warm dark — empty arc track
_KNOB_LABEL_FG = (115, 115, 125)
_KNOB_VALUE_FG = (175, 175, 195)

# Mute button active state
_BTN_MUTE_ACTIVE_COLOR: tuple[int, int, int] = (140, 50, 0)

# Misc
_DIM = (75, 75, 82)
_ERR_FG = (225, 85, 85)
_HEADER_FG = (130, 130, 140)
_HEADER_NAME_FG = (100, 100, 110)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _centred_x(text: str, font, width: int) -> int:
    bb = get_text_bbox(text, font)
    return (width - (bb[2] - bb[0])) // 2 - bb[0]


# ── Custom widgets ────────────────────────────────────────────────────────────


class KnobWidget(ArcDialWidget):
    """Arc-ring rotary display for audio (dB) parameter control."""

    _ARC_RADIUS = 39

    def __init__(
        self,
        box: Box,
        label: str,
        symbol: str,
        min_val: float,
        max_val: float,
        parent: Widget,
        available: bool = True,
    ) -> None:
        super().__init__(
            box=box,
            label=label,
            minimum=min_val,
            maximum=max_val,
            color=_KNOB_ARC_FG,
            formatter=(lambda v: (f"{v:.1f}", "dB")) if available else fmt_unavailable,
            parent=parent,
            radius=self._ARC_RADIUS,
            variant=DialVariant.LARGE,
            empty_color=_KNOB_ARC_BG,
            value_fg=_KNOB_VALUE_FG,
            unit_fg=_KNOB_LABEL_FG,
            label_fg=_KNOB_LABEL_FG,
        )
        self.symbol = symbol
        self.available = available
        if not available:
            self.set_bypassed(True)

    def set_value(self, value: float) -> None:
        if self.available:
            super().set_value(value)

    def symbol_for(self, role: ParamRole) -> str | None:
        return self.symbol


class LevelMeter(Widget):
    """Segmented horizontal VU meter with dB readout and clip indicator."""

    _SEG_COUNT = 19
    _SEG_GREEN_MAX = 10
    _SEG_YELLOW_MAX = 15
    _LABEL_W = 36
    _BAR_X = 42
    _SEG_W = 10
    _SEG_GAP = 1
    # Total bar width: 19*10 + 18*1 = 208px → x=42 to x=249
    _VALUE_CX = 288  # center of value region x=252..320

    def __init__(self, box: Box, label: str, default_font, caption_font, parent: Widget) -> None:
        super().__init__(box=box, bkgnd_color=(0, 0, 0), parent=parent)
        self._label = label
        self._default_font = default_font
        self._caption_font = caption_font
        self._level_db: float | None = None
        self._clipping: bool = False

    def set_level(self, db: float | None) -> None:
        self._level_db = db

    def set_clip(self, clipping: bool) -> None:
        self._clipping = clipping

    def _db_to_segments(self, db: float) -> int:
        return max(0, min(self._SEG_COUNT, int((db + 60.0) / 60.0 * self._SEG_COUNT + 0.5)))

    def _draw(self, ctx: PaintContext) -> None:
        h = ctx.height
        bar_y = (h - 10) // 2
        bar_h = 10

        tw, _ = get_text_size(self._label, self._caption_font)
        ctx.draw_text(
            (self._LABEL_W - 2 - tw // 2, h // 2),
            self._label,
            fill=_METER_LABEL_FG,
            font=self._caption_font,
            anchor="mm",
        )

        if self._clipping:
            n_segs = self._SEG_COUNT
        elif self._level_db is not None:
            n_segs = self._db_to_segments(self._level_db)
        else:
            n_segs = 0

        for i in range(self._SEG_COUNT):
            sx = self._BAR_X + i * (self._SEG_W + self._SEG_GAP)
            lit = i < n_segs
            if not lit:
                color = _SEG_OFF
            elif self._clipping:
                color = _SEG_RED
            elif i < self._SEG_GREEN_MAX:
                color = _SEG_GREEN
            elif i < self._SEG_YELLOW_MAX:
                color = _SEG_YELLOW
            else:
                color = _SEG_RED
            ctx.draw_rectangle(Box.xywh(sx, bar_y, self._SEG_W, bar_h), fill=color)

        if self._clipping:
            text, color = "CLIP", _METER_CLIP_FG
        elif self._level_db is not None:
            sign = "+" if self._level_db >= 0 else ""
            text, color = f"{sign}{self._level_db:.1f}dB", _METER_VALUE_FG
        else:
            text, color = "---", _DIM

        ctx.draw_text((self._VALUE_CX, h // 2), text, fill=color, font=self._default_font, anchor="mm")


class StatusLed(Widget):
    """10×10 status indicator dot with phosphor-decay fade."""

    _DECAY_RATE = 4.77  # e-folding rate → half-life ≈ 145ms
    _REDRAW_THRESHOLD = 0.01

    def __init__(self, x: int, y: int, parent: Widget) -> None:
        super().__init__(Box.xywh(x, y, 10, 10), bkgnd_color=(0, 0, 0), parent=parent)
        self._led_color: tuple[int, int, int] = _LED_IDLE
        self._brightness: float = 1.0

    def set_color(self, color: tuple[int, int, int]) -> None:
        self._led_color = color
        self._brightness = 1.0

    def flash(self) -> None:
        self._brightness = 1.0
        self.refresh()

    def decay_step(self, dt: float) -> None:
        if self._brightness < self._REDRAW_THRESHOLD:
            return
        new_b = self._brightness * math.exp(-self._DECAY_RATE * dt)
        self._brightness = new_b
        self.refresh()

    def _draw(self, ctx: PaintContext) -> None:
        b = self._brightness
        r, g, c_b = self._led_color
        color: tuple[int, int, int] = (
            max(0, min(255, int(r * b))),
            max(0, min(255, int(g * b))),
            max(0, min(255, int(c_b * b))),
        )
        ctx.draw_ellipse(ctx.bounds, fill=color)


# ── Main panel ────────────────────────────────────────────────────────────────


class NamCapturePanel(Panel):
    """Full-screen panel for NAM capture. Owns the engine lifecycle."""

    def __init__(
        self,
        output_dir: str | Path,
        on_dismiss: Callable[[], None],
        reamp_wav: Path = _REAMP_WAV,
        handler=None,
    ) -> None:
        super().__init__(box=Box.xywh(0, 0, _W, _H), auto_destroy=True, no_dim=True)
        self._on_dismiss = on_dismiss
        self._handler = handler
        self._engine = self._create_engine(output_dir, reamp_wav)
        self._last_state = CaptureState.IDLE
        self._last_blink: float = 0.0
        self._last_tick: float | None = None
        self._meter_tick: int = 0
        self._in_capture_view: bool = False
        self._pending_path_shown: bool = False
        self._analog_clip_ticks: int = 0
        self._duration = wav_duration(reamp_wav)
        self._max_out_db: float = 0  # works for the sweep file we have
        card = handler.audiocard if handler is not None else None
        self._in_range = (card and card.CAPTURE_RANGE) or HAT_CAPTURE_RANGE
        self._out_min = ((card and card.MASTER_RANGE) or HAT_MASTER_RANGE).minimum
        self._in_available = card is None or (card.CAPTURE_VOLUME is not None and card.CAPTURE_RANGE is not None)
        self._out_available = card is None or (card.MASTER is not None and card.MASTER_RANGE is not None)
        self._muted: bool = False
        self._gain_val: float = -10.0
        self._vol_val: float = -3.0
        self._saved_gain: float | None = None
        self._saved_vol: float | None = None

        font = Config().get_font("default")
        title_font = Config().get_font("default_title")
        self._caption_font = _make_font(str(_FONTS_DIR / "DejaVuSans-Bold.ttf"), 12)

        # ── SETUP VIEW ────────────────────────────────────────────────────────

        _, title_h = get_text_size("NAM Capture", title_font)
        self._title_bar = TextWidget(
            box=Box.xywh(0, 0, _W, _TITLE_H),
            text="NAM Capture",
            font=title_font,
            text_halign=TextHAlign.CENTRE,
            h_margin=0,
            v_margin=max(0, (_TITLE_H - title_h) // 2),
            outline=0,
            bkgnd_color=Config().get_color("default_title_bkgnd"),
            fgnd_color=Config().get_color("default_title_fgnd"),
            parent=self,
        )

        self._setup_name_label = Label(10, _NAME_Y + 7, font, parent=self)
        self._setup_name_label.set_text("Name:", (160, 160, 160))

        self._name_btn = Button(
            box=Box.xywh(64, _NAME_Y, _W - 72, _NAME_H),
            text="capture",
            font=font,
            outline_radius=3,
            edit_message="Capture name:",
            parent=self,
        )

        self._knob_gain = KnobWidget(
            box=Box.xywh(8, _KNOB_Y, _KNOB_W, _KNOB_H),
            label="IN2",
            symbol="CAPTURE_VOLUME",
            min_val=self._in_range.minimum,
            max_val=self._in_range.maximum,
            parent=self,
            available=self._in_available,
        )
        if self._in_available:
            self._knob_gain.set_badge(_BADGE_TWEAK2)
        self._knob_vol = KnobWidget(
            box=Box.xywh(_W - _KNOB_W - 8, _KNOB_Y, _KNOB_W, _KNOB_H),
            label="OUT2",
            symbol="MASTER",
            min_val=self._out_min,
            max_val=self._max_out_db,
            parent=self,
            available=self._out_available,
        )
        if self._out_available:
            self._knob_vol.set_badge(_BADGE_TWEAK3)

        self._btn_setup_close = Button(
            box=Box.xywh(_BTN_X_CLOSE, _BTN_Y, _BTN_W, _BTN_H),
            text="Close",
            font=font,
            outline_radius=4,
            parent=self,
            action=lambda *_: on_dismiss(),
        )
        self._btn_start = Button(
            box=Box.xywh(_BTN_X_ACTION, _BTN_Y, _BTN_W, _BTN_H),
            text=f"Start ({fmt_time(self._duration)})",
            font=font,
            outline_radius=4,
            parent=self,
            action=lambda *_: self._on_start(),
        )

        self._setup_group = [
            self._title_bar,
            self._setup_name_label,
            self._name_btn,
            self._knob_gain,
            self._knob_vol,
            self._btn_setup_close,
            self._btn_start,
        ]
        for w in self._setup_selectables():
            self.add_sel_widget(w)

        # ── CAPTURE VIEW ──────────────────────────────────────────────────────

        # Header strip (y=0-22 replaces title bar when in capture view)
        self._cap_hdr_bg = Widget(
            box=Box.xywh(0, 0, _W, _CAP_HDR_H),
            bkgnd_color=(0, 0, 0),
            parent=self,
        )
        self._status_led = StatusLed(6, 6, parent=self)
        self._cap_title_lbl = Label(20, 5, self._caption_font, parent=self)
        self._cap_title_lbl.set_text("NAM Capture", _HEADER_FG)
        self._cap_name_lbl = Label(0, 5, self._caption_font, parent=self)
        self._cap_name_lbl.set_text("", _HEADER_NAME_FG)

        self._reel = ProgressBarWidget(
            box=Box.xywh(0, _REEL_Y, _W, _REEL_H),
            total_seconds=self._duration,
            font=font,
            caption_font=self._caption_font,
            parent=self,
        )
        self._meter_out = LevelMeter(
            box=Box.xywh(0, _METER_OUT_Y, _W, _METER_H),
            label="OUT",
            default_font=font,
            caption_font=self._caption_font,
            parent=self,
        )
        self._meter_in = LevelMeter(
            box=Box.xywh(0, _METER_IN_Y, _W, _METER_H),
            label="IN",
            default_font=font,
            caption_font=self._caption_font,
            parent=self,
        )

        self._error_lbl = Label(0, _ERR_Y + 2, font, parent=self)

        self._btn_capture_close = Button(
            box=Box.xywh(_BTN_X_CLOSE, _BTN_Y, _BTN_W, _BTN_H),
            text="Close",
            font=font,
            outline_radius=4,
            parent=self,
            action=lambda *_: on_dismiss(),
        )
        self._btn_capture_right = Button(
            box=Box.xywh(_BTN_X_ACTION, _BTN_Y, _BTN_W, _BTN_H),
            text="Abort",
            font=font,
            outline_radius=4,
            parent=self,
            action=lambda *_: self._on_abort(),
        )
        self._btn_mute = Button(
            box=Box.xywh(_BTN_X_CLOSE, _BTN_Y, _BTN_W, _BTN_H),
            text="Mute",
            font=font,
            outline_radius=4,
            parent=self,
            action=lambda *_: self._toggle_mute(),
        )

        # Full-width "Saved as …" button shown only in DONE state
        self._btn_done = Button(
            box=Box.xywh(_BTN_GAP, _BTN_Y, _W - 2 * _BTN_GAP, _BTN_H),
            text="Saved",
            font=font,
            outline_radius=4,
            parent=self,
            action=lambda *_: on_dismiss(),
        )

        self._capture_group = [
            self._cap_hdr_bg,
            self._status_led,
            self._cap_title_lbl,
            self._cap_name_lbl,
            self._reel,
            self._meter_out,
            self._meter_in,
            self._error_lbl,
            self._btn_mute,
            self._btn_capture_close,
            self._btn_capture_right,
            self._btn_done,
        ]

        # Initially hide the whole capture group
        for w in self._capture_group:
            w.hide(refresh=False)

        # Read initial values from hardware to seed the internal trackers
        self._init_knob_values()

        # Connect In2 → Out1 so the user can hear the amp while the panel is open.
        routing.connect_monitor()

    # ── Engine factory (overridden in tests) ──────────────────────────────────

    def _create_engine(self, output_dir: str | Path, reamp_wav: Path) -> NamCaptureEngine:
        return NamCaptureEngine(output_dir, reamp_wav=reamp_wav)

    # ── Panel lifecycle ───────────────────────────────────────────────────────

    def wants_fast_tick(self) -> bool:
        return True

    def destroy(self) -> None:
        if self._handler is not None:
            self._handler.settings.set_setting(Token.NAM_CAPTURE_GAIN, self._gain_val)
            self._handler.settings.set_setting(Token.NAM_OUTPUT_VOL, self._vol_val)
            if self._saved_gain is not None:
                self._handler.audio_parameter_commit(self._handler.audiocard.CAPTURE_VOLUME, self._saved_gain)
            if self._saved_vol is not None:
                self._handler.audio_parameter_commit(self._handler.audiocard.MASTER, self._saved_vol)
        self._engine.stop()
        routing.disconnect_monitor()
        super().destroy()

    # ── Input handling ────────────────────────────────────────────────────────

    def on_event(self, event: ControllerEvent) -> bool:
        # Tweak1 press/longpress: swallowed outright, no effect.
        if isinstance(event, SwitchEvent) and event.controller.id == 1:
            return True

        if not isinstance(event, EncoderEvent) or event.controller.id not in (1, 2, 3):
            return False
        if event.rotations == 0:
            return True

        decl = resolve_local(
            self.declare_bindings(), ControlRef(cls=ControlClass.TWEAK, id=event.controller.id), EventKind.ROTATE
        )
        # No enabled row (FAILED state, enc 2/3): pass through so the vanilla
        # parameter overlay pops up and the user can adjust levels before retrying.
        if decl is None:
            return False
        return fire(decl, self, event)

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        ctx = ContextRef(kind=ContextKind.PANEL, name="nam_capture")

        def idle() -> bool:
            return self._engine.state == CaptureState.IDLE

        def swallowed() -> bool:
            return self._engine.state in (CaptureState.CAPTURING, CaptureState.DONE, CaptureState.ABORTED)

        rows = [
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.ROTATE,
                effects=(NoneEffect(),),
                context=ctx,
            ),
        ]
        for tweak, symbol, available in ((2, "CAPTURE_VOLUME", self._in_available), (3, "MASTER", self._out_available)):
            if available:
                rows.append(
                    BindingDecl(
                        control=ControlRef(cls=ControlClass.TWEAK, id=tweak),
                        event_kind=EventKind.ROTATE,
                        effects=(AudioCardEffect(param_symbol=Symbol(symbol)),),
                        context=ctx,
                        enabled_when=idle,
                    )
                )
            rows.append(
                BindingDecl(
                    control=ControlRef(cls=ControlClass.TWEAK, id=tweak),
                    event_kind=EventKind.ROTATE,
                    effects=(NoneEffect(),),
                    context=ctx,
                    enabled_when=swallowed,
                )
            )
        return tuple(rows)

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        """AudioCardEffect's target: CAPTURE_VOLUME/MASTER aren't LV2 params,
        but the edit shape (rotations -> commit) is identical."""
        if self._handler is None or symbol not in ("CAPTURE_VOLUME", "MASTER"):
            return False
        self._nudge_audio(symbol == "CAPTURE_VOLUME", int(round(rotations * multiplier)))
        return True

    def _open_editor_for_selection(self) -> bool:
        """NAV CLICK on the gain/vol knob: not a PluginPanel, so open a
        synthetic-Parameter audio dialog instead of an LV2 one. Only
        meaningful in IDLE — same gate declare_bindings() applies to the
        Tweak encoders for these same two symbols."""
        if self._handler is None or self._engine.state != CaptureState.IDLE:
            return False
        sel = self.sel_ref
        symbol = sel.symbol_for(ParamRole.GENERIC) if isinstance(sel, Selectable) else None
        if symbol not in ("CAPTURE_VOLUME", "MASTER"):
            return False
        is_gain = symbol == "CAPTURE_VOLUME"
        name = "Input Gain" if is_gain else "Output Volume"
        value = self._gain_val if is_gain else self._vol_val
        minimum = self._in_range.minimum if is_gain else self._out_min
        maximum = self._in_range.maximum if is_gain else self._max_out_db
        info = PortInfo(name=name, symbol=symbol, ranges={"minimum": minimum, "maximum": maximum})
        param = Parameter(info, value, None)
        param.unit_symbol = "dB"
        self._handler.open_audio_parameter_dialog(param, self._commit_audio_dialog_value)
        return True

    def _commit_audio_dialog_value(self, symbol: str, value: float) -> None:
        if self._handler is None or symbol not in ("CAPTURE_VOLUME", "MASTER"):
            return
        if symbol == "CAPTURE_VOLUME":
            self._gain_val = value
            self._handler.audio_parameter_commit(self._handler.audiocard.CAPTURE_VOLUME, value)
            self._knob_gain.set_value(value)
        else:
            self._vol_val = value
            self._handler.audio_parameter_commit(self._handler.audiocard.MASTER, value)
            self._knob_vol.set_value(value)

    # ── Polling ───────────────────────────────────────────────────────────────

    # Meters are the only content that changes every tick; coalesce them into
    # one SPI transfer. LED and progress bar refresh themselves when they change.
    _METER_ANIM_BOX = Box.xywh(0, _METER_OUT_Y, _W, _METER_IN_Y + _METER_H - _METER_OUT_Y)

    def tick(self) -> None:
        now = time.monotonic()
        dt = 0.0 if self._last_tick is None else now - self._last_tick
        self._last_tick = now

        state = self._engine.state

        self._tick_body(now, dt, state)

    def _tick_body(self, now: float, dt: float, state: CaptureState) -> None:
        if state != self._last_state:
            self._apply_state(state)
            self._last_state = state

        if state == CaptureState.CAPTURING:
            if not self._pending_path_shown:
                pending = self._engine.pending_path
                if pending is not None:
                    self._update_cap_name_label(pending.name)
                    self._pending_path_shown = True

            self._reel.advance_rotation(dt)
            self._reel.set_progress(self._engine.progress())

            # Check analog hardware clipping via AnalogVU indicators
            if self._handler is not None:
                hw = self._handler.hardware
                if hw is not None:
                    from pistomp.analogVU import AnalogVU, VuState

                    is_clipping = any(isinstance(ind, AnalogVU) and ind.state == VuState.CLIP for ind in hw.indicators)
                    if is_clipping:
                        self._analog_clip_ticks += 1
                        if self._analog_clip_ticks >= 5:
                            self._engine.abort_with_error("Analog clipping: lower amp output")
                            return
                    else:
                        self._analog_clip_ticks = 0

            snap = self._engine.level_snapshot_db()
            if snap is not None:
                in_db, out_db = snap
                self._meter_in.set_level(in_db)
                self._meter_in.set_clip(in_db > -1.0)
                self._meter_out.set_level(out_db)
            else:
                self._meter_in.set_level(None)
                self._meter_out.set_level(None)

            if now - self._last_blink >= 1.0:
                self._last_blink = now
                self._status_led.flash()
            else:
                self._status_led.decay_step(dt)

            self._meter_tick += 1
            if self._meter_tick >= 10:
                self._meter_tick = 0
                self._meter_out.refresh()
                self._meter_in.refresh()

    # ── Private ───────────────────────────────────────────────────────────────

    def _on_start(self) -> None:
        if self._engine.state not in (
            CaptureState.IDLE,
            CaptureState.DONE,
            CaptureState.FAILED,
            CaptureState.ABORTED,
        ):
            return
        name = self._name_btn.text or "capture"
        self._update_cap_name_label(name)
        self._pending_path_shown = False
        self._engine.start(name)

    def _on_abort(self) -> None:
        """Show a confirmation dialog before aborting."""
        if self._engine.state != CaptureState.CAPTURING:
            return
        if self.parent is None:
            # No display (e.g. unit tests) — abort immediately.
            self._on_confirmed_abort()
            return
        from uilib.dialog import ConfirmDialog

        d = ConfirmDialog(
            self.parent,
            message="Discard this recording?",
            title="Abort Capture",
            on_confirm=self._on_confirmed_abort,
            confirm_text="Abort",
            cancel_text="Cancel",
        )
        try:
            self.parent.push_panel(d)  # type: ignore[attr-defined]
        except AttributeError:
            self._on_confirmed_abort()

    def _on_confirmed_abort(self) -> None:
        """Abort the running capture and return to IDLE setup view."""
        self._engine.stop()
        self._engine.reset()

    def _toggle_mute(self) -> None:
        self._muted = not self._muted
        if self._muted:
            routing.disconnect_monitor()
        else:
            routing.connect_monitor()
        self._btn_mute.set_background(_BTN_MUTE_ACTIVE_COLOR if self._muted else (0, 0, 0))
        self._btn_mute.refresh()

    def _unmute(self) -> None:
        if self._muted:
            self._muted = False
            routing.connect_monitor()
            self._btn_mute.set_background((0, 0, 0))

    def _on_reset(self) -> None:
        """Return to IDLE (setup view) from FAILED or ABORTED."""
        self._engine.reset()

    def _apply_state(self, state: CaptureState) -> None:
        if state == CaptureState.IDLE:
            if self._in_capture_view:
                self._switch_to_setup_view()
            return

        # All non-IDLE states live in the capture view
        if not self._in_capture_view:
            self._switch_to_capture_view()
        else:
            # Re-entering CAPTURING after DONE/FAILED/ABORTED (Restart/Retry)
            if state == CaptureState.CAPTURING:
                self._reel.reset()
                self._meter_in.set_level(None)
                self._meter_in.set_clip(False)
                self._meter_out.set_level(None)
                self._error_lbl.hide(refresh=False)

        self._configure_for_state(state)

    def _configure_for_state(self, state: CaptureState) -> None:
        """Update LED, buttons, and error label for *state* (capture view already shown)."""
        # LED
        led_colors = {
            CaptureState.CAPTURING: _LED_CAPTURING,
            CaptureState.DONE: _LED_DONE,
            CaptureState.FAILED: _LED_FAILED,
            CaptureState.ABORTED: _LED_ABORTED,
        }
        self._status_led.set_color(led_colors.get(state, _LED_IDLE))

        # Reel
        if state == CaptureState.DONE:
            self._reel.set_done()
            self._unmute()
        elif state in (CaptureState.FAILED, CaptureState.ABORTED):
            self._reel.freeze()
            self._unmute()

        # Error label — single short line, centred
        if state == CaptureState.FAILED:
            err = self._engine.error or "Capture failed"
            font = Config().get_font("default")
            self._error_lbl.set_text(err, _ERR_FG, x=_centred_x(err, font, _W))
            self._error_lbl.show(refresh=False)
            if "clip" in err.lower() or "amp" in err.lower():
                self._meter_in.set_clip(True)
        else:
            self._error_lbl.hide(refresh=False)

        # Buttons — rebuild sel list for capture view
        for w in (self._btn_mute, self._btn_capture_close, self._btn_capture_right, self._btn_done):
            if w in self.sel_list:
                self.del_sel_widget(w)
            w.hide(refresh=False)

        if state == CaptureState.CAPTURING:
            self._btn_mute.show(refresh=False)
            self.add_sel_widget(self._btn_mute)
            self._btn_capture_right.set_text("Abort")
            self._btn_capture_right.set_action(lambda *_: self._on_abort())
            self._btn_capture_right.show(refresh=False)
            self.add_sel_widget(self._btn_capture_right)

        elif state == CaptureState.DONE:
            path = self._engine.output_path
            name = path.name if path is not None else "capture.wav"
            self._btn_done.set_text(f"Saved as {name}")
            self._btn_done.show(refresh=False)
            self.add_sel_widget(self._btn_done)

        elif state == CaptureState.ABORTED:
            self._btn_capture_close.set_text("Back")
            self._btn_capture_close.set_action(lambda *_: self._on_reset())
            self._btn_capture_right.set_text("Restart")
            self._btn_capture_right.set_action(lambda *_: self._on_start())
            self._btn_capture_close.show(refresh=False)
            self._btn_capture_right.show(refresh=False)
            self.add_sel_widget(self._btn_capture_close)
            self.add_sel_widget(self._btn_capture_right)

        elif state == CaptureState.FAILED:
            self._btn_capture_close.set_text("Back")
            self._btn_capture_close.set_action(lambda *_: self._on_reset())
            self._btn_capture_right.set_text("Retry")
            self._btn_capture_right.set_action(lambda *_: self._on_start())
            self._btn_capture_close.show(refresh=False)
            self._btn_capture_right.show(refresh=False)
            self.add_sel_widget(self._btn_capture_close)
            self.add_sel_widget(self._btn_capture_right)

        self.refresh()

    def _setup_selectables(self) -> list[Widget]:
        knobs = [k for k in (self._knob_gain, self._knob_vol) if k.available]
        return [self._name_btn, *knobs, self._btn_setup_close, self._btn_start]

    def _switch_to_capture_view(self) -> None:
        for w in self._setup_selectables():
            self.del_sel_widget(w)
        for w in self._setup_group:
            w.hide(refresh=False)
        name = self._name_btn.text or "capture"
        self._update_cap_name_label(name)
        for w in self._capture_group:
            if w not in (self._error_lbl, self._btn_done):
                w.show(refresh=False)
        self._in_capture_view = True

    def _switch_to_setup_view(self) -> None:
        for w in (self._btn_capture_close, self._btn_capture_right, self._btn_done):
            if w in self.sel_list:
                self.del_sel_widget(w)
        for w in self._capture_group:
            w.hide(refresh=False)
        self._refresh_knob_values()
        for w in self._setup_group:
            w.show(refresh=False)
        for w in self._setup_selectables():
            self.add_sel_widget(w)
        self._in_capture_view = False
        self.refresh()

    def _update_cap_name_label(self, name: str) -> None:
        tw, _ = get_text_size(name, self._caption_font)
        rx = _W - 4 - tw
        self._cap_name_lbl.set_text(name, _HEADER_NAME_FG, x=rx)

    def _nudge_audio(self, is_gain: bool, steps: int) -> None:
        """Adjust input gain or output volume by steps encoder detents.

        Tracks the desired value internally so hardware quantization can't
        stall incremental movement — the same approach the normal encoder uses
        via its step_values array.  Step size matches the normal encoder's
        256-step float resolution (~0.124 dB/step over a 31.75 dB range).
        """
        if self._handler is None:
            return
        step_size = 31.75 / 256.0
        if is_gain:
            self._gain_val = max(self._in_range.minimum, min(self._in_range.maximum, self._gain_val + steps * step_size))
            self._handler.audio_parameter_commit(self._handler.audiocard.CAPTURE_VOLUME, self._gain_val)
            self._knob_gain.set_value(self._gain_val)
        else:
            self._vol_val = max(self._out_min, min(self._max_out_db, self._vol_val + steps * step_size))
            self._handler.audio_parameter_commit(self._handler.audiocard.MASTER, self._vol_val)
            self._knob_vol.set_value(self._vol_val)

    def _init_knob_values(self) -> None:
        """Snapshot HW levels, then apply persisted NAM levels (defaults -10 dB)."""
        if self._handler is not None:
            ac = self._handler.audiocard
            hw_gain = ac.get_volume_parameter(ac.CAPTURE_VOLUME)
            hw_vol = ac.get_volume_parameter(ac.MASTER)
            self._saved_gain = hw_gain if hw_gain != 0.0 else -10.0
            self._saved_vol = hw_vol if hw_vol != 0.0 else -10.0
            self._gain_val = self._handler.settings.get_setting(Token.NAM_CAPTURE_GAIN) or -10.0
            self._vol_val = min(
                self._max_out_db,
                self._handler.settings.get_setting(Token.NAM_OUTPUT_VOL) or -3.0,
            )
            self._handler.audio_parameter_commit(ac.CAPTURE_VOLUME, self._gain_val)
            self._handler.audio_parameter_commit(ac.MASTER, self._vol_val)
        self._refresh_knob_values()

    def _refresh_knob_values(self) -> None:
        """Update knob display from tracked values (no hardware read)."""
        self._knob_gain.set_value(self._gain_val)
        self._knob_vol.set_value(self._vol_val)
