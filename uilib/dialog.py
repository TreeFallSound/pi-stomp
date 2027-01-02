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

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import functools
from typing_extensions import override

import pygame

from uilib.box import Box
from uilib.radius import Radius
from uilib.config import Config
from uilib.footer import FooterButton, FooterSlot, build_footer, footer_height
from uilib.glyphs import render_rounded_fill, render_rounded_mask, render_rounded_outline
from uilib.panel import PanelDecorator, RoundedPanel
from uilib.text import TextWidget
from uilib.misc import WidgetAlign, TextHAlign, get_line_height, get_text_size, trace, truncate_middle, wrap_text


_TITLE_RULE_HEIGHT = 2

Choices = Sequence[tuple[str, Callable[[], None] | None]]

BODY_PAD = 20  # above and below a dialog's text, together


@dataclass(frozen=True)
class DialogScheme:
    """Colour scheme for a dialog's title bar, outline, and accent elements.

    When None is passed to Dialog/DialogDecorator, the current Config defaults
    are used (system menus render pixel-identical).
    """

    title_fgnd: tuple[int, int, int]
    title_bkgnd: tuple[int, int, int]
    outline_color: tuple[int, int, int]
    accent: tuple[int, int, int]


class _Title(TextWidget):
    """Erases itself without squaring off the title bar's rounded corners."""

    def __init__(self, radius: int, **kwargs):
        self._radius = radius
        super().__init__(**kwargs)

    @override
    def _draw_erase(self, ctx):
        ctx.paste(render_rounded_fill(ctx.width, ctx.height, Radius.top(self._radius), self.bkgnd_color), (0, 0))


class DialogDecorator(PanelDecorator):
    def __init__(self, panel, title, title_font, scheme=None, **kwargs):
        # Dialog comes with standard defaults
        kwargs["outline"] = self._get_arg(kwargs, "outline", 2)
        kwargs["outline_radius"] = self._get_arg(kwargs, "outline_radius", 10)
        if scheme is not None:
            kwargs["outline_color"] = self._get_arg(kwargs, "outline_color", scheme.outline_color)
            kwargs["bkgnd_color"] = self._get_arg(kwargs, "bkgnd_color", scheme.title_bkgnd)
            kwargs["fgnd_color"] = self._get_arg(kwargs, "fgnd_color", scheme.outline_color)
            title_color = self._get_arg(kwargs, "title_color", scheme.title_fgnd)
        else:
            kwargs["outline_color"] = self._get_arg(kwargs, "outline_color", (255, 255, 255))
            kwargs["bkgnd_color"] = self._get_arg(kwargs, "bkgnd_color", Config().get_color("default_title_bkgnd"))
            title_color = self._get_arg(kwargs, "title_color", Config().get_color("default_title_fgnd"))
        super(DialogDecorator, self).__init__(panel, **kwargs)
        self.title = _Title(
            radius=max(0, (self.outline_radius or 0) - self.outline),
            box=None, text_halign=TextHAlign.CENTRE, text=title, font=title_font,
            parent=self, fgnd_color=title_color, badge_gap=6,
        )

    def _adjust_box(self):
        trace(self, "DialogDecorator adjusting box ! pb=", self.panel.box)
        pb = self.panel.box
        if pb is None:
            return

        o = self.outline
        line_h = get_line_height(self.title.font)
        strip_h = o + line_h + _TITLE_RULE_HEIGHT
        self.box = Box(pb.x0 - o, pb.y0 - strip_h, pb.x1 + o, pb.y1 + o)
        trace(self, "new box=", self.box)
        tbox = Box(o, o, self.box.width - o, o + line_h)
        self.title.set_box(tbox, refresh=False)
        self.title.show(refresh=False)

    @override
    def _draw_erase(self, ctx):
        # Titlebar strip only — the panel body owns its pixels; filling under
        # it would leak through any transparent areas.
        pb = self.panel.box
        if pb is None or self.box is None:
            return
        titlebar_h = pb.y0 - self.box.y0  # decorator-local
        strip = Box(0, 0, self.box.width, titlebar_h)
        surf = render_rounded_fill(strip.width, strip.height, Radius.top(self.outline_radius or 0), self.bkgnd_color)
        ctx.paste(surf, (0, 0))
        rule = Box.xywh(0, strip.height - _TITLE_RULE_HEIGHT, strip.width, _TITLE_RULE_HEIGHT)
        ctx.draw_rectangle(rule, fill=self.fgnd_color)

    @override
    def _draw_outline(self, ctx):
        # Decorator box spans titlebar + body as one rounded rect; analytic-AA
        # tiles instead of the base Widget's jaggy pygame.draw.rect stroke.
        if self.outline != 0:
            color = self.outline_color if self.outline_color is not None else self.fgnd_color
            surf = render_rounded_outline(
                ctx.width, ctx.height, Radius.uniform(self.outline_radius or 0), color, self.outline
            )
            ctx.paste(surf, (0, 0))


