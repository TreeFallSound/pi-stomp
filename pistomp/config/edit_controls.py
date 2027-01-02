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

import hashlib
import io
import os
import tempfile
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

Action = str | dict[str, str | int]


class EditError(Exception):
    """The file was not changed. The message is for the player."""


def revision(path: Path) -> str:
    """Changes when the file does. Empty for a file that does not exist."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except FileNotFoundError:
        return ""


def _yaml() -> YAML:
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    return yaml


def _load(path: Path) -> tuple[CommentedMap, str]:
    """The settings, and the text to keep above them."""
    try:
        document = _yaml().load(path.read_bytes())
    except FileNotFoundError:
        return CommentedMap(), ""
    except (OSError, UnicodeDecodeError, YAMLError) as e:
        raise EditError(f"{path.name} can't be read. Fix it by hand first") from e
    if document is None:
        return CommentedMap(), path.read_text()  # only comments, which ruamel drops
    if not isinstance(document, CommentedMap):
        raise EditError(f"{path.name} isn't a list of settings. Fix it by hand first")
    return document, ""


def _child(parent: CommentedMap, key: str, path: Path) -> CommentedMap:
    child = parent.get(key)
    if not child and not isinstance(child, str):
        child = parent[key] = CommentedMap()
    if not isinstance(child, CommentedMap):
        raise EditError(f"{key} in {path.name} isn't a list of settings. Fix it by hand first")
    return child


def _node(action: Action) -> Any:
    if isinstance(action, str):
        return action
    # Our reader takes an unquoted snapshot called No for false.
    node = CommentedMap((k, DoubleQuotedScalarString(v) if isinstance(v, str) else v) for k, v in action.items())
    node.fa.set_flow_style()
    return node


def _replace(path: Path, text: str) -> None:
    """A pulled plug leaves the old file or the new one."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def save_action(path: Path, control: str, gesture: str, action: Action | None) -> None:
    """Change one gesture in device.yml or pedalboard.yml, and keep the rest as it is.
    None removes it. The caller checks that the file may hold `action`."""
    document, preamble = _load(path)
    controls = _child(document, "controls", path)
    gestures = _child(controls, control, path)
    if action is not None:
        gestures[gesture] = _node(action)
    else:
        gestures.pop(gesture, None)
        if not gestures:
            del controls[control]

    text = io.StringIO()
    text.write(preamble if not preamble or preamble.endswith("\n") else preamble + "\n")
    _yaml().dump(document, text)
    try:
        _replace(path, text.getvalue())
    except OSError as e:
        raise EditError(f"{path.name} can't be written: {e.strerror}") from e
