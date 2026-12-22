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

"""Full-screen NAM model picker with folder browsing and live audition."""

from __future__ import annotations

import os
from collections.abc import Callable
from functools import lru_cache
from typing import TYPE_CHECKING, cast

import numpy as np
import pygame

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    PanelActionEffect,
)
from modalapi.plugin import Plugin
from common.parameter import Symbol
from pistomp.controller import ControlType
from pistomp.handler import Handler
from pistomp.input.dispatch import fire, resolve_local
from pistomp.input.event import ControllerEvent, EncoderEvent, SwitchEvent, SwitchEventKind
from plugins.nam import nam_model_path, nam_model_property
from uilib.box import Box
from uilib.config import Config
from uilib.container import ContainerWidget
from uilib.footer import FooterButton, build_footer, footer_height
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.polygon import polygon_masks
from uilib.glyphs.tint import tint_mask
from uilib.menu import Menu, MenuItem
from uilib.misc import InputEvent, TextHAlign, get_text_size
from uilib.panel import Panel
from uilib.rich_text import IconSeg, RichTextWidget, Segment, Spacer, TextSeg
from uilib.text import ScrollingText, TextWidget
from uilib.widget import Widget

if TYPE_CHECKING:
    from modalapi.modhandler import Modhandler

WIDTH = 320
HEIGHT = 240
TITLE_H = 26
READOUT_H = 24
FILE_H = 22
ACTIVE = (100, 212, 135)
ERROR_FG = (225, 85, 85)
DIM = (110, 110, 118)
ROOT_LABEL = "NAM Models"
EMPTY_LABEL = "No models in this folder"
UNREADABLE_LABEL = "Folder unavailable"
READOUT_BG = (20, 26, 20)

_BADGE_TWEAK1 = BadgeGlyph("1")
_BADGE_TWEAK2 = BadgeGlyph("2")

_PLAY_VERTICES: tuple[tuple[float, float], tuple[float, float], tuple[float, float]] = (
    (1.0, 0.5),
    (8.5, 4.5),
    (1.0, 8.5),
)


class PlayGlyph:
    width = 10
    height = 10

    def render(self) -> pygame.Surface:
        return tint_mask(self._mask(), ACTIVE)

    @staticmethod
    @lru_cache(maxsize=1)
    def _mask() -> pygame.Surface:
        coverage, _, x, y = polygon_masks(_PLAY_VERTICES)
        height, width = coverage.shape
        layer = pygame.Surface((width, height), pygame.SRCALPHA)
        layer.fill((255, 255, 255, 0))
        alpha = pygame.surfarray.pixels_alpha(layer)
        alpha[:] = np.rint(coverage.T * 255).astype(np.uint8)
        del alpha
        surface = pygame.Surface((PlayGlyph.width, PlayGlyph.height), pygame.SRCALPHA)
        surface.blit(layer, (x, y))
        return surface


def fit(text: str, font, width: int) -> str:
    if get_text_size(text, font)[0] <= width:
        return text
    while text and get_text_size(text + "…", font)[0] > width:
        text = text[:-1]
    return text + "…"


