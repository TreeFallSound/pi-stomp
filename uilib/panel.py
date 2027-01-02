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

from typing import Optional, Tuple
from typing_extensions import override
from abc import ABC
from contextlib import AbstractContextManager, contextmanager, nullcontext

import pygame

from uilib.box import Box
from uilib.container import ContainerWidget
from uilib.glyphs import render_rounded_mask, render_rounded_outline
from uilib.radius import Radius
from uilib.widget import Widget
from uilib.misc import InputEvent, trace
from uilib.paint import PaintContext, _pg_rect, as_color

from pistomp.controller import ControlType
from common.color import ColorRGB
from common.contexts import BindingDecl
from pistomp.input.event import ControllerEvent, EncoderEvent, SwitchEvent, SwitchEventKind
from pistomp.input.sink import InputSink

#
# Note about coordinates:
#
# PanelStack "box" is relative to the LCD
# Panel "box" is relative to the panelstack origin
# Widget "box" is relative to the panel etc..
#


class Panel(ContainerWidget, InputSink):
    """A Panel. Holds widgets, tracks selectable items, can be pushed onto a PanelStack."""

    def __init__(
        self,
        auto_destroy=False,
        decorator=None,
        no_dim=False,
        accepts_input=True,
        opaque=False,
        persist_on_board_change=False,
        **kwargs,
    ):
        self.sel_list = []
        self.sel_ref = None  # currently-selected leaf widget (resolved via sel_children)
        self.auto_destroy = auto_destroy
        self.no_dim = no_dim
        self.accepts_input = accepts_input
        self.opaque = opaque
        self._persist_on_board_change = persist_on_board_change
        if decorator:
            self.decorator = decorator(self)
        else:
            self.decorator = None
        super(Panel, self).__init__(**kwargs)

    def sel_children(self):
        """Expand this panel's sel_list entries into a flat list of leaf widgets."""
        flat = []
        for entry in self.sel_list:
            flat.extend(entry.sel_children())
        return flat

    def _flat_sel(self):
        """Lazy-expand sel_list via each entry's sel_children() into a flat
        list of leaf widgets. Rebuilt on every nav — cheap for ≤30 items
        and keeps us correct when subtrees change between calls."""
        return self.sel_children()

    def del_sel_widget(self, widget):
        previously_selectable = widget.selectable
        widget.selectable = False
        if widget in self.sel_list:
            self.sel_list.remove(widget)
        flat = self._flat_sel()
        if self.sel_ref not in flat:
            if self.sel_ref is not None:
                self.sel_ref.set_selected(False)
            self.sel_ref = None
            if flat and previously_selectable:
                self._select_widget_ref(flat[0])

    def add_sel_widget(self, widget):
        """Add a widget to the selectable list. The widget may be a leaf
        or a container that exposes its own selectables via sel_children()."""
        assert widget.visible
        if widget in self.sel_list:
            return
        self.sel_list.append(widget)
        widget.selectable = True
        if self.sel_ref is None:
            flat = self._flat_sel()
            if flat:
                self._select_widget_ref(flat[0])

    def add_widget(self, widget):
        assert widget.visible
        widget.selectable = False
        self.sel_list.append(widget)  # TODO if a widget is not selectable, adding to sel_list seems wrong

    def _select_widget_ref(self, w):
        # Batch the deselect + select so they land together, avoiding a two-frame
        # artifact where the deselected widget pops inline before the selected
        # widget's update arrives.
        with self._batch():
            if self.sel_ref is not None and self.sel_ref is not w:
                self.sel_ref.set_selected(False)
            self.sel_ref = w
            w.set_selected(True)

    def _batch(self) -> AbstractContextManager[None]:
        """The stack's batch, or nothing while the panel is still being built."""
        return self.parent.batch() if isinstance(self.parent, PanelStack) else nullcontext()

    def _notify_detach(self, widget):
        if widget in self.sel_list:
            self.del_sel_widget(widget)

    def input_event(self, event):
        if self.sel_ref is not None:
            if self.sel_ref.input_event(event):
                return True
        if event == InputEvent.LEFT:
            self.sel_prev()
            return True
        elif event == InputEvent.RIGHT:
            self.sel_next()
            return True
        elif event == InputEvent.CLICK:
            return self._open_editor_for_selection()
        return False

    def _open_editor_for_selection(self) -> bool:
        """CLICK on a selected widget that didn't handle it itself: open a
        value editor for whatever it represents. Base no-op — panels with
        nothing to edit (menus, system screens) are unaffected; PluginPanel
        overrides this."""
        return False

    def input_step(self, direction: int, count: int, multiplier: float = 1.0) -> bool:
        """Handle a tick's worth of encoder detents.

        Selection moves `count` places in one go, so the batch costs a single
        deselect/select repaint rather than one per detent. A tick is 10ms, so
        this still reads as scanning rather than jumping. `multiplier` is the
        encoder's speed factor; discrete selection ignores it. Panels driving a
        continuous value (see Parameterdialog) override this.
        """
        event = InputEvent.RIGHT if direction > 0 else InputEvent.LEFT
        if self.sel_ref is not None and self.sel_ref.input_event(event):
            for _ in range(count - 1):
                self.sel_ref.input_event(event)
            return True
        self._step_sel(direction * count)
        return True

    def _step_sel(self, delta):
        flat = self._flat_sel()
        if not flat:
            return
        if self.sel_ref in flat:
            idx = (flat.index(self.sel_ref) + delta) % len(flat)
        else:
            idx = 0 if delta >= 0 else len(flat) - 1
        self._select_widget_ref(flat[idx])

    def sel_next(self):
        self._step_sel(1)

    def sel_prev(self):
        self._step_sel(-1)

    def sel_widget(self, w):
        flat = self._flat_sel()
        if w in flat:
            self._select_widget_ref(w)

    def attach(self, parent):
        assert isinstance(parent, PanelStack)
        super(Panel, self).attach(parent)
        if self.decorator:
            self.decorator.attach(parent)

    def detach(self):
        assert isinstance(self.parent, PanelStack)
        super(Panel, self).detach()
        if self.decorator:
            self.decorator.detach()

    def destroy(self):
        super(Panel, self).destroy()
        if self.decorator:
            self.decorator.destroy()
            del self.decorator

    # ── InputSink: the base panel owns NAV; panels drive their own controls ──

    def handle(self, event: ControllerEvent) -> bool:
        match event:
            case EncoderEvent() if event.controller.type == ControlType.NAV:
                d = event.rotations
                if d == 0:
                    return True
                return self.input_step(1 if d > 0 else -1, abs(d), event.multiplier)
            case SwitchEvent() if event.controller.type == ControlType.NAV:
                click = InputEvent.LONG_CLICK if event.kind is SwitchEventKind.LONGPRESS else InputEvent.CLICK
                return self.input_event(click)
        if self.on_event(event):
            return True
        match event:
            case SwitchEvent() if event.kind is SwitchEventKind.PRESS and event.controller.type in (
                ControlType.KNOB,
                ControlType.VOLUME,
            ):
                return self.input_event(InputEvent.CLICK)
        return False

    def on_event(self, event: ControllerEvent) -> bool:
        """Handle this panel's own non-NAV controls. NAV is owned by the base
        panel and never reaches here."""
        return False

    def pass_to_panel_below(self, event: ControllerEvent) -> bool:
        """For an editor over the panel that opened it: that panel's bindings
        still apply, ahead of the pedalboard's."""
        if not isinstance(self.parent, PanelStack):
            return False
        below = self.parent.panel_below(self)
        return below is not None and below.on_event(event)

    def owns_plugin(self, instance_id: str) -> bool:  # noqa: ARG002
        """True when this panel is about one plugin and must not outlive it."""
        return False

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        """This panel's own TWEAK/VOLUME(opt-in)/FOOTSWITCH(opt-in) rows.
        Base returns (); override to declare bindings resolved via
        pistomp.input.dispatch.resolve_local/fire."""
        return ()

    def is_top_panel(self) -> bool:
        """True iff this panel is the top-most panel on its stack."""
        parent = self.parent
        return isinstance(parent, PanelStack) and bool(parent.stack) and parent.stack[-1] is self

    def should_persist_on_board_change(self) -> bool:
        return self._persist_on_board_change

    def tick(self) -> None:
        pass


