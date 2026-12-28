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

"""Draw the System menu tile icons into images/system/ as white alpha masks.

    uv run python tools/draw_system_icons.py
"""

import math
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 28
ROW_SIZE = 18  # one menu row
SS = 8  # supersampling
GRID = 24  # icons are drawn on a 24-unit grid
STROKE = 1.9

OUT = Path(__file__).resolve().parent.parent / "images" / "system"


class Pen:
    def __init__(self, size: int) -> None:
        self.img = Image.new("L", (size * SS, size * SS), 0)
        self.d = ImageDraw.Draw(self.img)
        self.k = size * SS / GRID

    def _p(self, x: float, y: float) -> tuple[float, float]:
        return (x * self.k, y * self.k)

    def _w(self, w: float = STROKE) -> int:
        return round(w * self.k)

    def line(self, *pts: tuple[float, float], w: float = STROKE) -> None:
        xy = [self._p(*p) for p in pts]
        self.d.line(xy, fill=255, width=self._w(w), joint="curve")
        r = self._w(w) / 2
        for x, y in (xy[0], xy[-1]):
            self.d.ellipse((x - r, y - r, x + r, y + r), fill=255)

    def circle(self, x: float, y: float, r: float, w: float | None = STROKE) -> None:
        box = (*self._p(x - r, y - r), *self._p(x + r, y + r))
        if w is None:
            self.d.ellipse(box, fill=255)
        else:
            self.d.ellipse(box, outline=255, width=self._w(w))

    def rect(self, x: float, y: float, w: float, h: float, r: float = 2) -> None:
        self.d.rounded_rectangle(
            (*self._p(x, y), *self._p(x + w, y + h)), radius=r * self.k, outline=255, width=self._w()
        )

    def arc(self, x: float, y: float, r: float, a0: float, a1: float) -> None:
        self.d.arc((*self._p(x - r, y - r), *self._p(x + r, y + r)), a0, a1, fill=255, width=self._w())

    def polygon(self, *pts: tuple[float, float]) -> None:
        self.d.polygon([self._p(*p) for p in pts], fill=255)


def tuner(p: Pen) -> None:
    p.arc(12, 14, 9, 180, 360)
    p.line((12, 14), (16, 7.5))
    p.circle(12, 14, 1.6, None)
    p.line((3, 17), (21, 17))


def banks(p: Pen) -> None:
    p.line((3, 6), (10, 6), (12, 9), (21, 9), (21, 19), (3, 19), (3, 6))


def backup(p: Pen) -> None:
    p.line((12, 3), (12, 14))
    p.line((7, 10), (12, 15), (17, 10))
    p.line((4, 20), (20, 20))


def boards(p: Pen) -> None:
    for y in (4, 10, 16):
        p.rect(4, y, 16, 5, 1)


def chip(p: Pen) -> None:
    p.rect(7, 7, 10, 10, 2)
    for k in (10, 14):
        p.line((k, 3), (k, 7))
        p.line((k, 17), (k, 21))
        p.line((3, k), (7, k))
        p.line((17, k), (21, k))


def capture(p: Pen) -> None:
    p.line((2, 12), (6, 12), (9, 4), (13, 20), (16, 8), (18, 12), (22, 12))


def recovery(p: Pen) -> None:
    p.circle(12, 12, 9)
    p.circle(12, 12, 4.5)
    for a in (45, 135, 225, 315):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        p.line((12 + 4.5 * c, 12 + 4.5 * s), (12 + 9 * c, 12 + 9 * s), w=2.6)


def updates(p: Pen) -> None:
    p.circle(12, 12, 9)
    p.line((12, 7), (12, 16))
    p.line((8, 12), (12, 16), (16, 12))


def about(p: Pen) -> None:
    p.circle(12, 12, 9)
    p.line((12, 11), (12, 16.5))
    p.circle(12, 7.5, 1.1, None)


ICONS: dict[str, Callable[[Pen], None]] = {
    "tuner": tuner,
    "banks": banks,
    "backup": backup,
    "boards": boards,
    "chip": chip,
    "capture": capture,
    "recovery": recovery,
    "updates": updates,
    "about": about,
}


ROW_ICONS = ("chip",)


def save(name: str, size: int, path: Path) -> None:
    pen = Pen(size)
    ICONS[name](pen)
    # Exact coverage; Lanczos rings, which shows as specks around the icon.
    alpha = pen.img.resize((size, size), Image.Resampling.BOX)
    out = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    out.putalpha(alpha)
    out.save(path, optimize=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ICONS:
        save(name, SIZE, OUT / f"{name}.png")
    for name in ROW_ICONS:
        save(name, ROW_SIZE, OUT / f"{name}_row.png")


if __name__ == "__main__":
    main()
