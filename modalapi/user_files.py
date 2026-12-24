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

import json
import logging
import os
import queue
import re
import threading
import urllib.parse
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import pistomp.httpclient as req

_ATOM_PATH = "http://lv2plug.in/ns/ext/atom#Path"

_LIST_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class FileProperty:
    """A writable plugin property holding the path of a user file."""

    uri: str
    label: str
    file_types: tuple[str, ...]


@dataclass(frozen=True)
class UserFile:
    path: str
    name: str


@dataclass(frozen=True)
class Folder:
    """`files` is empty for a folder that only leads to other folders."""

    path: str
    parent: str | None  # None for a root
    label: str
    files: tuple[UserFile, ...]


def _path_parameters(info: dict | None) -> list[dict]:
    return [
        p for p in (info or {}).get("parameters") or [] if p.get("writable") and p.get("type") == _ATOM_PATH
    ]


def file_properties(info: dict | None) -> tuple[FileProperty, ...]:
    """The properties of a plugin (as mod-ui describes it) that a user can pick a file for."""
    result: list[FileProperty] = []
    for p in _path_parameters(info):
        types = tuple(p.get("fileTypes") or [])
        if types:
            result.append(FileProperty(uri=p["uri"], label=p.get("label") or "File", file_types=types))
    return tuple(result)


def _decode_state_path(raw: str, effect_dir: Path) -> str:
    """Saved state holds a percent-encoded URI: absolute `file://`, or relative to its own directory."""
    if raw.startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlparse(raw).path)
    return os.path.realpath(effect_dir / urllib.parse.unquote(raw))


def read_saved_paths(info: dict | None, bundle: str, instance_number: int) -> dict[str, str]:
    """The paths a saved board holds for one plugin, keyed by property URI."""
    uris = [p["uri"] for p in _path_parameters(info)]
    if not uris:
        return {}
    effect_dir = Path(bundle) / f"effect-{instance_number}"
    try:
        ttl = (effect_dir / "effect.ttl").read_text(encoding="utf-8")
    except OSError:
        return {}
    paths: dict[str, str] = {}
    for uri in uris:
        m = re.search(rf"<{re.escape(uri)}>\s+<([^>]+)>", ttl)
        if m:
            paths[uri] = _decode_state_path(m.group(1), effect_dir)
    return paths


def same_file(a: str, b: str) -> bool:
    """True when two paths name one file. A saved board links to the user's copy,
    so its path can differ from the listed one."""
    if a == b:
        return True
    return os.path.basename(a) == os.path.basename(b) and os.path.realpath(a) == os.path.realpath(b)


def _is_utf8(path: str) -> bool:
    """False for a name mod-ui could not decode: it can be neither drawn nor sent."""
    try:
        path.encode()
    except UnicodeEncodeError:
        return False
    return True


def _group(entries: Iterable[dict]) -> tuple[Folder, ...]:
    """Folders in the order mod-ui lists their roots, each folder before its subfolders."""
    roots: list[str] = []
    grouped: dict[tuple[str, tuple[str, ...]], list[UserFile]] = {}
    for e in entries:
        if not _is_utf8(e["fullname"]):
            logging.warning("Skipping a user file whose name is not UTF-8: %a", e["fullname"])
            continue
        root = e["basepath"]
        if root not in roots:
            roots.append(root)
        parts = tuple(p for p in e["dirname"].split("/") if p)
        for depth in range(len(parts) + 1):
            grouped.setdefault((root, parts[:depth]), [])
        stem, _ = os.path.splitext(e["basename"])
        grouped[root, parts].append(UserFile(path=e["fullname"], name=stem))
    return tuple(
        Folder(
            path=os.path.join(root, *parts),
            parent=os.path.join(root, *parts[:-1]) if parts else None,
            label="/".join(parts) or os.path.basename(root),
            files=tuple(sorted(grouped[root, parts], key=lambda f: (f.name.casefold(), f.path))),
        )
        for root, parts in sorted(grouped, key=lambda k: (roots.index(k[0]), [p.casefold() for p in k[1]], k[1]))
    )


# The folders, or None if mod-ui could not list them.
OnListed = Callable[[tuple[Folder, ...] | None], None]


class UserFileLister:
    """Lists user files off the UI thread; `poll` delivers results on it.

    mod-ui owns the mapping from a file type to its folder and extensions. Never
    repeat it here: pass a plugin's declared types through untouched."""

    def __init__(self, root_uri: str) -> None:
        self._root_uri = root_uri
        self._results: queue.SimpleQueue[tuple[OnListed, tuple[Folder, ...] | None]] = queue.SimpleQueue()

    def request(self, file_types: tuple[str, ...], on_done: OnListed) -> None:
        threading.Thread(target=self._run, args=(file_types, on_done), daemon=True, name="user-files").start()

    def _run(self, file_types: tuple[str, ...], on_done: OnListed) -> None:
        self._results.put((on_done, self._fetch(file_types)))

    def _fetch(self, file_types: tuple[str, ...]) -> tuple[Folder, ...] | None:
        url = f"{self._root_uri}files/list?types={urllib.parse.quote(','.join(file_types))}"
        try:
            resp = req.get(url, timeout=_LIST_TIMEOUT_S)
            if resp.status_code != 200:
                logging.error("Listing user files failed: %s %s", url, resp.status_code)
                return None
            return _group(json.loads(resp.text)["files"])
        except Exception:
            logging.exception("Listing user files failed: %s", url)
            return None

    def poll(self) -> None:
        while True:
            try:
                on_done, folders = self._results.get_nowait()
            except queue.Empty:
                return
            on_done(folders)