class Dialog(RoundedPanel):
    """A pop-up dialog with a title decorator.

    Only the BOTTOM corners are rounded on the panel itself — the titlebar
    decorator sits above with its own rounded top, so the panel's top corners
    must stay square (otherwise we'd clip the top of the first content widget).
    """

    # Short dialogs centre the body; tall ones centre body and title together.
    # Easing between the two keeps a taller dialog from starting lower than a shorter one.
    _BODY_CENTER_MAX_HEIGHT = 150
    _TRUE_CENTER_MIN_HEIGHT = 190

    def __init__(self, width, height, title, title_font=None, scheme=None, **kwargs):
        box = Box.xywh(0, 0, width, height)
        radius = 10
        if title_font is None:
            title_font = Config().get_font("default_title")
        # Top padding grows upward without moving the title baseline or body.
        self._title_centering_h = get_line_height(title_font) + _TITLE_RULE_HEIGHT - 1
        deco = functools.partial(
            DialogDecorator, title=title, title_font=title_font, outline_radius=radius, scheme=scheme
        )
        super(Dialog, self).__init__(box=box, align=WidgetAlign.CENTRE, radius=radius, decorator=deco, **kwargs)

    def _adjust_box(self):
        super()._adjust_box()
        if self.align & WidgetAlign.CENTRE_V and self.box is not None:
            ease_h = self._TRUE_CENTER_MIN_HEIGHT - self._BODY_CENTER_MAX_HEIGHT
            t = min(1.0, max(0.0, (self.box.height - self._BODY_CENTER_MAX_HEIGHT) / ease_h))
            offset = round(t**2 * self._title_centering_h / 2)
            self.box.y0 += offset
            self.box.y1 += offset

    @override
    def _shape_mask(self) -> pygame.Surface:
        # Bottom corners only — the titlebar owns the top, so the panel's top
        # edge must stay square to meet it seamlessly.
        return render_rounded_mask(int(self.box.width), int(self.box.height), Radius.bottom(self.radius), self._edge_color())

    def tick(self) -> None:
        pass


class MessageDialog(Dialog):
    """A message over a row of choices. The first has focus, so make it the safe one;
    ``None`` just dismisses. With no choices the player cannot dismiss it."""

    _MAX_TEXT_WIDTH = 232
    _MIN_TEXT_WIDTH = 100  # keeps a lone button easy to see
    _MAX_LINES = 8  # the most that fits the screen
    _SIDE_MARGIN = 20
    _ONE_LINE_PAD = 10  # a lone line looks cramped at BODY_PAD alone

    def __init__(self, panelstack, message: str, title: str, choices: Choices = (("Ok", None),)):
        font = Config().get_font("default")
        lines = wrap_text(message, font, self._MAX_TEXT_WIDTH) or [""]
        if len(lines) > self._MAX_LINES:
            lines = [*lines[: self._MAX_LINES - 1], lines[self._MAX_LINES - 1] + "…"]
        title_font = Config().get_font("default_title")
        title = truncate_middle(title, title_font, self._MAX_TEXT_WIDTH)
        title_w = get_text_size(title, title_font)[0]
        line_ws = [get_text_size(line, font)[0] for line in lines]
        min_text_w = self._MIN_TEXT_WIDTH if len(choices) < 2 else self._MAX_TEXT_WIDTH
        width = max(min_text_w, title_w, *line_ws) + 2 * self._SIDE_MARGIN
        text_h = get_text_size("", font)[1] * len(lines)
        body_h = text_h + BODY_PAD + (self._ONE_LINE_PAD if len(lines) == 1 else 0)
        height = body_h + (footer_height(rule=False) if choices else 0)
        super().__init__(width=width, height=height, title=title, auto_destroy=True)
        self.add_widget(
            TextWidget(
                box=Box.xywh(0, (body_h - text_h) // 2, width, text_h),
                text="\n".join(lines),
                font=font,
                text_halign=TextHAlign.CENTRE,
                parent=self,
                outline=0,
                sel_width=0,
                align=WidgetAlign.NONE,
            )
        )
        if not choices:
            return

        def choose(action: Callable[[], None] | None) -> None:
            panelstack.pop_panel(self)
            if action is not None:
                action()

        slots: list[FooterSlot] = [FooterButton(label, functools.partial(choose, action)) for label, action in choices]
        if len(slots) == 1:
            slots = [None, *slots, None]
        buttons = build_footer(parent=self, width=width, bottom=height, slots=slots)
        for b in buttons:
            self.add_sel_widget(b)
        self.sel_widget(buttons[0])