class ShroudedPanel(Panel):
    """A Panel that overlaps underlying panels with a semi-transparent dark shroud.

    The panel does not erase its background (so underlying PanelStack content
    shows through), then darkens it with a gradient shroud, and child widgets
    are drawn on top.
    """

    INV_GAMMA = 1 / 2.2

    def __init__(self, shroud_alpha=64, gradient_start: float | None = None, gradient_pos=1.0, **kwargs):
        # RGBA is required: shroud compositing depends on per-pixel alpha.
        # Callers cannot override this; RGB would bake alpha against black.
        kwargs["image_format"] = "RGBA"
        super(ShroudedPanel, self).__init__(**kwargs)
        self.gradient_start = gradient_start if gradient_start is not None else shroud_alpha
        self.gradient_end = shroud_alpha
        self.gradient_pos = gradient_pos
        self._shroud_surf: Optional[pygame.Surface] = None
        self._shroud_size: Optional[tuple] = None

    def _draw_erase(self, ctx: PaintContext):
        # Clear to transparent so the shroud gradient composites correctly
        # over whatever the PanelStack has underneath.
        ctx.surface.fill((0, 0, 0, 0), ctx.surface.get_clip())

    def _make_shroud(self, w: int, h: int) -> pygame.Surface:
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        surf.fill((0, 0, 0, 0))
        end_y = max(int(h * self.gradient_pos), 1)
        for y in range(h):
            t = min(y / end_y, 1.0) ** self.INV_GAMMA
            alpha = self.gradient_start + t * (self.gradient_end - self.gradient_start)
            pygame.draw.line(surf, (0, 0, 0, int(alpha)), (0, y), (w - 1, y))
        return surf

    def _draw(self, ctx: PaintContext):
        if self.gradient_start <= 0 and self.gradient_end <= 0:
            return
        w, h = ctx.width, ctx.height
        if self._shroud_surf is None or self._shroud_size != (w, h):
            self._shroud_surf = self._make_shroud(w, h)
            self._shroud_size = (w, h)
        ox, oy = ctx._f().topleft
        ctx.surface.blit(self._shroud_surf, (ox, oy))

    def refresh_child(self, child: "Widget") -> None:
        """Redraw one child without touching the other slots.

        Restores the shroud gradient for only that child's area, then redraws
        the child into the panel surface and propagates just that dirty rect.
        Callers should use this instead of parent.refresh() when only a single
        child has changed (e.g. footswitch LED toggle or selection change).
        """
        if self.surface is None or child.box is None or not child.visible:
            return
        cbox = child.box  # panel-local coordinates

        # Restore background for just this slot.
        self.surface.fill((0, 0, 0, 0), _pg_rect(cbox))
        if self._shroud_surf is not None:
            self.surface.blit(self._shroud_surf, cbox.topleft, area=_pg_rect(cbox))

        ctx = PaintContext(self.surface, cbox, frame=self.box.norm())
        child.do_draw(ctx, cbox)
        # A slot spans the panel's full height, so it repaints over whatever
        # do_draw normally lays down after its children. Re-apply that, clipped
        # to the slot.
        with ctx.painting(self.box.norm()) as pctx:
            self._draw_outline(pctx)
            self._draw_selection(pctx)
            self._draw_badge(pctx)
        self.propagate_dirty(cbox)