def fit_audition(text: str, font, width: int) -> str:
    if get_text_size(text, font)[0] <= width:
        return text
    left = max(1, len(text) // 3)
    right = max(1, len(text) - left)
    while left > 0 and get_text_size(text[:left] + "…" + text[-right:], font)[0] > width:
        if right > 2 * left:
            right -= 1
        else:
            left -= 1
    return text[:left] + "…" + text[-right:]


def nam_library_root() -> str:
    base = os.environ.get("MOD_USER_FILES_DIR") or os.path.expanduser("~/data/user-files")
    return os.path.abspath(os.path.join(base, ROOT_LABEL))


def list_folder_entries(folder_path: str) -> tuple[list[str], list[str]]:
    """Return (subdirectories, .nam files) directly in *folder_path*, sorted
    case-insensitively. Raises OSError if the folder cannot be scanned."""
    dirs: list[str] = []
    files: list[str] = []
    with os.scandir(folder_path) as entries:
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    dirs.append(entry.name)
                elif entry.is_file() and entry.name.lower().endswith(".nam"):
                    files.append(entry.name)
            except OSError:
                continue
    dirs.sort(key=lambda n: (n.casefold(), n))
    files.sort(key=lambda n: (n.casefold(), n))
    return dirs, files


def list_model_files(folder_path: str) -> tuple[list[str], str | None]:
    try:
        _, files = list_folder_entries(folder_path)
    except OSError:
        return [], UNREADABLE_LABEL
    return files, None


def enumerate_folders(root: str) -> list[str]:
    """Root-relative folder paths ("/"-separated), root first, then sorted."""
    rels: list[str] = [""]
    if not os.path.isdir(root):
        return rels
    stack: list[tuple[str, str]] = [(root, "")]
    seen: set[str] = set()
    try:
        seen.add(os.path.realpath(root))
    except OSError:
        pass
    while stack:
        path, rel = stack.pop()
        try:
            dirs, _ = list_folder_entries(path)
        except OSError:
            continue
        for name in dirs:
            child_rel = f"{rel}/{name}" if rel else name
            child_path = os.path.join(path, name)
            try:
                real = os.path.realpath(child_path)
            except OSError:
                continue
            if real in seen:
                continue
            seen.add(real)
            rels.append(child_rel)
            stack.append((child_path, child_rel))
    return [rels[0]] + sorted(rels[1:], key=lambda r: (r.casefold(), r))


def _display_name(filename: str) -> str:
    return os.path.splitext(filename)[0]


def _display_for_path(path: str) -> str:
    if not path:
        return ""
    return _display_name(os.path.basename(path))


def _same_path(a: str, b: str) -> bool:
    if not a and not b:
        return True
    if not a or not b:
        return False
    if a == b:
        return True
    return os.path.realpath(a) == os.path.realpath(b)


class ModelRow(Widget):
    def __init__(
        self,
        box: Box,
        filename: str,
        display_name: str,
        on_click: Callable[[str], None],
        parent: Widget,
    ) -> None:
        super().__init__(box=box, parent=parent, action=lambda *_args: on_click(filename))
        self.filename = filename
        self._on_click = on_click
        self._auditioned = False
        font = Config().get_font("small")
        self.name = ScrollingText(
            box=Box.xywh(2, 2, box.width - 26, box.height - 4),
            text=display_name,
            font=font,
            text_halign=TextHAlign.LEFT,
            h_margin=3,
            v_margin=0,
            sel_width=0,
            parent=self,
        )
        self._check = TextWidget(
            box=Box.xywh(box.width - 22, 2, 20, box.height - 4),
            text="",
            font=font,
            text_halign=TextHAlign.RIGHT,
            h_margin=4,
            v_margin=0,
            parent=self,
        )

    def set_auditioned(self, auditioned: bool) -> None:
        if auditioned == self._auditioned:
            return
        self._auditioned = auditioned
        self._check.set_text("✓" if auditioned else "")
        self.refresh()

    def set_selected(self, selected: bool) -> None:
        self.name.set_selected(selected)
        super().set_selected(selected)

    def tick(self) -> None:
        self.name.tick()


class ModelPickerPanel(Panel):
    """Full-screen picker above a ParameterWindow.

    State kept separately: original model path, browsed folder, file cursor,
    and the last successfully auditioned model.
    """

    def __init__(
        self,
        *,
        plugin: Plugin,
        handler: Handler,
        on_close: Callable[[], None],
    ) -> None:
        self._plugin = plugin
        self._handler = handler
        self._on_close = on_close
        self._property_uri = nam_model_property(plugin)
        self._original_path = nam_model_path(plugin)
        self._root = nam_library_root()
        self._folder_rels = enumerate_folders(self._root)
        self._current_folder = ""
        self._folder_path = self._root
        self._files: list[str] = []
        self._rows_by_filename: dict[str, ModelRow] = {}
        self._cursor: str | None = None
        self._auditioned_path = self._original_path
        self._auditioned_display = _display_for_path(self._original_path)
        self._error: str | None = None
        self._folder_empty_label = EMPTY_LABEL
        self._closing = False
        self._listing: ContainerWidget | None = None
        self._file_row: ModelRow | None = None
        self._unsub_extra: Callable[[], None] | None = None

        super().__init__(box=Box.xywh(0, 0, WIDTH, HEIGHT), auto_destroy=True, no_dim=True, opaque=True)

        self._initialise_location()
        self._build_widgets()
        self._unsub_extra = plugin.subscribe_extra_data(self._on_plugin_extra_changed)

    # ── library / state ────────────────────────────────────────────────────

    def _initialise_location(self) -> None:
        folder_rel = ""
        cursor: str | None = None
        original = self._original_path
        if original:
            try:
                rel = os.path.relpath(os.path.realpath(original), os.path.realpath(self._root))
            except (OSError, ValueError):
                rel = ""
            if rel and rel != "." and rel != ".." and not rel.startswith(".." + os.sep):
                parent = os.path.dirname(rel).replace(os.sep, "/")
                if parent in self._folder_rels and os.path.isdir(os.path.join(self._root, *parent.split("/")) if parent else self._root):
                    folder_rel = parent
                    cursor = os.path.basename(rel)
        self._current_folder = folder_rel
        self._folder_path = self._folder_path_for(folder_rel)
        files, folder_error = list_model_files(self._folder_path)
        self._files = files
        self._folder_empty_label = folder_error or EMPTY_LABEL
        if cursor not in files:
            cursor = files[0] if files else None
        self._cursor = cursor

    def _folder_path_for(self, rel: str) -> str:
        if not rel:
            return self._root
        return os.path.join(self._root, *rel.split("/"))

    def _folder_display(self, rel: str) -> str:
        return ROOT_LABEL if not rel else rel

    def _row_path(self, filename: str) -> str:
        return os.path.join(self._folder_path, filename)

    def _load_folder(self, rel: str, *, audition_first: bool) -> None:
        self._current_folder = rel
        self._folder_path = self._folder_path_for(rel)
        files, folder_error = list_model_files(self._folder_path)
        self._files = files
        self._folder_empty_label = folder_error or EMPTY_LABEL
        self._cursor = files[0] if files else None
        self._error = None
        self._refresh_title()
        self._replace_listing()
        if audition_first and self._cursor is not None:
            self._audition_file(self._cursor)
        row = self._rows_by_filename.get(self._cursor) if self._cursor is not None else None
        if row is not None:
            self.sel_widget(row)
        else:
            self.sel_widget(self._title)
        self.refresh()

    def _refresh_title(self) -> None:
        cfg = Config()
        font = cfg.get_font("default_title")
        arrow_w = get_text_size("▾", font)[0]
        max_w = WIDTH - 10 - _BADGE_TWEAK2.width - 6 - arrow_w - 4
        label = fit(self._folder_display(self._current_folder), font, max_w)
        self._title.segments = [
            IconSeg(_BADGE_TWEAK2),
            TextSeg(" " + label),
            Spacer(),
            TextSeg("▾"),
        ]
        self._title.refresh()

    def _readout_segments(self) -> list[Segment]:
        cfg = Config()
        font = cfg.get_font("default")
        if self._error:
            text = fit_audition(self._error, font, WIDTH - 46)
            color = ERROR_FG
        else:
            text = fit_audition(self._auditioned_display, font, WIDTH - 46)
            color = ACTIVE
        self._readout.set_foreground(color)
        return [
            IconSeg(PlayGlyph()),
            TextSeg(" " + text),
            Spacer(),
            IconSeg(_BADGE_TWEAK1),
        ]

    def _refresh_readout(self) -> None:
        if self._readout is None:
            return
        self._readout.segments = self._readout_segments()
        self._readout.refresh()

    def _refresh_checkmarks(self) -> None:
        for filename, row in self._rows_by_filename.items():
            row.set_auditioned(_same_path(self._row_path(filename), self._auditioned_path))

    def _set_auditioned(self, path: str) -> None:
        self._auditioned_path = path
        self._auditioned_display = _display_for_path(path)
        self._error = None
        self._refresh_checkmarks()
        self._refresh_readout()

    def _set_error(self, message: str) -> None:
        self._error = message
        self._refresh_readout()

    def _on_plugin_extra_changed(self) -> None:
        path = nam_model_path(self._plugin)
        self._auditioned_path = path
        self._auditioned_display = _display_for_path(path)
        self._error = None
        self._refresh_checkmarks()
        self._refresh_readout()

    # ── widget construction ────────────────────────────────────────────────

    def _build_widgets(self) -> None:
        cfg = Config()
        title_font = cfg.get_font("default_title")
        arrow_w = get_text_size("▾", title_font)[0]
        max_w = WIDTH - 10 - _BADGE_TWEAK2.width - 6 - arrow_w - 4
        label = fit(self._folder_display(self._current_folder), title_font, max_w)
        self._title = RichTextWidget(
            box=Box.xywh(0, 0, WIDTH, TITLE_H),
            segments=[
                IconSeg(_BADGE_TWEAK2),
                TextSeg(" " + label),
                Spacer(),
                TextSeg("▾"),
            ],
            font=title_font,
            fgnd_color=cfg.get_color("default_title_fgnd"),
            bkgnd_color=cfg.get_color("default_title_bkgnd"),
            h_margin=5,
            v_margin=3,
            parent=self,
            action=self._on_title_action,
        )
        self.add_sel_widget(self._title)

        self._list_height = HEIGHT - footer_height(rule=False) - READOUT_H - TITLE_H
        self._build_listing()
        self.add_sel_widget(self._listing)

        readout_y = HEIGHT - footer_height(rule=False) - READOUT_H
        self._readout = RichTextWidget(
            box=Box.xywh(0, readout_y, WIDTH, READOUT_H),
            segments=[],
            font=cfg.get_font("default"),
            fgnd_color=ACTIVE,
            bkgnd_color=READOUT_BG,
            h_margin=5,
            v_margin=1,
            parent=self,
        )
        self._readout.segments = self._readout_segments()

        buttons = build_footer(
            parent=self,
            width=WIDTH,
            bottom=HEIGHT,
            slots=[FooterButton("Cancel", self._cancel), FooterButton("Apply", self._apply)],
        )
        self._cancel_btn, self._apply_btn = buttons
        for button in buttons:
            self.add_sel_widget(button)

        if self._cursor is not None:
            row = self._rows_by_filename.get(self._cursor)
            if row is not None:
                self.sel_widget(row)
                return
        self.sel_widget(self._title)

    def _make_listing(self) -> ContainerWidget:
        content_h = max(len(self._files) * FILE_H, 1)
        virtual = len(self._files) * FILE_H > self._list_height
        listing = ContainerWidget(
            box=Box.xywh(0, TITLE_H, WIDTH, self._list_height),
            virtual=virtual,
            content_height=content_h if virtual else None,
            parent=self,
        )
        rows: dict[str, ModelRow] = {}
        for index, filename in enumerate(self._files):
            row = ModelRow(
                box=Box.xywh(2, index * FILE_H, WIDTH - 4, FILE_H),
                filename=filename,
                display_name=_display_name(filename),
                on_click=self._on_file_click,
                parent=listing,
            )
            listing.add_sel_widget(row)
            rows[filename] = row
        if not self._files:
            TextWidget(
                box=Box.xywh(0, 0, WIDTH, self._list_height),
                text=self._folder_empty_label,
                font=Config().get_font("default"),
                text_halign=TextHAlign.CENTRE,
                fgnd_color=DIM,
                h_margin=4,
                v_margin=4,
                parent=listing,
            )
        self._rows_by_filename = rows
        self._file_row = rows.get(self._cursor) if self._cursor is not None else None
        return listing

    def _build_listing(self) -> None:
        self._listing = self._make_listing()
        self._refresh_checkmarks()
        self._listing.refresh()

    def _replace_listing(self) -> None:
        old = self._listing
        if old is not None:
            self.del_sel_widget(old)
            old.destroy()
        listing = self._make_listing()
        self._listing = listing
        listing.selectable = True
        if self._title in self.sel_list:
            self.sel_list.insert(1, listing)
        else:
            self.sel_list.append(listing)
        if self._readout in self.children:
            if listing in self.children:
                self.children.remove(listing)
            self.children.insert(self.children.index(self._readout), listing)
        self._refresh_checkmarks()
        listing.refresh()

    # ── actions ────────────────────────────────────────────────────────────

    def _on_title_action(self, event: InputEvent, _widget: Widget) -> None:
        if event == InputEvent.CLICK:
            self._open_folder_menu()

    def _open_folder_menu(self) -> None:
        menu_width = 300
        font = Config().get_font("default")
        label_width = menu_width - 24
        items: list[MenuItem] = []
        current_label = ""
        for rel in self._folder_rels:
            raw = self._folder_display(rel)
            label = fit(raw, font, label_width)
            is_current = rel == self._current_folder
            if is_current:
                current_label = label
            items.append((label, None, rel, is_current))
        menu = Menu(
            items,
            title="Choose folder",
            width=menu_width,
            max_height=180,
            text_halign=TextHAlign.LEFT,
            default_item=current_label,
            auto_dismiss=True,
            auto_destroy=True,
            action=self._on_folder_menu_action,
        )
        stack = self._get_stack()
        if stack is not None:
            stack.push_panel(menu)

    def _on_folder_menu_action(self, _event: InputEvent, item: tuple) -> None:
        if len(item) < 3:
            return
        rel = item[2]
        if not isinstance(rel, str) or rel == self._current_folder:
            return
        self._load_folder(rel, audition_first=False)

    def _on_file_click(self, filename: str) -> None:
        self._cursor = filename
        self._audition_file(filename)

    def _audition_file(self, filename: str) -> bool:
        path = self._row_path(filename)
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            self._set_error("Cannot read model")
            return False
        if _same_path(path, self._auditioned_path):
            return True
        if self._property_uri is None:
            self._set_error("Model property unavailable")
            return False
        if not self._handler.send_plugin_path_property(self._plugin, self._property_uri, path):
            self._set_error("Cannot load model")
            return False
        self._set_auditioned(path)
        return True

    def _tweak1_rotate(self, rotations: int) -> bool:
        if not self._files or rotations == 0:
            return True
        if self._cursor in self._files:
            index = self._files.index(self._cursor)
        else:
            index = 0 if rotations < 0 else -1
        new_index = (index + rotations) % len(self._files)
        self._cursor = self._files[new_index]
        row = self._rows_by_filename.get(self._cursor)
        if row is not None:
            self.sel_widget(row)
        self._audition_file(self._cursor)
        return True

    def _tweak1_click(self) -> bool:
        if self._cursor is not None:
            self._audition_file(self._cursor)
        return True

    def _tweak2_rotate(self, rotations: int) -> bool:
        if len(self._folder_rels) <= 1 or rotations == 0:
            return True
        if self._current_folder in self._folder_rels:
            index = self._folder_rels.index(self._current_folder)
        else:
            index = 0
        rel = self._folder_rels[(index + rotations) % len(self._folder_rels)]
        if rel != self._current_folder:
            self._load_folder(rel, audition_first=True)
        return True

    def _apply(self) -> None:
        self._close()

    def _cancel(self) -> None:
        original = self._original_path
        if not _same_path(original, self._auditioned_path):
            if self._property_uri is None:
                self._set_error("Model property unavailable")
                return
            if not self._handler.send_plugin_path_property(self._plugin, self._property_uri, original):
                self._set_error("Cannot restore model")
                return
        self._close()

    def _close(self) -> None:
        if self._closing:
            return
        self._closing = True
        stack = self._get_stack()
        if stack is not None and self in stack.stack:
            stack.pop_panel(self)
        self._on_close()

    # ── panel / input lifecycle ────────────────────────────────────────────

    def _select_widget_ref(self, w: Widget) -> None:
        super()._select_widget_ref(w)
        if isinstance(w, ModelRow):
            self._cursor = w.filename

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        ctx = ContextRef(kind=ContextKind.PANEL, name="nam_model_picker")
        return (
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.ROTATE,
                effects=(PanelActionEffect(action="tweak1_rotate"),),
                context=ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.PRESS,
                effects=(PanelActionEffect(action="tweak1_click"),),
                context=ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=2),
                event_kind=EventKind.ROTATE,
                effects=(PanelActionEffect(action="tweak2_rotate"),),
                context=ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=2),
                event_kind=EventKind.PRESS,
                effects=(PanelActionEffect(action="tweak2_click"),),
                context=ctx,
            ),
        )

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:  # noqa: ARG002
        return False

    def perform_action(self, action: str, event: ControllerEvent) -> bool:
        if action == "tweak1_rotate":
            if isinstance(event, EncoderEvent):
                return self._tweak1_rotate(event.rotations)
            return True
        if action == "tweak1_click":
            return self._tweak1_click()
        if action == "tweak2_rotate":
            if isinstance(event, EncoderEvent):
                return self._tweak2_rotate(event.rotations)
            return True
        if action == "tweak2_click":
            return True
        return False

    def on_event(self, event: ControllerEvent) -> bool:
        cid = event.controller.id
        ctype = event.controller.type
        is_tweak = cid in (1, 2) and ctype != ControlType.VOLUME and ctype != ControlType.NAV
        if isinstance(event, EncoderEvent):
            if not is_tweak or event.rotations == 0:
                return False
            rows = self.declare_bindings()
            for cls in (ControlClass.TWEAK, ControlClass.VOLUME):
                decl = resolve_local(rows, ControlRef(cls=cls, id=cid), EventKind.ROTATE)
                if decl is not None:
                    return fire(decl, self, event)
            return False
        if isinstance(event, SwitchEvent) and is_tweak:
            if event.kind is SwitchEventKind.LONGPRESS:
                return True
            if event.kind is SwitchEventKind.PRESS:
                rows = self.declare_bindings()
                decl = resolve_local(rows, ControlRef(cls=ControlClass.TWEAK, id=cid), EventKind.PRESS)
                if decl is not None:
                    return fire(decl, self, event)
                return True
        return False

    def owns_plugin(self, instance_id: str) -> bool:
        return self._plugin.instance_id.lstrip("/") == instance_id.lstrip("/")

    def tick(self) -> None:
        if isinstance(self.sel_ref, ModelRow):
            self.sel_ref.tick()

    def wants_fast_tick(self) -> bool:
        return True

    def destroy(self) -> None:
        if self._unsub_extra is not None:
            self._unsub_extra()
            self._unsub_extra = None
        super().destroy()


def open_model_picker(plugin: Plugin, handler: Handler, on_close: Callable[[], None]) -> None:
    panel = ModelPickerPanel(plugin=plugin, handler=handler, on_close=on_close)
    cast("Modhandler", handler).lcd.pstack.push_panel(panel)
