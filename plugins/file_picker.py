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

import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from typing_extensions import override

from common.color import RectBorder
from modalapi.plugin import Plugin
from modalapi.user_files import FileProperty, Folder, UserFile, same_file
from pistomp.controller import ControlType
from pistomp.handler import Handler
from pistomp.input.event import ControllerEvent, EncoderEvent
from plugins.base import PluginPanel
from uilib.box import Box
from uilib.config import Config
from uilib.footer import FooterButton, build_footer, footer_height
from uilib.glyphs import RoundedRectGlyph
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.stroke import ChevronGlyph, UpArrowGlyph
from uilib.glyphs.tint import tint_mask
from uilib.menu import Menu, MenuItem
from uilib.misc import InputEvent, TextHAlign, get_text_size, truncate_middle
from uilib.panel import Panel
from uilib.radius import Radius
from uilib.rich_text import IconSeg, RichTextWidget, TextSeg
from uilib.text import ScrollingText
from uilib.widget import Widget

# The title and audition strips share one geometry, so badges and names line up.
_W = 320
_H = 240
_STRIP_H = 26
_STRIP_MARGIN = 5
_NAME_X = 24
_AUDITION_Y = _H - footer_height(rule=False) - _STRIP_H

_ROW_H = 22
_ROW_MARGIN_X = 5
_ROW_MARGIN_Y = 3
_CHECK = "✔ "
_ICON_GAP = 6

_LOADED = (100, 212, 135)
PENDING_COLOR = (110, 110, 118)
_ERROR = (225, 85, 85)
_STRIP_BG = (20, 26, 20)

# Turning past files must not load each one: wait for the knob to rest.
SETTLE_S = 0.2