class RoundedPanel(Panel):
    """A panel with rounded corners.

    Non-virtual panels pre-multiply the rounded mask into the cached surface
    in `_finalize_cache()` so steady-state blits are plain. Virtual panels
    apply the mask at blit time since the mask tracks the viewport (which
    moves through the tall content surface on scroll)."""

    def __init__(self, radius: int = 10, **kwargs):
        # ContainerWidget.__init__ can paint, and painting reads the radius.
        self.radius = radius
        kwargs["image_format"] = "RGBA"
        super(RoundedPanel, self).__init__(**kwargs)

    def _shape_mask(self) -> pygame.Surface:
        """The viewport-sized mask that rounds this panel's corners."""
        return render_rounded_mask(
            int(self.box.width), int(self.box.height), Radius.uniform(self.radius), self._edge_color()
        )

    def _edge_color(self) -> ColorRGB:
        edge = as_color(self.bkgnd_color if self.outline == 0 else self.outline_color or self.fgnd_color)
        return (edge.r, edge.g, edge.b)

    def _finalize_cache(self, repainted: Box) -> None:
        if self.virtual or self.surface is None:
            return
        area = _pg_rect(repainted.intersection(self.box.norm()))
        self.surface.blit(self._shape_mask(), area.topleft, area=area, special_flags=pygame.BLEND_RGBA_MULT)

    def _blit_into(self, target_surface: pygame.Surface, local_clip: Box, dst_topleft: Tuple[int, int]) -> None:
        if not self.virtual:
            super()._blit_into(target_surface, local_clip, dst_topleft)
            return
        # Virtual: mask follows the viewport, so we composite per-blit off a
        # viewport-local view of the tall cache. local_clip may extend past
        # the surface (viewport-clamped); clip rect intersected with view.
        view = self._viewport_view()
        view_rect = view.get_rect()
        clip_rect = _pg_rect(local_clip).clip(view_rect)
        if clip_rect.width <= 0 or clip_rect.height <= 0:
            return
        tmp = view.subsurface(clip_rect).copy()
        tmp.blit(self._shape_mask(), (0, 0), area=clip_rect, special_flags=pygame.BLEND_RGBA_MULT)
        target_surface.blit(tmp, (int(dst_topleft[0]), int(dst_topleft[1])))

    def _draw_outline(self, ctx):
        self._paint_outline(ctx, ctx.height, self.outline)

    def _paint_outline(self, ctx: PaintContext, height: int, border: float) -> None:
        if border != 0:
            color = self.outline_color if self.outline_color is not None else self.fgnd_color
            # A pixel oversize, so only the shape mask softens the outer edge.
            surf = render_rounded_outline(
                ctx.width + 2, height + 2, Radius.uniform(self.radius + 1), color, border + 1
            )
            ctx.paste(surf, (-1, -1))


