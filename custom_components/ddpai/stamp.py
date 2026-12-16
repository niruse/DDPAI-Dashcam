"""Reads the speed the camera writes on its pictures.

The Z60 Pro stamps every picture with the date, the time and, once it has a GPS
fix, the speed: ``12/16/2026 10:25:43 AM  0.3mph``. The cloud does not report a
speed, so this is the only place it can be had from, and it costs no mobile
data: only pictures that arrive anyway are read.

The stamp has a fixed place and a fixed letter grid per picture size, so each
letter is compared with the shapes below. Anything not clearly recognised gives
no speed at all; a wrong one would be worse than none.
"""
from __future__ import annotations

import io
import math
from typing import Final

from PIL import Image

KMH_PER_MPH: Final = 1.609344
# How alike a letter and its shape must be (1 = the same), and how far ahead of
# the next best digit.
MIN_LIKE: Final = 0.80
MIN_LEAD: Final = 0.06
# The letters are near white. Everything darker is cut off, so a bright sky
# behind the stamp does not matter.
_CONTRAST: Final = [max(0, min(255, (value - 170) * 255 // 65)) for value in range(256)]
# The stamp in letters: "MM/DD/YYYY HH:MM:SS AM  " and then the speed.
DATE_MARKS: Final = {2: "/", 5: "/", 13: ":", 16: ":"}
SPEED_AT: Final = 24
DIGITS: Final = "0123456789"

# Per picture size: letter width, left edge, top edge, letter height, and the
# shape of each letter, a row of pixels per hex number.
GRIDS: Final[dict[tuple[int, int], tuple[int, int, int, int, dict[str, str]]]] = {
    (1280, 720): (
        16, 36, 672, 32,
        {
            "0": (
                "0000 0000 0000 03e0 0ff0 0ff8 1ffc 1e3c 3e3c 3c3e 3c3e 3c1e 3c1e 3c1e 3c1e 3c1e "
                "3c1e 3c1e 3c1e 3c3e 3e3e 3e3c 1e3c 1ff8 0ff8 07f0 03c0 0000 0000 0000 0000 0000"
            ),
            "1": (
                "0000 0000 0000 01e0 07e0 1fe0 1fe0 1fe0 01e0 01e0 01e0 01e0 01e0 01e0 01e0 01e0 "
                "01e0 01e0 01e0 01e0 01e0 01e0 01e0 3ffe 3ffe 3ffe 0000 0000 0000 0000 0000 0000"
            ),
            "2": (
                "0000 0000 0000 07e0 1ff0 3ff8 3ffc 187c 003c 003c 003c 003c 007c 007c 0078 00f8 "
                "01f0 01f0 03e0 07c0 0fc0 0f80 1f1e 3ffe 3ffe 3ffe 0000 0000 0000 0000 0000 0000"
            ),
            "3": (
                "0000 0000 0000 07e0 1ff0 3ff8 3ffc 187c 003c 003c 003c 007c 00f8 07f0 07e0 07f8 "
                "00fc 007c 003e 003e 003e 103e 387c 7ffc 3ff8 1ff0 07c0 0000 0000 0000 0000 0000"
            ),
            "4": (
                "0000 0000 0000 01fc 01fc 03fc 03fc 03fc 07fc 077c 0f7c 0f7c 1e7c 1e7c 3c7c 3c7c "
                "387c 7fff 7fff 7fff 7fff 007c 007c 007c 007c 007c 0000 0000 0000 0000 0000 0000"
            ),
            "5": (
                "0000 0000 0000 1ffc 1ffc 1ffc 1ffc 1f00 1e00 1e00 1e00 1e00 1ff0 1ff8 1ffc 1c7c "
                "003e 003e 003e 003e 003e 103c 387c 3ffc 3ff8 1ff0 07c0 0000 0000 0000 0000 0000"
            ),
            "6": (
                "0000 0000 0000 01f0 07fc 0ffe 0ffc 1f08 1e00 3e00 3e00 3c00 3cf0 3df8 3ffc 3ffc "
                "3e3e 3c1e 3c1e 3c1e 3e1e 1e3e 1e3e 1ffc 0ff8 07f8 01f0 0000 0000 0000 0000 0000"
            ),
            "7": (
                "0000 0000 0000 3fff 3ffe 3ffe 3ffe 003c 007c 0078 00f8 00f0 00f0 01e0 01e0 01e0 "
                "03e0 03e0 03c0 03c0 03c0 07c0 07c0 07c0 07c0 07c0 0000 0000 0000 0000 0000 0000"
            ),
            "8": (
                "0000 0000 0000 07e0 0ff8 1ffc 1e7c 3e3c 3c3c 3c3c 3e3c 1e3c 1f78 0ff8 07f0 0ff8 "
                "1efc 3e7c 3c3e 3c3e 3c1e 3c1e 3c3e 3f7e 1ffc 0ff8 03f0 0000 0000 0000 0000 0000"
            ),
            "9": (
                "0000 0000 0000 07e0 0ff0 1ff8 1ff8 3e3c 3c3c 3c3e 3c3e 3c1e 3c1e 3e3e 3ffe 1ffe "
                "0fde 031e 003e 003e 003c 087c 1c7c 1ff8 3ff0 1fe0 0780 0000 0000 0000 0000 0000"
            ),
            "/": (
                "0007 000e 000e 001e 001c 001c 0038 0038 0038 0070 0070 0070 00e0 00e0 01e0 01c0 "
                "01c0 0380 0380 0380 0700 0700 0700 0e00 0e00 1e00 1c00 1c00 3800 3800 3800 7000"
            ),
            ":": (
                "0000 0000 0000 0000 0000 0000 0000 0000 0000 03e0 03e0 07e0 07e0 03e0 01c0 0000 "
                "0000 0000 0000 0000 0000 03c0 03e0 07e0 07e0 03e0 01c0 0000 0000 0000 0000 0000"
            ),
            ".": (
                "0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 "
                "0000 0000 0000 0000 0000 03c0 03e0 07e0 07e0 03e0 01c0 0000 0000 0000 0000 0000"
            ),
            "m": (
                "0000 0000 0000 0000 0000 0000 0000 0000 738c 77de 77ff 7fff 79cf 79cf 79cf 79cf "
                "79cf 79cf 79cf 79cf 79cf 79cf 79cf 79cf 79cf 79cf 0000 0000 0000 0000 0000 0000"
            ),
            "p": (
                "0000 0000 0000 0000 0000 0000 0000 0000 3cf0 3df8 3ffc 3ffc 3f3e 3e3e 3e3e 3e3e "
                "3e3e 3e3e 3e3e 3e3e 3e3e 3e3e 3e7e 3ffe 3ffc 3ff8 3ee0 3e00 3e00 3e00 3e00 3e00"
            ),
            "h": (
                "0000 0000 3e00 3e00 3e00 3e00 3e00 3e00 3ef8 3dfc 3dfc 3ffe 3f3e 3e3e 3e3e 3e3e "
                "3e3e 3e3e 3e3e 3e3e 3e3e 3e3e 3e3e 3e3e 3e3e 3e3e 0000 0000 0000 0000 0000 0000"
            ),
        },
    ),
    (848, 480): (
        10, 22, 448, 22,
        {
            "0": (
                "000 000 038 07c 0fe 0ee 0c6 1c7 1c7 1c7 1c7 1c7 1c7 1c7 0c6 0ee "
                "0fe 07c 038 000 000 000"
            ),
            "1": (
                "000 000 018 078 0f8 0f8 038 038 038 038 038 038 038 038 038 038 "
                "1ff 1ff 000 000 000 000"
            ),
            "2": (
                "000 000 038 0fc 1fe 08e 00e 00e 00e 00e 01c 01c 038 038 070 0e0 "
                "1ff 1ff 000 000 000 000"
            ),
            "3": (
                "000 000 038 0fc 1fe 08e 00e 00e 00e 03c 03c 01e 00e 006 006 18e "
                "1fe 0fc 078 000 000 000"
            ),
            "4": (
                "000 000 01e 03e 03e 03e 06e 06e 06e 0ce 0ce 1ce 1ff 1ff 00e 00e "
                "00e 00e 000 000 000 000"
            ),
            "5": (
                "000 000 0fe 0fe 0fe 0e0 0e0 0e0 0f8 0fc 05e 00e 00e 007 00e 08e "
                "1fe 0fc 078 000 000 000"
            ),
            "6": (
                "000 000 01c 07e 07e 0e0 0e0 0c0 1c0 1fc 1fe 1c7 1c7 1c7 0c7 0e6 "
                "07e 07c 018 000 000 000"
            ),
            "7": (
                "000 000 1ff 1ff 1ff 00e 00e 01c 01c 018 038 038 038 038 038 038 "
                "070 070 000 000 000 000"
            ),
            "8": (
                "000 000 038 07c 0ee 0c6 0c6 0c6 0ee 07c 07c 0fe 0ce 1c7 1c7 1c7 "
                "0fe 0fe 038 000 000 000"
            ),
            "9": (
                "000 000 030 07c 0fe 0ce 1c6 1c7 1c7 0ef 0ff 077 007 006 00e 00e "
                "0fc 0fc 070 000 000 000"
            ),
            "/": (
                "003 003 002 006 006 00c 00c 00c 018 018 018 030 030 030 060 060 "
                "060 060 0c0 0c0 180 180"
            ),
            ":": (
                "000 000 000 000 000 000 010 038 038 038 000 000 000 000 000 038 "
                "038 038 010 000 000 000"
            ),
            ".": (
                "000 000 000 000 000 000 000 000 000 000 000 000 000 000 000 038 "
                "038 038 010 000 000 000"
            ),
            "m": (
                "000 000 000 000 000 000 1b7 1f7 1ff 19b 19b 19b 19b 19b 19b 19b "
                "19b 19b 000 000 000 000"
            ),
            "p": (
                "000 000 000 000 000 000 0dc 0fe 0ee 0e7 0c7 0c7 0c7 0c7 0c7 0ee "
                "0fe 0fe 0d8 0c0 0c0 0c0"
            ),
            "h": (
                "000 000 1c0 1c0 1c0 1c0 1de 1fe 1ff 1e7 1c7 1c7 1c7 1c7 1c7 1c7 "
                "1c7 1c7 000 000 000 000"
            ),
        },
    ),
}


def _shape(text: str, width: int) -> list[float]:
    """A letter's pixels, shifted and scaled for ``_like``."""
    bits = [int(bit) for row in text.split() for bit in f"{int(row, 16):0{width}b}"]
    return _level(bits)


def _level(values: list[int] | bytes) -> list[float]:
    mean = sum(values) / len(values)
    rest = [value - mean for value in values]
    size = math.sqrt(sum(value * value for value in rest))
    return [value / size for value in rest] if size else []


_SHAPES: Final = {
    size: {letter: _shape(text, grid[0]) for letter, text in grid[4].items()}
    for size, grid in GRIDS.items()
}


def _like(cell: list[float], shape: list[float]) -> float:
    return sum(a * b for a, b in zip(cell, shape)) if cell else 0.0


def read_text(strip: Image.Image, size: tuple[int, int]) -> str | None:
    """The speed as written, like ``"60.5mph"``, from the stamp's strip."""
    width, _left, _top, height, _letters = GRIDS[size]
    shapes = _SHAPES[size]

    def cell(index: int) -> list[float]:
        return _level(strip.crop((index * width, 0, (index + 1) * width, height)).tobytes())

    def digit(index: int) -> str | None:
        here = cell(index)
        ranked = sorted(((_like(here, shapes[d]), d) for d in DIGITS), reverse=True)
        if ranked[0][0] < MIN_LIKE or ranked[0][0] - ranked[1][0] < MIN_LEAD:
            return None
        return ranked[0][1]

    def is_letter(index: int, letter: str) -> bool:
        return _like(cell(index), shapes[letter]) >= MIN_LIKE

    if not all(is_letter(index, mark) for index, mark in DATE_MARKS.items()):
        return None  # no stamp here, or another layout
    for whole in (1, 2, 3):
        dot = SPEED_AT + whole
        if not is_letter(dot, ".") or not all(
            is_letter(dot + 2 + i, letter) for i, letter in enumerate("mph")
        ):
            continue
        found = [digit(index) for index in (*range(SPEED_AT, dot), dot + 1)]
        if None in found:
            return None
        return f"{''.join(found[:-1])}.{found[-1]}mph"
    return None


def read_speed(picture: bytes | Image.Image) -> float | None:
    """The speed on a picture in km/h, or None when it cannot be read for certain.

    Only miles per hour: how the camera writes km/h has not been seen yet.
    """
    image = Image.open(io.BytesIO(picture)) if isinstance(picture, bytes) else picture
    if image.size not in GRIDS:
        return None
    width, left, top, height, _letters = GRIDS[image.size]
    strip = image.crop((left, top, left + width * (SPEED_AT + 8), top + height)).convert("L")
    strip = strip.point(_CONTRAST)
    text = read_text(strip, image.size)
    return round(float(text[:-3]) * KMH_PER_MPH, 1) if text else None