def _name_of(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


@dataclass(frozen=True)
class FolderRow:
    """A row that opens another folder."""

    index: int
    name: str
    is_parent: bool = False


class FileList(Widget):
    """A scrolling list that paints only its visible rows, so a folder of
    thousands of IRs costs the same as a folder of ten."""

    def __init__(
        self, *, box: Box, parent: Widget, on_click: Callable[[], None], on_long_click: Callable[[], None]
    ) -> None:
        self.folders: tuple[FolderRow, ...] = ()  # listed above the files
        self.files: tuple[UserFile, ...] = ()
        self.cursor = 0
        self._top = 0
        self._loaded_path = ""
        self._message = ""
        self._font = Config().get_font("small")
        self._folder_color = Config().get_color("default_title_fgnd")
        self._rows = box.height // _ROW_H
        self._on_long_click = on_long_click
        super().__init__(box=box, parent=parent, action=lambda *_: on_click())

    def set_files(
        self, files: tuple[UserFile, ...], cursor: int, message: str = "", folders: tuple[FolderRow, ...] = ()
    ) -> None:
        self.folders = folders
        self.files = files
        self._message = message
        self._top = 0
        self._move_to(cursor)

    def set_loaded(self, path: str) -> None:
        if path != self._loaded_path:
            self._loaded_path = path
            self.refresh()

    def step_file(self, rotations: int) -> UserFile:
        """Move among the files alone, wrapping."""
        index = self.cursor - len(self.folders)
        if index < 0:
            index = -1 if rotations > 0 else 0  # the first step lands on an end of the files
        index = (index + rotations) % len(self.files)
        self._move_to(len(self.folders) + index)
        return self.files[index]

    def _move_to(self, index: int) -> None:
        self.cursor = index
        self._top = max(min(self._top, index), index - self._rows + 1)
        self.refresh()

    @override
    def sel_children(self) -> list[Widget]:
        return [self] if self.folders or self.files else []

    @override
    def input_event(self, event: InputEvent) -> bool:
        if event in (InputEvent.LEFT, InputEvent.RIGHT):
            index = self.cursor + (1 if event == InputEvent.RIGHT else -1)
            if not 0 <= index < len(self.folders) + len(self.files):
                return False  # let the panel move on to its neighbour
            self._move_to(index)
            return True
        if event == InputEvent.LONG_CLICK:
            self._on_long_click()
            return True
        return super().input_event(event)

    @override
    def _draw(self, ctx) -> None:
        if not self.sel_children():
            w, h = get_text_size(self._message, self._font)
            ctx.draw_text(((ctx.width - w) // 2, (ctx.height - h) // 2), self._message, font=self._font, fill=PENDING_COLOR)
            return
        for n, row in enumerate((*self.folders, *self.files)[self._top : self._top + self._rows]):
            y = n * _ROW_H
            if isinstance(row, FolderRow):
                self._draw_folder(ctx, y, row)
                continue
            check = _CHECK if same_file(row.path, self._loaded_path) else ""
            room = ctx.width - 2 * _ROW_MARGIN_X - get_text_size(check, self._font)[0]
            ctx.draw_text(
                (_ROW_MARGIN_X, y + _ROW_MARGIN_Y),
                check + truncate_middle(row.name, self._font, room),
                font=self._font,
                fill=self.fgnd_color,
            )

    def _draw_folder(self, ctx, y: int, row: FolderRow) -> None:
        glyph = UpArrowGlyph() if row.is_parent else ChevronGlyph()
        glyph_x, text_x = ctx.width - _ROW_MARGIN_X - glyph.width, _ROW_MARGIN_X
        if row.is_parent:
            glyph_x, text_x = _ROW_MARGIN_X, _ROW_MARGIN_X + glyph.width + _ICON_GAP
        ctx.paste(tint_mask(glyph.render(), self._folder_color), (glyph_x, y + (_ROW_H - glyph.height) // 2))
        room = ctx.width - 2 * _ROW_MARGIN_X - glyph.width - _ICON_GAP
        ctx.draw_text(
            (text_x, y + _ROW_MARGIN_Y),
            truncate_middle(row.name, self._font, room),
            font=self._font,
            fill=self._folder_color,
        )

    @override
    def _draw_selection(self, ctx) -> None:
        if not self.selected or not self.sel_children():
            return
        c = self.sel_color
        reticle = RoundedRectGlyph(
            width=ctx.width,
            height=_ROW_H,
            radius=Radius.uniform(0),
            fill=None,
            border=RectBorder(top=c, right=c, bottom=c, left=c),
            border_width=self.sel_width,
        )
        ctx.paste(reticle.render(), (0, (self.cursor - self._top) * _ROW_H))


class FilePickerPanel(PluginPanel[None]):
    """Browsing is a trial: files load as you audition them, Apply keeps the last one,
    and Cancel puts back what was loaded before."""

    plugin: Plugin  # narrowing: only plugins have file properties

    def __init__(
        self,
        *,
        plugin: Plugin,
        handler: Handler,
        prop: FileProperty,
        on_dismiss: Callable[[], None],
    ) -> None:
        self._init_plugin_state(plugin, handler, on_dismiss)
        self._btn_bypass = None
        self._prop = prop
        self._folders: tuple[Folder, ...] = ()
        self._folder = 0
        self._pending: UserFile | None = None
        self._pending_since = 0.0
        self._failed = False
        self._destroyed = False
        self._snapshot = handler.current.preset_index
        self._start_trial()
        Panel.__init__(self, box=Box.xywh(0, 0, _W, _H), auto_destroy=True, no_dim=True, opaque=True)
        self.build_widgets()
        self._start_observing()
        handler.list_user_files(prop.file_types, self._on_listed)

    # ── layout ─────────────────────────────────────────────────────────────

    @override
    def build_widgets(self) -> None:
        cfg = Config()
        self._title_font = cfg.get_font("default_title")
        self._title = RichTextWidget(
            box=Box.xywh(0, 0, _W, _STRIP_H),
            segments=[],
            font=self._title_font,
            fgnd_color=cfg.get_color("default_title_fgnd"),
            bkgnd_color=cfg.get_color("default_title_bkgnd"),
            h_margin=_STRIP_MARGIN,
            v_margin=3,
            parent=self,
            action=lambda *_: self._open_folder_menu(),
        )
        self.add_sel_widget(self._title)

        self._list = FileList(
            box=Box.xywh(0, _STRIP_H, _W, _AUDITION_Y - _STRIP_H),
            parent=self,
            on_click=self._click_row,
            on_long_click=lambda: self.sel_widget(self._title),
        )
        self.add_sel_widget(self._list)

        RichTextWidget(
            box=Box.xywh(0, _AUDITION_Y, _W, _STRIP_H),
            segments=[IconSeg(BadgeGlyph("1"))],
            font=cfg.get_font("small"),
            bkgnd_color=_STRIP_BG,
            h_margin=_STRIP_MARGIN,
            v_margin=5,
            parent=self,
        )
        self._audition = ScrollingText(
            box=Box.xywh(_NAME_X, _AUDITION_Y, _W - _NAME_X - _STRIP_MARGIN, _STRIP_H),
            font=cfg.get_font("small"),
            bkgnd_color=_STRIP_BG,
            text_halign=TextHAlign.LEFT,
            h_margin=0,
            v_margin=5,
            sel_width=0,
            parent=self,
        )
        self._audition.set_selected(True)  # ScrollingText scrolls only while selected

        self._btn_cancel, self._btn_apply = build_footer(
            parent=self,
            width=_W,
            bottom=_H,
            slots=[FooterButton("Cancel", self._cancel), FooterButton("Apply", self._apply)],
        )
        self.add_sel_widget(self._btn_cancel)
        self.add_sel_widget(self._btn_apply)

        self._set_title(self._prop.label)
        self._list.set_files((), 0, "Loading…")
        self.apply_state(None)
        self.sel_widget(self._title)

    def _set_title(self, text: str) -> None:
        room = _W - _NAME_X - _STRIP_MARGIN
        self._title.segments = [
            IconSeg(BadgeGlyph("2")),
            TextSeg(" " + truncate_middle(text, self._title_font, room)),
        ]
        self._title.refresh()

    # ── state ──────────────────────────────────────────────────────────────

    @property
    def _loaded_path(self) -> str:
        return self.plugin.file_paths.get(self._prop.uri, "")

    @override
    def snapshot_state(self) -> None:
        return None

    @override
    def apply_state(self, state: None) -> None:
        loaded = self._loaded_path
        self._list.set_loaded(loaded)
        if self._pending is not None:
            text, color = self._pending.name, PENDING_COLOR
        elif self._failed:
            text, color = "Couldn't load file", _ERROR
        else:
            text, color = (_name_of(loaded), _LOADED) if loaded else ("None", PENDING_COLOR)
        self._audition.set_text(text)
        if color != self._audition.fgnd_color:
            self._audition.set_foreground(color)
            self._audition.refresh()

    def _on_listed(self, folders: tuple[Folder, ...] | None) -> None:
        if self._destroyed:
            return
        if not folders:
            self._list.set_files((), 0, "No files" if folders is not None else "Files unavailable")
            return
        self._folders = folders
        loaded = self._loaded_path
        holding = (i for i, f in enumerate(folders) if any(same_file(file.path, loaded) for file in f.files))
        on_title = self.sel_ref is self._title
        self._fill_list(next(holding, 0))
        if on_title:  # the player may already be on Cancel
            self.sel_widget(self._list)

    def _show_folder(self, index: int, *, came_from: int | None = None) -> None:
        self._set_pending(None)
        self._fill_list(index, came_from=came_from)
        self.sel_widget(self._list)

    def _fill_list(self, index: int, *, came_from: int | None = None) -> None:
        """List a folder, with the cursor on the subfolder just left or on the loaded file."""
        self._folder = index
        folder = self._folders[index]
        rows = [
            FolderRow(i, os.path.basename(f.path)) for i, f in enumerate(self._folders) if f.parent == folder.path
        ]
        if folder.parent is not None:
            above = next(i for i, f in enumerate(self._folders) if f.path == folder.parent)
            rows.insert(0, FolderRow(above, "Parent folder", is_parent=True))
        if came_from is not None:
            cursor = next(i for i, row in enumerate(rows) if row.index == came_from)
        else:
            loaded = self._loaded_path
            first = 0 if folder.parent is None else 1
            cursor = next((i for i, f in enumerate(folder.files, len(rows)) if same_file(f.path, loaded)), first)
        self._set_title(folder.label)
        self._list.set_files(folder.files, cursor, folders=tuple(rows))

    def _start_trial(self) -> None:
        """What is loaded now is what Cancel returns to."""
        self._original = self._loaded_path
        self._auditioned: set[str] = set()
        self._requested = ""
        self._pending = None
        self._failed = False

    # ── loading ────────────────────────────────────────────────────────────

    def _load(self, path: str, *, force: bool = False) -> bool:
        needed = force or not same_file(path, self._loaded_path)
        self._pending = None
        self._auditioned.add(path)
        self._requested = path
        self._failed = needed and not self.handler.load_plugin_file(self.plugin, self._prop.uri, path)
        self.apply_state(None)
        return not self._failed

    @override
    def _on_files_changed(self) -> None:
        super()._on_files_changed()
        loaded = self._loaded_path
        # The plugin refused the file, unless a snapshot emptied the slot: see tick()
        self._failed = not loaded and bool(self._requested)
        # The web UI moved the plugin on: Cancel must not undo that.
        # The plugin also reports our own loads back, sometimes late.
        if not self._failed and loaded not in self._auditioned:
            self._original = loaded

    def _click_row(self) -> None:
        cursor, folders = self._list.cursor, self._list.folders
        if cursor >= len(folders):
            self._load(self._list.files[cursor - len(folders)].path)
            return
        row = folders[cursor]
        self._show_folder(row.index, came_from=self._folder if row.is_parent else None)

    def _set_pending(self, file: UserFile | None) -> None:
        self._pending = file
        self._pending_since = time.monotonic()
        self._failed = False
        self.apply_state(None)

    @override
    def tick(self) -> None:
        super().tick()
        # Its files may arrive before or after the snapshot change itself.
        if self.handler.current.preset_index != self._snapshot:
            self._snapshot = self.handler.current.preset_index
            self._start_trial()
            self.apply_state(None)
        if self._pending is not None and time.monotonic() - self._pending_since >= SETTLE_S:
            self._load(self._pending.path)
        self._audition.tick()

    def _apply(self) -> None:
        if self._pending is None or self._load(self._pending.path):
            self._on_dismiss()

    def _cancel(self) -> None:
        # A late report of the original can hide that a newer file is still loading.
        superseded = bool(self._requested) and not same_file(self._requested, self._original)
        if self._load(self._original, force=superseded):
            self._on_dismiss()

    # ── input ──────────────────────────────────────────────────────────────

    @override
    def on_event(self, event: ControllerEvent) -> bool:
        if isinstance(event, EncoderEvent) and event.controller.type != ControlType.VOLUME:
            match event.controller.id:
                case 1:
                    self._step_file(event.rotations)
                    return True
                case 2:
                    self._step_folder(event.rotations)
                    return True
        return super().on_event(event)

    def _step_file(self, rotations: int) -> None:
        if not self._list.files or rotations == 0:
            return
        self._set_pending(self._list.step_file(rotations))
        self.sel_widget(self._list)

    def _step_folder(self, rotations: int) -> None:
        stops = [i for i, f in enumerate(self._folders) if f.files or i == self._folder]
        if len(stops) < 2 or rotations == 0:
            return
        self._show_folder(stops[(stops.index(self._folder) + rotations) % len(stops)])

    def _open_folder_menu(self) -> None:
        stack = self._get_stack()
        if not self._folders or stack is None:
            return
        font = Config().get_font("default")
        width = 300
        labels = [truncate_middle(f.label, font, width - 30) for f in self._folders]
        items: list[MenuItem] = [(label, None, i, i == self._folder) for i, label in enumerate(labels)]
        stack.push_panel(
            Menu(
                items,
                title="Folders",
                width=width,
                max_height=180,
                dismiss_option=True,
                default_item=labels[self._folder],
                auto_destroy=True,
                action=self._on_folder_chosen,
            )
        )

    def _on_folder_chosen(self, _event: InputEvent, item: MenuItem) -> None:
        index = item[2]
        if isinstance(index, int) and index != self._folder:
            self._show_folder(index)

    @override
    def destroy(self) -> None:
        self._destroyed = True
        super().destroy()