class LcdBase(ABC):
    def dimensions(self) -> tuple[int, int]: ...

    def default_format(self) -> str: ...

    def update(self, image, box=None) -> None: ...

    def transfer_ms(self, box: Optional[Box] = None) -> float:
        """Estimated ms to push a clip of this box's size. 0 = no cost."""
        return 0.0


class PanelStack(ContainerWidget):
    # A push estimated to take longer than this is coalesced rather than pushed
    # inline, leaving headroom under the 10ms tick.
    INLINE_BUDGET_MS = 8.0

    def __init__(
        self,
        lcd: LcdBase,
        box: Optional[Box] = None,
        image_format: Optional[str] = None,
        use_dimming: bool = True,
    ):
        # XXX This implementation currently assumes box is at (0,0) in the LCD
        #     and the offset remains 0,0 (don't try to scroll)
        if box is None:
            box = Box((0, 0), lcd.dimensions())
        # The root stays opaque even when dimming. It is a blend *destination*:
        # 32-bit keeps full 8-bit blend precision, but a dest alpha channel buys
        # nothing, and an SRCALPHA root would force the LCD's 565 convert-blit
        # down SDL's alpha-blending path (~7x slower).
        if image_format is None:
            image_format = lcd.default_format()

        trace(self, "Panel stack initializing with box=", box)
        super(PanelStack, self).__init__(box=box, image_format=image_format)
        self.stack = []
        self.current = None
        self.lcd = lcd
        self.visible = True
        if use_dimming:
            size = (int(box.width), int(box.height))
            self.dimmer: Optional[pygame.Surface] = pygame.Surface(size, pygame.SRCALPHA)
            self.dimmer.fill((0, 0, 0, 64))
        else:
            self.dimmer = None

        # We don't have a parent, establish all the defaults
        self._setup_act_attrs()
        self._setup()

        self.lcd_needs_update = False
        self._pending_lcd_clip: Optional[Box] = None  # None = full screen or nothing pending
        self.capture_callback = None
        self._batch_depth = 0
        self._batch_clips: list[Box] = []
        self._frozen = False

    def freeze(self):
        """Stop pushing to the LCD. Panels still tick, pop and destroy; nothing reaches the screen."""
        self._frozen = True
        self.lcd_needs_update = False

    def thaw(self):
        """Push to the LCD again. This repaints nothing; the caller draws next."""
        self._frozen = False

    @contextmanager
    def batch(self):
        """Compose everything changed inside, then push it, on exit.

        For many changes at once: nothing shows until the batch ends. A nested
        batch leaves both to the outermost.
        """
        self._batch_depth += 1
        try:
            yield
        finally:
            self._batch_depth -= 1
            if self._batch_depth == 0:
                self._end_batch()

    def _end_batch(self) -> None:
        clips, self._batch_clips = self._batch_clips, []
        if self._frozen:
            return
        # Every compose comes first, so the pushes land back to back.
        for clip in clips:
            self._compose(clip)
        if self.lcd_needs_update:
            for clip in clips:
                self._coalesce(clip)
            self._flush_lcd()
        else:
            for clip in clips:
                self.lcd.update(self.surface, clip)

    def _add_batch_clip(self, clip: Box) -> None:
        """Merge rectangles only where the LCD takes their union no slower than each alone."""
        for held in self._batch_clips:
            merged = held.union(clip)
            if self.lcd.transfer_ms(merged) <= self.lcd.transfer_ms(held) + self.lcd.transfer_ms(clip):
                self._batch_clips.remove(held)
                self._add_batch_clip(merged)
                return
        self._batch_clips.append(clip)

    def poll_updates(self):
        if self.lcd_needs_update:
            self._flush_lcd()

    def _flush_lcd(self):
        """Compose the pending dirty region and push to the LCD in one transfer.

        ``_pending_lcd_clip`` semantics:
          * Box       — compose that clip (if not already composed) and push it
          * None      — full screen: compose everything, push full screen
        """
        assert self.surface is not None
        if self._frozen:
            return
        clip = self._pending_lcd_clip
        if clip is None:
            clip = self.box.norm()
            self._compose(clip)
        self.lcd.update(self.surface, clip)
        self._pending_lcd_clip = None
        self.lcd_needs_update = False

    def panel_below(self, panel: Panel) -> Panel | None:
        index = self.stack.index(panel)
        return self.stack[index - 1] if index > 0 else None

    def set_capture_callback(self, callback):
        self.capture_callback = callback

    def refresh(self, box=None):
        if self._frozen:
            return
        clip = self.box.norm() if box is None else box
        self._compose(clip)
        self.lcd.update(self.surface, clip)
        self._pending_lcd_clip = None
        self.lcd_needs_update = False

    @override
    def propagate_dirty(self, local_clip: Box):
        """Recompose the dirty clip, then push or coalesce by estimated cost.

        Compose is always cheap. Pushes the LCD can transfer within the tick
        go inline (a frame per change — selection scan, param dialogs); larger
        ones (the EQ curve) coalesce into _pending_lcd_clip and flush once in
        the poll slot, skipping to the latest state.
        """
        if self._frozen:
            return
        if self._batch_depth > 0:
            self._add_batch_clip(local_clip)
            return
        self._compose(local_clip)
        if self.lcd.transfer_ms(local_clip) <= self.INLINE_BUDGET_MS:
            self.lcd.update(self.surface, local_clip)
        else:
            self._coalesce(local_clip)

    def _compose(self, clip: Box) -> None:
        assert self.surface is not None
        top = self.stack[-1] if self.stack else None
        if top is not None and top.opaque and top.box is not None and top.box.contains(clip):
            # Fast path: opaque fullscreen top panel covers the dirty clip —
            # skip erasing the stack surface and skip all lower panels.
            inter = clip.intersection(top.box)
            if not inter.is_empty():
                ctx = PaintContext(self.surface, inter)
                top.do_draw(ctx, top.box)
        else:
            erase_ctx = PaintContext(self.surface, clip, frame=clip)
            self._draw_erase(erase_ctx)

            for p in self.stack:
                if self.dimmer is not None and not p.no_dim:
                    self.surface.blit(self.dimmer, clip.topleft, area=_pg_rect(clip))
                d = p.decorator
                if d is not None:
                    inter = clip.intersection(d.box)
                    if not inter.is_empty():
                        ctx = PaintContext(self.surface, inter)
                        d.do_draw(ctx, d.box)
                inter = clip.intersection(p.box)
                if not inter.is_empty():
                    ctx = PaintContext(self.surface, inter)
                    p.do_draw(ctx, p.box)

        if self.capture_callback:
            self.capture_callback(self.surface)

    def _coalesce(self, clip: Box) -> None:
        # Coalesce into the pending push. ``_pending_lcd_clip`` is None only
        # when a full-screen redraw is already pending (from push/pop); in
        # that case, leave it None (full screen ⊇ any clip). Otherwise, union
        # the clip into the pending region — if nothing was pending yet, this
        # establishes the clip as the pending region.
        if self._pending_lcd_clip is None:
            # A structural change (push/pop) set None = full screen pending.
            # If lcd_needs_update is False, nothing is actually pending and we
            # should start a new coalesced region with this clip.
            if not self.lcd_needs_update:
                self._pending_lcd_clip = clip
        else:
            self._pending_lcd_clip = self._pending_lcd_clip.union(clip)
        self.lcd_needs_update = True

    def do_draw(self, ctx: PaintContext, frame: Box):
        assert False

    def _get_stack(self):
        return self

    def push_panel(self, panel, refresh=True):
        assert panel not in self.stack
        assert isinstance(panel, Panel)

        # Check if we haven't been attached yet
        if panel.parent is None:
            panel.attach(self)
        self.stack.append(panel)
        # Input target: skip non-input panels
        if panel.accepts_input:
            self.current = panel
        panel.show(refresh=False)
        if refresh:
            self.refresh()
        else:
            # Stack changed structurally; force full-screen redraw on next flush.
            self._pending_lcd_clip = None
            self.lcd_needs_update = True

    def pop_panel(self, panel):
        if panel is None:
            panel = self.current
        assert panel is not None and panel in self.stack
        self.stack.remove(panel)
        panel.hide(refresh=False)
        if panel == self.current:
            # Walk backwards past non-input panels to find the new input target
            current = None
            for p in reversed(self.stack):
                if p.accepts_input:
                    current = p
                    break
            self.current = current
        self._pending_lcd_clip = None  # force full-screen redraw on next flush
        self.lcd_needs_update = True
        if panel.auto_destroy:
            panel.destroy()

    def dismiss_panels_of(self, instance_id: str) -> None:
        """Close a removed plugin's panels and whatever was opened on top of them,
        except panels that outlive a board."""
        lowest = next((i for i, p in enumerate(self.stack) if p.owns_plugin(instance_id)), len(self.stack))
        for panel in reversed(self.stack[lowest:]):
            if not panel.should_persist_on_board_change():
                self.pop_panel(panel)

    def find_panel_type(self, type):
        for p in self.stack:
            if isinstance(p, type):
                return p
        return None


class PanelDecorator(Widget):
    def __init__(self, panel, **kwargs):
        self.panel = panel
        # Default box, will be updated by subclass
        kwargs["box"] = Box(0, 0, 0, 0)
        super(PanelDecorator, self).__init__(**kwargs)
