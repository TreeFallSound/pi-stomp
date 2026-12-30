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


"""Full-screen page for capturing an external pedal: Out2 → pedal → In2.

    READY ──Set levels──► SETTING_LEVELS ──► READY, with Record in place of Set levels
      │                         └──► TOO_LOUD, NO_SIGNAL
      ├──Listen──► LISTENING
      └──Record──► RECORDING ──► SAVED, CLIPPED, NO_SIGNAL, DROPPED_OUT
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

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
from common.fonts import font_path
from common.parameter import Parameter, PortInfo, Symbol
from pistomp.input.dispatch import fire, resolve_local
from pistomp.input.event import ControllerEvent, EncoderEvent, SwitchEvent
from pistomp.nam.diagram import DIM, GREEN, RED, TEXT, Arrow, DriveDial, InputRing, Pedal, Reading
from pistomp.nam.engine import REAMP_WAV, NamCaptureEngine, State, Status
from pistomp.nam.levels import DEFAULT_OUT2_DB, OUT2_MAX_DB, OUT2_MIN_DB
from pistomp.nam.wavio import wav_duration
from uilib.box import Box
from uilib.config import Config
from uilib.footer import FooterButton, build_footer, button_top, FOOTER_GAP, FOOTER_H
from uilib.label import Label
from uilib.misc import InputEvent, TextHAlign, get_text_bbox, get_text_size
from uilib.panel import Panel, PanelStack
from uilib.progress_bar import fmt_time
from uilib.pygame_init import font as make_font
from uilib.text import Button, TextWidget
from uilib.widget import Widget

if TYPE_CHECKING:
    from modalapi.modhandler import Modhandler

_W, _H = 320, 240
_TITLE_H = 26
_NAME_Y, _NAME_H = 31, 26

_OUT2_STEP_DB = 31.75 / 256  # the volume encoder's resolution
_CLIP_HOLD_S = 1.0
_FALL_DB_PER_S = 30.0

_WHITE = (255, 255, 255)
_AMBER = (195, 135, 40)

_TITLES = {
    State.READY: "NAM Capture",
    State.SETTING_LEVELS: "Setting levels",
    State.LISTENING: "Listen",
    State.TOO_LOUD: "Too loud",
    State.NO_SIGNAL: "No signal",
    State.SAVED: "Capture saved",
    State.CLIPPED: "Capture stopped",
    State.DROPPED_OUT: "Capture stopped",
    State.FAILED: "Capture failed",
}
_TOO_LOUD_TEXT = "Turn down your pedal's output"


class _StillButton(Button):
    """Ignores NAV turns, which would redraw it: LCD writes are audible at the inputs."""

    def input_event(self, event: InputEvent) -> bool:
        return super().input_event(event) if event == InputEvent.CLICK else True


class NamCapturePanel(Panel):
    def __init__(self, output_dir: str | Path, on_dismiss: Callable[[], None], handler: Modhandler) -> None:
        super().__init__(box=Box.xywh(0, 0, _W, _H), auto_destroy=True, no_dim=True)
        self._on_dismiss = on_dismiss
        self._handler = handler
        saved_out2: float | None = handler.settings.get_setting(Token.NAM_OUTPUT_VOL)
        self._out2 = Parameter(
            PortInfo(
                name="Out2",
                symbol="MASTER",
                ranges={"minimum": OUT2_MIN_DB, "maximum": OUT2_MAX_DB},
                units={"symbol": "dB"},
            ),
            min(OUT2_MAX_DB, DEFAULT_OUT2_DB if saved_out2 is None else saved_out2),
            None,
        )
        self._engine = self._create_engine(output_dir)

        self._shown: tuple[State, bool] | None = None
        self._screen: list[Widget] = []  # built for the current state, destroyed on leaving it
        self._level: float | None = None
        self._level_at = 0.0
        self._in1_clipped_at = self._in2_clipped_at = -_CLIP_HOLD_S

        self._font = Config().get_font("default")
        self._bold = Config().get_font("default_title")
        self._caption = Config().get_font("arc_label_lg")
        self._headline = make_font(font_path("DejaVuSans-Bold.ttf"), 22)

        _, title_h = get_text_size("NAM Capture", self._bold)
        self._title = TextWidget(
            box=Box.xywh(0, 0, _W, _TITLE_H),
            text="",
            font=self._bold,
            text_halign=TextHAlign.CENTRE,
            h_margin=0,
            v_margin=max(0, (_TITLE_H - title_h) // 2),
            outline=0,
            bkgnd_color=Config().get_color("default_title_bkgnd"),
            fgnd_color=Config().get_color("default_title_fgnd"),
            parent=self,
        )
        self._name_label = Label(10, _NAME_Y + 2, self._font, parent=self)
        self._name_label.set_text("Name", DIM)
        self._name = Button(
            box=Box.xywh(64, _NAME_Y, _W - 72, _NAME_H),
            text="capture",
            font=self._font,
            outline=1,
            outline_color=(75, 75, 84),
            outline_radius=3,
            edit_message="Capture name:",
            parent=self,
        )
        self._message = Label(0, _NAME_Y + 4, self._font, parent=self)

        self._dial = DriveDial(OUT2_MIN_DB, OUT2_MAX_DB, parent=self)
        self._dial.set_value(self._out2.value)
        self._send_arrow = Arrow.before_pedal(self)
        self._pedal = Pedal(parent=self)
        self._return_arrow = Arrow.after_pedal(self)
        self._ring = InputRing(parent=self)
        self._path: list[Widget] = [self._dial, self._send_arrow, self._pedal, self._return_arrow, self._ring]

        self._fixed: list[Widget] = [self._title, self._name_label, self._name, self._message, *self._path]
        self._show(self._engine.status())
        self._engine.open()

    def _create_engine(self, output_dir: str | Path) -> NamCaptureEngine:
        return NamCaptureEngine(output_dir, self._handler.audiocard, self._out2.value)

    def destroy(self) -> None:
        self._handler.settings.set_setting(Token.NAM_OUTPUT_VOL, self._out2.value)
        self._engine.close()
        super().destroy()

    def board_change_notice(self) -> str | None:
        if self._engine.status().state is State.RECORDING:
            return "Your NAM capture was cancelled."
        return "NAM Capture was closed."

    # ── input ─────────────────────────────────────────────────────────────────

    def _out2_editable(self) -> bool:
        return self._engine.status().state in (State.READY, State.LISTENING)

    def on_event(self, event: ControllerEvent) -> bool:
        if isinstance(event, SwitchEvent) and event.controller.id == 1:
            return True
        if not isinstance(event, EncoderEvent) or event.controller.id not in (1, 2, 3):
            return False
        if event.rotations == 0:
            return True
        decl = resolve_local(
            self.declare_bindings(), ControlRef(cls=ControlClass.TWEAK, id=event.controller.id), EventKind.ROTATE
        )
        return decl is not None and fire(decl, self, event)

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        ctx = ContextRef(kind=ContextKind.PANEL, name="nam_capture")

        def inert(tweak: int, enabled_when: Callable[[], bool] = lambda: True) -> BindingDecl:
            return BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=tweak),
                event_kind=EventKind.ROTATE,
                effects=(NoneEffect(),),
                context=ctx,
                enabled_when=enabled_when,
            )

        return (
            inert(1),
            inert(2),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=3),
                event_kind=EventKind.ROTATE,
                effects=(AudioCardEffect(param_symbol=Symbol("MASTER")),),
                context=ctx,
                enabled_when=self._out2_editable,
            ),
            inert(3, lambda: not self._out2_editable()),
        )

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        if symbol != "MASTER":
            return False
        self._set_out2(self._out2.value + round(rotations * multiplier) * _OUT2_STEP_DB)
        return True

    def _open_editor_for_selection(self) -> bool:
        if self.sel_ref is not self._dial or not self._out2_editable():
            return False
        self._handler.open_audio_parameter_dialog(self._out2, lambda _symbol, value: self._set_out2(value))
        return True

    def _set_out2(self, db: float) -> None:
        self._out2.commit(max(OUT2_MIN_DB, min(OUT2_MAX_DB, db)), None)
        self._dial.set_value(self._out2.value)
        self._engine.set_out2(self._out2.value)

    # ── polling ───────────────────────────────────────────────────────────────

    def tick(self) -> None:
        status = self._engine.status()
        if (status.state, status.levels_set) != self._shown:
            self._show(status)
        if status.state in (State.SETTING_LEVELS, State.LISTENING):
            self._show_level(status)

    def _show_level(self, status: Status) -> None:
        now = time.monotonic()
        if status.in2_db is not None:
            fallen = -60.0 if self._level is None else self._level - _FALL_DB_PER_S * (now - self._level_at)
            self._level = max(status.in2_db, fallen)
            self._level_at = now
        if status.in1_clipped:
            self._in1_clipped_at = now
        if status.in2_clipped:
            self._in2_clipped_at = now
        clipped = now - self._in2_clipped_at < _CLIP_HOLD_S
        self._ring.set(Reading.CLIPPED if clipped else Reading.OK, self._level)
        self._return_arrow.set_color(RED if clipped else GREEN)
        if status.state is State.LISTENING:
            if clipped:
                self._say(_TOO_LOUD_TEXT)
            elif now - self._in1_clipped_at < _CLIP_HOLD_S:
                self._say("Turn down your guitar")
            else:
                self._say("Play your guitar")

    # ── screens ───────────────────────────────────────────────────────────────

    def _show(self, status: Status) -> None:
        stack = self.parent
        if isinstance(stack, PanelStack):
            with stack.batch():
                self._build(status)
        else:
            self._build(status)

    def _build(self, status: Status) -> None:
        kept = self.sel_ref if self.sel_ref in (self._name, self._dial) else None
        for w in [*self.sel_list]:
            self.del_sel_widget(w)
        for w in self._screen:
            w.destroy()
        self._screen = []
        for w in self._fixed:
            w.hide(refresh=False)

        state = status.state
        self._shown = (state, status.levels_set)
        self._level = None
        if state is State.RECORDING:
            self._build_recording()
        else:
            self._title.set_text(_TITLES[state])
            self._title.show(refresh=False)
            if state is State.SAVED:
                self._build_saved(status)
            elif state is State.CLIPPED:
                self._build_stopped(
                    f"Clipped at {fmt_time(status.clipped_at)}",
                    ("Turn down your pedal's", "output, or set levels again."),
                )
            elif state is State.DROPPED_OUT:
                self._build_stopped(
                    "Audio dropped out", ("If it happens again, load", "a lighter board first."), ("Retry", self._record)
                )
            elif state is State.FAILED:
                self._build_stopped("Something went wrong", ("Check that the audio", "is working, then try again."))
            else:
                self._build_path(status)
        if kept is not None:
            self.sel_widget(kept)
        self.refresh()

    def _build_path(self, status: Status) -> None:
        state = status.state
        for w in self._path:
            w.show(refresh=False)
        active = state in (State.SETTING_LEVELS, State.LISTENING)
        self._send_arrow.set_color(_AMBER if active else DIM)
        self._pedal.set_found(state is not State.NO_SIGNAL)

        if state in (State.TOO_LOUD, State.NO_SIGNAL):
            self._return_arrow.set_color(RED)
            self._ring.set(Reading.CLIPPED if state is State.TOO_LOUD else Reading.NO_SIGNAL, None)
            self._say(_TOO_LOUD_TEXT if state is State.TOO_LOUD else "Check your pedal and cables")
            self._footer(("Back", self._engine.cancel), ("Retry", self._engine.set_levels))
            return

        self._return_arrow.set_color(GREEN if active else DIM)
        self._ring.set(Reading.OK, status.in2_db)
        if state is State.LISTENING:
            self._say("Play your guitar")
            self.add_sel_widget(self._dial)
            self._footer(("Done", self._engine.cancel))
            return

        self._name_label.show(refresh=False)
        self._name.show(refresh=False)
        if state is State.SETTING_LEVELS:
            self._footer(("Cancel", self._engine.cancel))
            return
        self.add_sel_widget(self._name)
        self.add_sel_widget(self._dial)
        self._footer(
            ("Close", self._on_dismiss),
            ("Listen", self._engine.listen),
            ("Record", self._record) if status.levels_set else ("Set levels", self._engine.set_levels),
        )

    def _build_recording(self) -> None:
        """Nothing here may change until the recording ends: LCD writes are audible at In2."""
        self._text(6, 5, "NAM Capture", self._caption, DIM)
        name = self._fit(self._name.text or "capture", self._caption, _W // 2)
        self._text(_W - 6 - get_text_size(name, self._caption)[0], 5, name, self._caption, DIM)
        self._centre(100, f"Recording... ({fmt_time(wav_duration(REAMP_WAV))})", self._bold, _WHITE)
        cancel = _StillButton(
            box=Box.xywh(FOOTER_GAP, button_top(_H), _W - 2 * FOOTER_GAP, FOOTER_H),
            text="Cancel",
            font=self._font,
            outline_radius=4,
            parent=self,
            action=lambda *_: self._engine.cancel(),
        )
        self._screen.append(cancel)
        self.add_sel_widget(cancel)

    def _build_saved(self, status: Status) -> None:
        name = status.path.name if status.path is not None else ""
        self._centre(52, self._fit(name, self._headline, _W - 20), self._headline, _WHITE)
        for y, label, value in ((108, "Peak", status.peak_dbfs), (138, "Noise", status.noise_dbfs)):
            text = f"{value:.0f} dBFS"
            self._text(70, y, label, self._font, DIM)
            self._text(250 - get_text_size(text, self._font)[0], y, text, self._font, TEXT)
        self._footer(("Record again", self._record), ("Done", self._on_dismiss))

    def _build_stopped(
        self, headline: str, advice: Sequence[str], retry: tuple[str, Callable[[], None]] | None = None
    ) -> None:
        self._centre(46, headline, self._headline, RED)
        self._centre(95, "Nothing was saved.", self._font, _WHITE)
        for i, line in enumerate(advice):
            self._centre(131 + 21 * i, line, self._font, TEXT)
        self._footer(("Back", self._engine.cancel), retry or ("Set levels", self._engine.set_levels))

    def _record(self) -> None:
        self._engine.record(self._name.text or "capture")

    def _footer(self, *buttons: tuple[str, Callable[[], None]]) -> None:
        """The last button starts selected."""
        before = len(self.children)
        built = build_footer(
            parent=self,
            width=_W,
            bottom=_H,
            slots=[FooterButton(text, action) for text, action in buttons],
            rule=True,
            font_name="default",
        )
        self._screen += self.children[before:]  # the rule too
        for button in built:
            self.add_sel_widget(button)
        self.sel_widget(built[-1])

    def _say(self, text: str) -> None:
        self._message.show(refresh=False)
        self._message.set_text(text, _WHITE, x=self._centred_x(text, self._font))

    def _text(self, x: int, y: int, text: str, font, color) -> None:
        label = Label(x, y, font, parent=self)
        label.set_text(text, color)
        self._screen.append(label)

    def _centre(self, y: int, text: str, font, color) -> None:
        self._text(self._centred_x(text, font), y, text, font, color)

    @staticmethod
    def _centred_x(text: str, font) -> int:
        x0, _, x1, _ = get_text_bbox(text, font)
        return (_W - (x1 - x0)) // 2 - x0

    @staticmethod
    def _fit(text: str, font, width: int) -> str:
        if get_text_size(text, font)[0] <= width:
            return text
        while text and get_text_size(text + "…", font)[0] > width:
            text = text[:-1]
        return text + "…"
